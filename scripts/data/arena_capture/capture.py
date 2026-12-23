"""
scripts/data/arena_capture/capture.py

Renders arena backgrounds (``config/arenas/``) from the game client's own files with a patched private copy of
wow.export. ``docs/arena-backgrounds/README.md`` says how to set it up, what each setting does and how to tune one.

    uv run python scripts/data/arena_capture/capture.py setup              make or update the patched copy
    uv run python scripts/data/arena_capture/capture.py run <name> [...]   render backgrounds [--preview] [--restart]
    uv run python scripts/data/arena_capture/capture.py publish <name>     write the finished image to the art repository
    uv run python scripts/data/arena_capture/capture.py stop               close the capture viewer
    uv run python scripts/data/arena_capture/capture.py page               rebuild the review page

``<name>`` is a background's file name without ``.yaml``, a path to a file elsewhere (a draft), or ``all``. Each run
lands in ``<data>/arenas/<name>/<NNN>[-p]/`` (``-p`` for a preview): ``image.png``, a small copy, the small copy with
recorded positions over it, and the background's file as run (``arena.json``). ``<data>/arenas/index.html`` compares
each background's last two runs. The viewer stays open between runs and is restarted only when it must reload the map.

The data folder is ``KHADBOT_DATA_DIR``; a relative one is taken from the main checkout, so every worktree and session
shares one viewer copy and one set of renders. One run uses the viewer at a time; another waits for it.

Needs Windows, wow.export and the game installed, and the ``dev`` group (Pillow, NumPy). Nothing it
renders is committed here: ``publish`` writes to the private art repository, cloned beside this one.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))  # sibling modules
import image_steps  # noqa: E402
import wowexport_patch  # noqa: E402
from PIL import Image  # noqa: E402

from khadbot.api.arenas import DEFAULT_ARENAS_DIR, Arena, load_arena, load_arenas  # noqa: E402
from khadbot.encounter.analysis.positions import to_world  # noqa: E402
from khadbot.errors import ConfigurationError  # noqa: E402

CAPTURE_JS = HERE / "capture.js"

EYE_HEIGHT = 276  # yards from the floor to the eye: the perspective every room shares
TILE_STEP = 256
MAX_TILE = 5760  # pixels: the viewer's largest square drawing surface; anything beyond it stays blank
PREVIEW_PPY = 3.2
CHECK_POINTS = 30_000  # recorded positions drawn on the check image
JOB_TIMEOUT_S = 3600


class CaptureError(Exception):
    """The viewer could not be set up, or a capture failed."""


# ---------------------------------------------------------------------------
# From a background's file to a capture job
# ---------------------------------------------------------------------------

# Settings every background shares; a file's `capture` overrides any of them.
DEFAULTS: dict[str, Any] = {
    "ppy": 16,
    "gamma": 0.7,
    "far": 3000,
    "time_of_day": 1440,
    "m2_render_distance": 3000,
    "min_frames": 30,
    "calm_frames": 10,
    "config": {
        "mapViewerEnableSkybox": False,
        "mapViewerShowMinimap": False,
        "mapViewerShowStats": False,
        "mapViewerFogEnabled": False,
        "mapViewerEnableLighting": True,
        "mapViewerShowLiquids": True,
        "mapViewerShowWMOModels": True,
        "mapViewerShowWMODoodads": True,
        "mapViewerShowM2Models": True,
        "mapViewerShowGlobalWMO": True,
        "mapViewerSkyColor": "#000000",
        "mapViewerM2RenderDistance": 300,
    },
}
# Settings the runner applies itself; everything else goes to capture.js.
RUNNER_KEYS = frozenset({"map", "gamma", "post", "room"})
REQUIRED = frozenset({"map", "cam_z"})
KNOWN_KEYS = (
    frozenset(DEFAULTS)
    | RUNNER_KEYS
    | {"cam_z", "plane_z", "eye_z", "floor_z", "tile_px", "wmo_render_distance"}
    | {"light_pos", "ambient", "local_lights", "depth_fade", "venom", "liquid_clip", "skip_pools"}
    | {"skip_wmos", "skip_models", "tint_models", "tint_names", "lift_models"}
    | {"dump_files", "dump_groups", "dump_terrain"}
)


def settings(name: str, arena: Arena) -> dict[str, Any]:
    """
    A background's capture settings with the defaults filled in.

    Raises:
        ConfigurationError: A setting is unknown (a typo would otherwise be ignored), or a required one is missing.
    """
    unknown = sorted(arena.capture.keys() - KNOWN_KEYS)
    missing = sorted(REQUIRED - arena.capture.keys())
    if unknown or missing:
        problem = f"unknown {', '.join(unknown)}" if unknown else f"missing {', '.join(missing)}"
        raise ConfigurationError(f"{name}: invalid capture settings: {problem}")
    return {**DEFAULTS, **arena.capture}


def build_job(name: str, arena: Arena, *, preview: bool = False) -> dict[str, Any]:
    """
    The job ``capture.js`` runs for a background.

    ``plane_z`` makes it a perspective capture with the eye ``EYE_HEIGHT`` above the floor; without it the capture is
    orthographic. The tile is one square covering the whole arena, because animated surfaces don't match across joins.

    Raises:
        ConfigurationError: A setting is unknown or missing, or the image is larger than the viewer can draw.
    """
    merged = settings(name, arena)
    job = {k: v for k, v in merged.items() if k not in RUNNER_KEYS}
    job["open"] = merged["map"]
    job.update(arena.bounds.model_dump())
    if preview:
        job["ppy"] = PREVIEW_PPY
    if "plane_z" in job:
        job.setdefault("eye_z", round(job["plane_z"] + EYE_HEIGHT, 3))
    if preview or "tile_px" not in job:
        side = max(image_steps.image_size(job, job["ppy"]))
        if side > MAX_TILE:
            raise ConfigurationError(f"{name}: {side} px is over the viewer's {MAX_TILE}; lower ppy or the bounds")
        job["tile_px"] = min(math.ceil(side / TILE_STEP) * TILE_STEP, MAX_TILE)
    return job


# ---------------------------------------------------------------------------
# Folders
# ---------------------------------------------------------------------------


def main_checkout() -> Path:
    """The main checkout's folder, also from a worktree."""
    git = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=REPO, capture_output=True, text=True
    )
    return Path(git.stdout.strip()).parent if git.returncode == 0 else REPO


def art_root() -> Path:
    """Where the private art repository is cloned: ``KhadBot-Art`` beside the main checkout."""
    return main_checkout().parent / "KhadBot-Art"


def data_root() -> Path:
    """``KHADBOT_DATA_DIR``, a relative one from the main checkout even when this is a worktree."""
    from khadbot.config import EncounterConfig

    configured = Path(EncounterConfig().data_dir)
    return configured if configured.is_absolute() else main_checkout() / configured


def _powershell(command: str) -> str:
    done = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True)
    return done.stdout.strip()


# ---------------------------------------------------------------------------
# The viewer
# ---------------------------------------------------------------------------


class Viewer:
    """The patched wow.export copy: its setup, its process and its one-job queue (``<copy>/capture/``)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.exe = root / "wow.export.exe"
        self.app = root / "src" / "app.js"
        self.shaders = root / "src" / "shaders"
        self.queue = root / "capture"
        self.state_file = self.queue / "viewer.json"
        self.stamp = root / "capture-patch.txt"

    # ---- Setup ----------------------------------------------------------

    def setup(self, source: Path | None = None) -> None:
        """
        Copy the installed wow.export (once), patch the copy, and give it the current ``capture.js``.

        The installed app is only read. A copy patched by another version of the patch is patched again.

        Raises:
            CaptureError: wow.export isn't installed or was never used to open the game.
            wowexport_patch.PatchError: This wow.export is not one the patch fits.
        """
        installed = source or Path(os.environ.get("LOCALAPPDATA", "")) / "wow.export"
        if not self.exe.exists():
            if not (installed / "wow.export.exe").exists():
                raise CaptureError(f"wow.export is not in {installed}: install it, or pass --source")
            print(f"copying {installed} to {self.root}", flush=True)
            shutil.copytree(installed, self.root, ignore=shutil.ignore_patterns("User Data"), dirs_exist_ok=True)
        config = installed / "User Data" / "Default" / "config.json"
        if not (self.root / "profile" / "Default" / "config.json").exists() and not config.exists():
            raise CaptureError("open the game install once in wow.export itself, so the copy knows where it is")
        wowexport_patch.seed_profile(self.root, config)
        want = hashlib.sha256(Path(wowexport_patch.__file__).read_bytes()).hexdigest()
        if not self.stamp.exists() or self.stamp.read_text() != want:
            found = wowexport_patch.version(self.root)
            if found != wowexport_patch.VERSION:
                print(f"wow.export {found}: the patch was written for {wowexport_patch.VERSION}", flush=True)
            self.stop()
            wowexport_patch.patch(self.root)
            self.stamp.write_text(want)
            print(f"patched {self.root}", flush=True)
        script = self.root / "src" / "capture.js"
        if not script.exists() or script.read_bytes() != CAPTURE_JS.read_bytes():
            script.write_bytes(CAPTURE_JS.read_bytes())  # the viewer reloads it before its next job

    # ---- Process --------------------------------------------------------

    def _processes(self, action: str) -> str:
        """Run ``action`` on every process of this copy, matched by path: never the user's own wow.export."""
        folder = str(self.root).replace("/", "\\").replace("'", "''")
        return _powershell(
            "@(Get-CimInstance Win32_Process -Filter \"Name='wow.export.exe'\" | "
            f"Where-Object {{ $_.ExecutablePath -like '{folder}\\*' }}){action}"
        )

    def running(self) -> bool:
        count = self._processes(".Count")
        return count.isdigit() and int(count) > 0

    def stop(self) -> None:
        """Close the copy and wait until it is gone: a launch while it is exiting hands off to it and quits."""
        self._processes(" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
        for _ in range(30):
            if not self.running():
                break
            time.sleep(1)
        self.state_file.unlink(missing_ok=True)

    def _state(self) -> dict[str, Any]:
        try:
            state: dict[str, Any] = json.loads(self.state_file.read_text())
            return state
        except (OSError, ValueError):
            return {}

    def _shader_mtime(self) -> float:
        return max(f.stat().st_mtime for f in self.shaders.glob("*"))

    def _start_with(self, job: dict[str, Any], restart: bool) -> bool:
        """Start the viewer on ``job`` if it must load a map; True when it did."""
        state = self._state()
        key = json.dumps([job["open"], sorted(job.get("skip_wmos") or [])])  # both act only while a map loads
        stale = state.get("key") != key or self.app.stat().st_mtime > state.get("started", 0)
        if not restart and not stale and self.running():
            return False
        self.stop()
        self.queue.mkdir(exist_ok=True)
        for f in self.queue.glob("*"):
            f.unlink()
        (self.queue / "job.json").write_text(json.dumps(job))  # before launch: the viewer opens the map it names
        process = subprocess.Popen([str(self.exe)], cwd=str(self.root))
        now = time.time()
        self.state_file.write_text(json.dumps({"key": key, "started": now, "shaders": self._shader_mtime()}))
        print(f"viewer started (pid {process.pid})", flush=True)
        return True

    # ---- Jobs -----------------------------------------------------------

    @contextlib.contextmanager
    def lock(self) -> Iterator[None]:
        """Hold the viewer; Windows lets go of it if this process dies."""
        import msvcrt

        with (self.root / "capture.lock").open("a+b") as handle:
            waiting = False
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if not waiting:
                        print("another capture is using the viewer; waiting for it", flush=True)
                        waiting = True
                    time.sleep(2)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def run(self, job: dict[str, Any], run_id: str, tiles: Path, *, restart: bool = False) -> dict[str, Any]:
        """
        Run one job to the end and return the viewer's report; its files are then in ``tiles``.

        Raises:
            CaptureError: The job failed, the viewer exited, or it took over an hour.
        """
        job = {**job, "id": f"{run_id}-{int(time.time())}", "out_dir": tiles.as_posix()}
        started = self._start_with(job, restart)
        if not started:
            state = self._state()
            if self._shader_mtime() > state.get("shaders", 0):
                job["reload_shaders"] = True
                self.state_file.write_text(json.dumps({**state, "shaders": self._shader_mtime()}))
            (self.queue / "job.json").write_text(json.dumps(job))
        done = self.queue / f"done-{job['id']}.json"
        begun = time.monotonic()
        while not done.exists():
            waited = time.monotonic() - begun
            if waited > 60 and not self.running():
                raise CaptureError(f"the viewer exited during {job['id']}")
            if waited > JOB_TIMEOUT_S:
                raise CaptureError(f"{job['id']} took over {JOB_TIMEOUT_S // 60} minutes")
            time.sleep(1)
        result: dict[str, Any] = json.loads(done.read_text())
        if not result.get("ok"):
            raise CaptureError(f"{job['id']} failed: {result.get('error')}")
        return result


# ---------------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------------


def next_run_dir(folder: Path, preview: bool) -> Path:
    """The next numbered run folder in ``folder``, created: ``001``, ``002-p``, ..."""
    folder.mkdir(parents=True, exist_ok=True)
    taken = [int(p.name.split("-")[0]) for p in folder.iterdir() if p.name.split("-")[0].isdigit()]
    out = folder / f"{max(taken, default=0) + 1:03d}{'-p' if preview else ''}"
    out.mkdir()
    return out


def recorded_positions(data: Path, arena: Arena) -> list[tuple[float, float]]:
    """World (X, Y) of up to ``CHECK_POINTS`` samples of the boss's ingested pulls on the background's floor."""
    import polars as pl

    files = []
    for listing in sorted((data / "events").glob("*/pulls.json")):
        for entry in json.loads(listing.read_text(encoding="utf-8")):
            pull = entry["pull"]
            path = listing.parent / "positions" / f"{pull['fight_id']}.parquet"
            if pull["encounter_id"] == arena.encounter_id and path.exists():
                files.append(path)
    if not files:
        return []
    frame = pl.concat([pl.read_parquet(f, columns=["x", "y", "map_id"]) for f in files])
    frame = frame.filter(pl.col("map_id") == arena.uimap_id)
    frame = frame.sample(min(CHECK_POINTS, len(frame)), seed=1)
    return [to_world(x, y) for x, y in zip(frame["x"], frame["y"], strict=True)]


def _draw(viewer: Viewer, job: dict[str, Any], run_id: str, tiles: Path, gamma: float, restart: bool = False) -> Any:
    viewer.run(job, run_id, tiles, restart=restart)
    img = image_steps.stitch(tiles, gamma)
    for f in ("liquid.json", "m2.json", "light.json"):  # what was drawn, kept beside the image for tuning
        if (tiles / f).exists():
            shutil.copy(tiles / f, tiles.parent / f)
    shutil.rmtree(tiles, ignore_errors=True)
    return img


def capture(viewer: Viewer, data: Path, name: str, arena: Arena, *, preview: bool, restart: bool) -> Path:
    """Render one background and return its run folder."""
    from PIL import Image

    merged = settings(name, arena)
    job = build_job(name, arena, preview=preview)
    out = next_run_dir(data / "arenas" / name, preview)
    run_id = f"{name}-{out.name}"
    begun = time.monotonic()
    img = _draw(viewer, job, run_id, out / "tiles", merged["gamma"], restart)
    if merged.get("post"):
        # a second pass with the venom painted flat magenta gives the exact liquid mask
        flat = {**job, "venom": {**(job.get("venom") or {}), "debug": True}}
        mask = image_steps.liquid_mask(_draw(viewer, flat, f"{run_id}-mask", out / "mask_tiles", 1.0))
        img = image_steps.venom_glow(img, mask, merged["post"], job["ppy"])
    if merged.get("room"):
        img.save(out / "unmasked.png")
        img = image_steps.room_only(img, job, job["ppy"], merged["room"])
    img.save(out / "image.png")
    small = img.copy()
    small.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
    small.save(out / "small.png")
    if points := recorded_positions(data, arena):
        image_steps.draw_positions(small, job, job["ppy"] * small.width / img.width, points).save(out / "check.png")
    record = {**arena.model_dump(exclude_none=True), "ppy": job["ppy"]}
    (out / "arena.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    seconds = round(time.monotonic() - begun)
    (out / "run.json").write_text(json.dumps({"seconds": seconds}))
    print(f"{name}/{out.name}: {img.width}x{img.height} in {seconds}s -> {out}", flush=True)
    return out


# ---------------------------------------------------------------------------
# The finished image
# ---------------------------------------------------------------------------

WEBP_QUALITY = 88  # carved stone stays sharp at 4x zoom


def latest_render(renders: Path, name: str, arena: Arena) -> Path:
    """
    The image of a background's newest full-size run.

    Raises:
        CaptureError: There is none, or it was rendered with other bounds, or its size is not the file's.
    """
    runs = [p for p in (renders / name).glob("*") if p.name.isdigit() and (p / "image.png").exists()]
    if not runs:
        raise CaptureError(f"{name}: no full-size render; run it without --preview")
    run = max(runs, key=lambda p: int(p.name))
    bounds = arena.bounds.model_dump()
    if json.loads((run / "arena.json").read_text(encoding="utf-8"))["bounds"] != bounds:
        raise CaptureError(f"{name}: run {run.name} was rendered with other bounds; render it again")
    want = image_steps.image_size(bounds, settings(name, arena)["ppy"])
    with Image.open(run / "image.png") as image:
        if image.size != want:
            raise CaptureError(f"{name}: run {run.name} is {image.width}x{image.height}, not {want[0]}x{want[1]}")
    return run / "image.png"


def art_folder(art: Path) -> Path:
    """
    The backgrounds' folder in the art repository's checkout.

    Raises:
        CaptureError: There is no checkout at ``art``.
    """
    if not (art / ".git").exists():
        raise CaptureError(
            f"{art}: no checkout of the private KhadBot-Art repository; clone it there or pass --art-dir"
        )
    return art / "arenas"


def with_image(text: str, digest: str) -> str:
    """A background file's text with ``image`` set to ``digest``, everything else as it was."""
    line = f"image: {digest}"
    if re.search(r"^image:.*$", text, re.M):
        return re.sub(r"^image:.*$", line, text, count=1, flags=re.M)
    return re.sub(r"\n*^capture:", f"\n{line}\n\ncapture:", text, count=1, flags=re.M)


def publish(renders: Path, name: str, arena: Arena, art: Path, folder: Path = DEFAULT_ARENAS_DIR) -> Path:
    """
    Write a background's newest full-size render as WebP to the art repository, and its SHA-256 into the background's
    file under ``folder``.

    Raises:
        CaptureError: The background has no file there (a draft), no render that matches it (``latest_render``), or the
            art repository isn't at ``art``.
    """
    file = next(folder.glob(f"*/{name}.yaml"), None)
    if file is None:
        raise CaptureError(f"{name}: a draft; move its file into config/arenas/ first")
    out = art_folder(art) / file.parent.name / f"{name}.webp"
    with Image.open(latest_render(renders, name, arena)) as image:
        out.parent.mkdir(parents=True, exist_ok=True)
        image.convert("RGB").save(out, format="WEBP", quality=WEBP_QUALITY, method=4)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    file.write_text(with_image(file.read_text(encoding="utf-8"), digest), encoding="utf-8", newline="\n")
    return out


# ---------------------------------------------------------------------------
# The review page
# ---------------------------------------------------------------------------


def changes(before: Mapping[str, Any], after: Mapping[str, Any], prefix: str = "") -> list[str]:
    """Every setting that differs between two runs, as ``path: old → new``."""
    out: list[str] = []
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        if isinstance(a, dict) and isinstance(b, dict):
            out += changes(a, b, f"{prefix}{key}.")
        elif a != b:
            out.append(f"{prefix}{key}: {json.dumps(a)} → {json.dumps(b)}")
    return out


PAGE_HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Arena captures</title><style>
body { background:#0b0d10; color:#d8dde3; font:14px/1.4 system-ui, sans-serif; margin:24px; }
h1 { font-size:18px; } h2 { font-size:16px; margin:28px 0 8px; } small { color:#8a939c; font-weight:normal; }
.cmp { position:relative; display:inline-block; max-width:100%; }
.cmp img { display:block; max-width:min(1400px, 95vw); }
.cmp .top { position:absolute; inset:0; overflow:hidden; }
.cmp input { position:absolute; left:0; right:0; bottom:-22px; width:100%; }
.ctl { margin-top:28px; } .ctl, .runs { color:#8a939c; } a { color:#7fb4ff; } code { color:#c9d4a8; } ul { margin:6px 0; }
</style></head><body><h1>Arena captures</h1>
"""
PAGE_SCRIPT = """<script>
for (const c of document.querySelectorAll('.cmp')) {
  const top = c.querySelector('.top'), r = c.querySelector('input[type=range]'), img = top.querySelector('img');
  const cur = img.src, set = () => top.style.clipPath = `inset(0 ${100 - r.value}% 0 0)`;
  r.oninput = set; set();
  const ov = c.parentElement.querySelector('.ov');
  ov.disabled = !c.dataset.check;
  ov.onchange = () => img.src = ov.checked ? c.dataset.check : cur;
}
</script></body></html>
"""


def _card(folder: Path) -> str:
    runs = sorted((p for p in folder.iterdir() if (p / "small.png").exists()), key=lambda p: p.name)
    if not runs:
        return ""
    cur, prev = runs[-1], runs[-2] if len(runs) > 1 else None

    def src(run: Path, file: str) -> str:
        return html.escape(f"{folder.name}/{run.name}/{file}")

    def record(run: Path) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads((run / "arena.json").read_text(encoding="utf-8"))
        return loaded

    diff = changes(record(prev), record(cur)) if prev else ["first run"]
    check = src(cur, "check.png") if (cur / "check.png").exists() else ""
    seconds = json.loads((cur / "run.json").read_text())["seconds"]
    older = " ".join(f'<a href="{src(r, "image.png")}">{r.name}</a>' for r in reversed(runs))
    return f"""<section><h2>{html.escape(folder.name)} <small>run {cur.name} · {seconds} s</small></h2>
<div class="cmp" data-check="{check}"><img alt="previous" src="{src(prev or cur, "small.png")}">
<div class="top"><img alt="this run" src="{src(cur, "small.png")}"></div>
<input type="range" min="0" max="100" value="100" aria-label="compare"></div>
<p class="ctl">Slider: left = previous ({prev.name if prev else "none"}), right = this run.
<label><input type="checkbox" class="ov"> positions</label> · <a href="{src(cur, "image.png")}">full size</a></p>
<ul>{"".join(f"<li><code>{html.escape(c)}</code></li>" for c in diff)}</ul><p class="runs">All runs: {older}</p></section>
"""


def write_page(renders: Path) -> Path:
    """Rebuild ``index.html``: each background's last two runs under a slider, and what changed between them."""
    renders.mkdir(parents=True, exist_ok=True)
    cards = "".join(_card(d) for d in sorted(renders.iterdir()) if d.is_dir())
    page = renders / "index.html"
    page.write_text(PAGE_HEAD + (cards or "<p>No runs yet.</p>") + PAGE_SCRIPT, encoding="utf-8")
    return page


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def pick(names: Sequence[str], folder: Path = DEFAULT_ARENAS_DIR) -> dict[str, Arena]:
    """
    The backgrounds ``names`` stand for: registered names, paths to files elsewhere, or ``all``.

    Raises:
        ConfigurationError: A name is neither, or a file is invalid.
    """
    known = load_arenas(folder).by_name
    if list(names) == ["all"]:
        return dict(known)
    picked: dict[str, Arena] = {}
    for name in names:
        path = Path(name)
        if name in known:
            picked[name] = known[name]
        elif path.suffix == ".yaml" and path.is_file():
            picked[path.stem] = load_arena(path)
        else:
            raise ConfigurationError(f"{name}: not an arena background; known: {', '.join(known) or 'none'}")
    return picked


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render arena backgrounds with a patched copy of wow.export.")
    parser.add_argument("--data-dir", type=Path, help="data folder (default: KHADBOT_DATA_DIR of the main checkout)")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup", help="make or update the patched copy")
    setup.add_argument("--source", type=Path, help="wow.export's folder (default: %%LOCALAPPDATA%%\\wow.export)")
    run = commands.add_parser("run", help="render backgrounds")
    run.add_argument("names", nargs="+", help="background names, paths to draft files, or `all`")
    run.add_argument("--preview", action="store_true", help=f"{PREVIEW_PPY} pixels per yard instead of the full size")
    run.add_argument("--restart", action="store_true", help="reload the map first")
    done = commands.add_parser("publish", help="write finished renders to the private art repository")
    done.add_argument("names", nargs="+", help="background names, or `all`")
    done.add_argument("--art-dir", type=Path, help="the KhadBot-Art checkout (default: beside the main checkout)")
    commands.add_parser("stop", help="close the capture viewer")
    commands.add_parser("page", help="rebuild the review page")
    args = parser.parse_args(argv)
    load_dotenv()
    data = args.data_dir or data_root()
    viewer = Viewer(data / "tools" / "wowexport-capture")
    try:
        if args.command == "stop":
            viewer.stop()
        elif args.command == "setup":
            viewer.root.mkdir(parents=True, exist_ok=True)
            with viewer.lock():
                viewer.setup(args.source)
        elif args.command == "run":
            arenas = pick(args.names)
            for name, arena in arenas.items():
                settings(name, arena)  # every file's settings checked before the first long render
            viewer.root.mkdir(parents=True, exist_ok=True)
            with viewer.lock():
                viewer.setup()
                for i, (name, arena) in enumerate(arenas.items()):
                    capture(viewer, data, name, arena, preview=args.preview, restart=args.restart and i == 0)
        elif args.command == "publish":
            for name, arena in pick(args.names).items():
                out = publish(data / "arenas", name, arena, args.art_dir or art_root())
                print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")
        if args.command in ("run", "page"):
            print(write_page(data / "arenas"))
    except (CaptureError, ConfigurationError, wowexport_patch.PatchError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
