# Arena backgrounds

The replay's floor: the room seen from above, rendered from the game client's own geometry, models and lights. A boss
without one is drawn on a plain grid. Each background is one file, `config/arenas/<season>/<encounter_id>-<slug>.yaml`,
holding which boss, floor, bounds and phases it covers (`src/khadbot/api/arenas.py`) and the settings it was rendered
with, so anyone can render it again and change one thing. A season's folder is `<WCL zone ID>-<season>` and holds the
bosses of all its raids.

The finished images are Blizzard's art on the terms in [game-art.md](../game-art.md#terms), so they never enter this
repository. They live in the private repository `KhadBot-Art`, under the same names, and each file here holds its
image's SHA-256 (`image`). `scripts/dev/setup.ps1` clones it beside the main checkout for an account that
can read it.

Tuning notes per season: [Midnight Season 2](midnight-season-2.md), [Midnight Season 3](midnight-season-3.md).

## Setup

Needs Windows, the game, and [wow.export](https://www.kruithne.net/wow.export/) (MIT), opened once on the game install
so it remembers the path.

    uv run python scripts/data/arena_capture/capture.py setup

This copies the installed wow.export to `<data>/tools/wowexport-capture/` and patches the copy
(`wowexport_patch.py`); the installed app is only read. The copy has its own profile, never updates itself and never
uploads the game's cache files. `run` repeats the step whenever the patch or `capture.js` differs from the copy's, so
setup is optional after the first time.

`<data>` is `KHADBOT_DATA_DIR`; a relative one is taken from the main checkout, so every worktree and session shares
one copy and one set of renders. One run uses the viewer at a time and the next waits for it.

The patch is written for wow.export 0.2.21. After an upgrade, delete the copy and run `setup`: an edit whose place in
the code moved stops it and names the piece.

## Rendering

    uv run python scripts/data/arena_capture/capture.py run 3421-the_twin_fangs --preview

- `--preview` renders 3.2 pixels per yard; without it a render has the file's `ppy` (16). `all` renders every file, and
  a path to a `.yaml` elsewhere renders a draft.
- The viewer stays open. A preview takes 30 to 90 s on a loaded map; a cold start adds a few minutes. The map reloads
  only when `map` or `skip_wmos` changes, or with `--restart`.
- Each run is kept in `<data>/arenas/<name>/<NNN>[-p]/`: `image.png`; `unmasked.png` before the room outline;
  `check.png` with recorded positions over it; `m2.json`, `liquid.json` and `light.json`, what was drawn; `arena.json`,
  the file as run.
- `<data>/arenas/index.html` shows each background's last two runs under a slider and which settings changed.

`check.png` is the test of a background: players must stand on the floor, never in a wall. It needs the boss's pulls
ingested.

## Publishing

    uv run python scripts/data/arena_capture/capture.py publish 3421-the_twin_fangs

writes the latest full-size render as WebP (about 1 MB, a tenth of the PNG) to `KhadBot-Art` and its SHA-256 into the
background's file. Commit both, each in its own repository. It refuses a render made with other bounds, since the image
would lie wrongly under the positions. Publish finished images only; previews and trials stay in `<data>`.

    uv run python scripts/data/upload_arenas.py

then stores the images in the blob store the environment picks (`wiring.blob_store()`), as `art/arenas/<name>.webp` with
an index the API reads; `--dry-run` only checks. It refuses an image whose hash isn't the one its file names. Upload to
a bucket the way [game-art.md](../game-art.md#uploading-to-the-dev-loops-bucket) says for the other art, before or
after deploying the changed file: until both agree, `GET /v1/art/arenas` leaves the background out and the replay draws
a plain grid.

## The camera

- **Coordinates.** World X is north and up the image; world Y is west and to its left. A WCL sample's `x, y` are
  `-100 * Y, 100 * X` ([positions](../wcl/positions.md)). `bounds` is the rectangle the image covers, exactly.
- **Perspective** (`plane_z` set): one eye 276 yards above the floor's height, over the centre of the bounds. The world
  matches the image exactly at `plane_z`; something `d` yards higher or lower is drawn off by about `d / 276` of its distance
  from the centre. Walls lean outward and show their faces. The default. `eye_z` moves the eye: a higher one shifts
  other heights less and shows less of the walls, for a room with two floors.
- **Orthographic** (no `plane_z`): every height lines up and walls show no faces. For an arena fought on at several
  heights.
- **`cam_z`** is the cut: nothing above it is drawn. Set it below the ceiling and above the walls worth showing.
- **Finding `plane_z`.** Render with `dump_files: <dir>` and `dump_groups: true` (buildings) or `dump_terrain: <dir>`
  (natural ground) and read the height of the surface under recorded positions. Position samples have no height.

One square tile covers the whole arena: animated surfaces differ between frames, so joined tiles show seams. It is at
most 5760 pixels, the viewer's largest drawing surface: a larger arena needs a lower `ppy`. `tile_px` overrides it.

## Settings

Everything under `capture:` in a file. `capture.py`'s `DEFAULTS` holds the shared ones; an unknown name is an error.

| Setting | What it does |
|---|---|
| `map` | `map_dir`, `map_id` and `map_name` of the client map; `product: wowxptr` reads the PTR client from the same install |
| `ppy`, `gamma` | Pixels per yard (16) and the final brightness curve (0.7; lower is brighter) |
| `ambient` | `mul` and `add` on the zone's room light, RGB. Below 1 lets the coloured lights dominate. `direct` scales the zone's sun, which the viewer shines on indoor floors too: 0 in a closed room |
| `light_pos` | World point the zone light is read at; a point in the room, since the eye is above it |
| `local_lights` | The client's own lights. `gain` scales a building's, `source_gain` a model's; `range` scales how far they reach; `core` and `core_radius` the glow right at a flame; `limit` caps piled-up light; `max_reach` leaves out lights reaching further than that many yards, which shine through walls from other rooms; `glow` gives light to models, by name, that look lit but carry none (`end` is its reach in yards) |
| `depth_fade` | Room fog. Nothing at height `top`, `strength` at `range` yards below; `color` RGB; `wisps` breaks it up (`size` in yards, `contrast`, `light` it picks up); `outside` is the share natural ground gets |
| `venom` | How texture-set liquids are drawn: two layers at scales `uv1` and `uv2`, `gain`, `alpha`, `tint`, and a brighter edge (`shore_*`) where shallow |
| `post` | Venom's light, added after the render: `shore` brightens its edge, `spill` lights the stone beside it, over `yards` |
| `liquid_clip` | No liquid outside it: `[X, Y, radius]`, or a box `[X, Y, half width, half depth, turn in degrees]` |
| `skip_pools` | Building pools left out, by WMO group index |
| `skip_wmos` | Buildings left out, by file ID |
| `skip_models` | Models left out: a pattern on the file name |
| `tint_models`, `tint_names` | A colour and strength for one model by file ID, or for models by name pattern |
| `lift_models` | Models drawn that many yards lower, to bring one under the cut |
| `room` | `outline`, points on the image in world X, Y; everything outside fades to black over `feather` yards, or to `outside`, a share of its brightness, where the surroundings belong to the picture |

## Tuning a background

1. Bounds from recorded positions plus room for the walls, `plane_z` from the geometry, `cam_z` under the ceiling.
   Preview, and check positions.
2. Light: dark rooms lit by their own coloured lights, as in the game. A pale, flat room has the zone's sun
   (`ambient.direct`) or another room's lights (`max_reach`) on it: `lights.json` lists every light drawn. Lower
   `ambient` (0.7) before raising `gain`. A lamp's surroundings should take its colour and the lamp itself not burn out.
3. Venom: start from the values the raid's other rooms share.
4. Fog: `top` a few yards below the fighting floor, so the floor stays clear; the colour from the building's own fog
   records, darkened; faint enough that walls stay readable through it.
5. What doesn't belong: `m2.json` names each model and where it stands. Skip effects that draw as solid shapes and
   pools of neighbouring rooms, then outline the room to drop corridors.
6. Compare previews at true brightness, then render full size.
