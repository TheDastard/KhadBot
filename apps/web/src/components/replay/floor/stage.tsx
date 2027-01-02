// apps/web/src/components/replay/floor/stage.tsx
//
// The replay's floor: one 2D canvas, sized by a ResizeObserver, drawn by draw.ts. It never runs its own loop: it
// redraws once on every change of its clock (clock.ts: the page's playhead, or a loop of its own; while playing, one
// change and one draw per animation frame) and once when anything else it draws changes (layers, the followed player,
// the view, the size, the theme).
//
// Two sizes of it. On the Replay tab it takes the column's width and a height in proportion, and the pointer and keys
// below work. In the pop-up window (mini-replay.tsx, `still`) it fills its box, is one picture with a fixed label (no
// pointer, keys or zoom), and shows only the part of the floor the raid used in `cropMs`.
//
// The pointer: the wheel zooms around the pointer (1x to 4x; wheeling out at 1x scrolls the page), a drag pans, a
// click selects the hit, failed hit, death or enemy cast mark under it (`onSelectMark`: its `?ref` and `?c`, as the
// timeline's marker sets them) or follows the player marker under it (`onFollow`); hovering an NPC writes how old its
// sample is, or when it died; hovering a player links them to their raid frame (`link`, link.ts, whose player is ringed
// wherever they were pointed at, redrawing the floor without rendering it). Bosses and adds are drawn with their
// portraits (portraits.ts) once loaded; a boss without one gets its journal portrait (`bossPortraitSrc`). The zoom buttons and + - 0 on the focused floor do the same from the keyboard. Over the frame it rings the
// selected moment's spots (draw-selection.ts) and dims the players the lens doesn't keep (lenses.ts), and reports both
// on the canvas for tests (`data-selection`, `data-spots`, `data-distance`, `data-dimmed`, `data-linked`,
// `data-npc-states`, `data-initials`, `data-layers`: the scene's layers with something in this pull, `data-labels` and
// `data-labels-dropped`: their words drawn, and how many found no place, `data-npc-art`: how many NPCs have their portrait, `data-boss-art`, `data-floor-art`: the image's path, or `grid`).

"use client";

import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { formatClock } from "@/lib/format";

import { artWidthPx, useArenaImages, type WantedArena } from "./arena-images";
import { PAGE_CLOCK, type Clock } from "../clock";
import { buildFrame, drawScene, hitTest, INITIALS_ZOOM, readPalette, type Frame, type Palette } from "./draw";
import { clampView, cropBounds, makeView, MAX_ZOOM, RESET_VIEW, samplesBounds, usableSource, zoomAt, type Bounds, type FloorSource, type ViewState } from "../floor-geometry";
import { describeDistance, describePlaced, drawSelection, placeSelection, selectionBoxes } from "./draw-selection";
import { FloorCache } from "./floor-cache";
import { LabelPlacer, type Box } from "../labels";
import type { Overlay } from "../layers/index";
import type { LinkStore } from "../link";
import { lensKeeps, type LensId } from "../lenses";
import { activeMarks, type Mark } from "../moments/marks";
import { useNpcPortraits } from "./portraits";
import type { Selection } from "../selection";
import type { Layers } from "../settings";
import { floorAt, npcMarks, type Unit } from "../tracks";

/** Whether the reader asked for reduced motion; false on the server. */
export function useReducedMotion(): boolean {
  return useSyncExternalStore(
    (listener) => {
      const mq = window.matchMedia?.("(prefers-reduced-motion: reduce)");
      mq?.addEventListener?.("change", listener);
      return () => mq?.removeEventListener?.("change", listener);
    },
    () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false,
    () => false,
  );
}

/** A key that changes whenever the theme on <html> does (class or data-theme), for re-reading the palette. */
function useThemeKey(): string {
  return useSyncExternalStore(
    (listener) => {
      const observer = new MutationObserver(listener);
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-theme", "style"] });
      return () => observer.disconnect();
    },
    () => `${document.documentElement.className}|${document.documentElement.dataset.theme ?? ""}`,
    () => "",
  );
}

const DRAG_PX = 4;
const WHEEL_STEP = 1.25;
/** How long the view rests before the other phases' floors are painted for it. */
const PAINT_AHEAD_MS = 300;

/** Where the zoom buttons are over the floor (three of 32 px, 12 px from its top right corner). */
const zoomButtonsBox = (width: number): Box => ({ x: width - 44, y: 12, w: 32, h: 108 });

/** How many NPCs on the floor are fresh, stale and dead, for tests: `fresh:2 stale:1 dead:0`. */
export function describeNpcStates(frame: Pick<Frame, "npcs">): string {
  const n = { fresh: 0, stale: 0, dead: 0 };
  for (const p of frame.npcs) n[p.at.state ?? "fresh"] += 1;
  return `fresh:${n.fresh} stale:${n.stale} dead:${n.dead}`;
}

export interface StageProps {
  units: readonly Unit[];
  marks: readonly Mark[];
  markTimes: readonly number[];
  layers: Layers;
  followKey: string | null;
  durationMs: number;
  /** What can be drawn under a floor at a moment, best first (floor-geometry.ts, `floorSources`). */
  sourcesAt: (uimapId: number | null, ms: number) => readonly FloorSource[];
  /** When the arena can change: the pull's start and each phase's. Every image is loaded ahead. */
  phaseStarts: readonly number[];
  onSelectMark?: (mark: Mark) => void;
  onFollow?: (unit: Unit) => void;
  /** The floor drawn changed (several floors in one pull). */
  onFloor?: (uimapId: number | null) => void;
  /** What the floor is drawn from changed. */
  onSource?: (kind: FloorSource["kind"]) => void;
  /** The selected moment, drawn at its spots (draw-selection.ts); null without one. */
  selection?: Selection | null;
  /** Which players stay bright (lenses.ts). */
  lens?: LensId;
  /** The player pointed at here or on their raid frame, ringed and named; the pointer on a marker sets it. */
  link?: LinkStore;
  /** The boss's journal portrait, for a boss without its own (portraits.ts); absent or failing, the plain disc. */
  bossPortraitSrc?: string;
  /** What it draws the moment from: the page's playhead unless given. */
  clock?: Clock;
  /** A picture that fills its box, read out as this label. */
  still?: string;
  /** Players ringed and named for as long as they are drawn, by unit key. */
  ringed?: ReadonlySet<string> | null;
  /** Show the part of the floor the players used between these times, not the whole pull's. */
  cropMs?: readonly [number, number] | null;
  /** The layers drawn from the pull's scene (use-scene.ts); null or absent while it loads or without one. */
  overlay?: Overlay | null;
}

/** Memoized: the replay around it renders for things that change nothing here. */
export const ReplayStage = memo(function ReplayStage(props: StageProps) {
  const { units, marks, markTimes, layers, followKey, sourcesAt, phaseStarts, onFloor, onSource, durationMs, selection = null, lens = "everyone" } = props;
  const { link, bossPortraitSrc, clock = PAGE_CLOCK, still, ringed = null, cropMs = null, overlay = null } = props;
  const fills = still !== undefined;
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [view, setView] = useState<ViewState>(RESET_VIEW);
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  const reducedMotion = useReducedMotion();
  const themeKey = useThemeKey();
  const [floorCache] = useState(() => new FloorCache());
  const [placer] = useState(() => new LabelPlacer());
  const frameRef = useRef<{ frame: Frame; floor: number; marks: ReturnType<typeof activeMarks> } | null>(null);
  const floorRef = useRef<number | null>(null);
  const sourceRef = useRef<FloorSource["kind"] | null>(null);
  const [floor, setFloor] = useState<number | null>(null);

  // Size: the column's width, and a height in proportion (320 to 560 px); or the box it fills.
  useLayoutEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const measure = ({ width: w, height }: { width: number; height: number }) =>
      setSize({ w: Math.round(w), h: Math.round(fills ? height : Math.min(560, Math.max(320, w * 0.62))) });
    measure(el.getBoundingClientRect());
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => measure(entries[0]?.contentRect ?? { width: 0, height: 0 }));
    observer.observe(el);
    return () => observer.disconnect();
  }, [fills]);

  // The crop of every floor the pull's samples are on, worked out once.
  const boundsMap = useMemo(() => {
    const tracks = units.map((u) => u.track);
    const floors = new Set(tracks.flatMap((t) => t.uimap_id));
    const crop = (f: number) => (cropMs && cropBounds(units, f, cropMs)) || samplesBounds(tracks, f);
    return new Map<number, Bounds | null>([...floors].map((f) => [f, crop(f)]));
  }, [units, cropMs]);
  const boundsByFloor = useCallback((floor: number) => boundsMap.get(floor) ?? null, [boundsMap]);

  // Arena backgrounds: the image every phase draws on this floor, loaded and decoded ahead (arena-images.ts), so neither
  // a scrub nor a change of phase waits for one or shows the grid. Sharp up to 2x, and to 4x once the reader zooms past
  // that: four times the pixels, which few look at.
  const sharpTo = fills ? 1 : view.zoom > 2 ? MAX_ZOOM : 2;
  const wanted = useMemo(() => {
    const bounds = floor === null ? null : boundsByFloor(floor);
    if (!bounds || size.w <= 0 || size.h <= 0) return [];
    const dpr = window.devicePixelRatio || 1;
    return phaseStarts.map((ms) =>
      sourcesAt(floor, ms).flatMap((s): WantedArena[] =>
        "url" in s ? [{ url: s.url, widthPx: artWidthPx(s, bounds, size.w, size.h, dpr, sharpTo) }] : [],
      ),
    );
  }, [floor, boundsByFloor, size, phaseStarts, sourcesAt, sharpTo]);
  const images = useArenaImages(wanted);
  const playerUnits = useMemo(() => units.filter((u) => u.kind === "player"), [units]);
  const enemyMarks = useMemo(() => npcMarks(units), [units]);
  const npcPortraits = useNpcPortraits(units);
  const [bossImage, setBossImage] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    if (!bossPortraitSrc) return;
    let live = true;
    const img = new Image();
    img.onload = () => live && setBossImage(img);
    img.onerror = () => live && setBossImage(null);
    img.src = bossPortraitSrc;
    return () => {
      live = false;
    };
  }, [bossPortraitSrc]);
  const portrait = bossPortraitSrc && bossImage?.src === bossPortraitSrc ? bossImage : null;

  // The tokens, read again whenever the theme changes.
  const [palette, setPalette] = useState<Palette | null>(null);
  useLayoutEffect(() => {
    if (canvasRef.current) setPalette(readPalette(canvasRef.current));
  }, [themeKey]);

  /** What the floor is painted from at a moment, and the painting, kept until something in it changes. */
  const floorAtMoment = useCallback(
    (floor: number, bounds: Bounds, ms: number) => {
      const dpr = window.devicePixelRatio || 1;
      const v = makeView(bounds, size.w, size.h, clampView(view, bounds, size.w, size.h));
      const source = usableSource(sourcesAt(floor, ms), (url) => images[url] === "failed");
      const url = "url" in source ? source.url : null;
      const art = url ? images[url] : undefined;
      const image = art && art !== "failed" ? art.image : null;
      const key = [size.w, size.h, dpr, view.zoom, view.panX, view.panY, themeKey, image?.width].join("|");
      const paint = (palette: Palette) => floorCache.painted(`${floor}|${url}`, key, v, dpr, bounds, source, image, palette);
      return { v, source, url, image, paint };
    },
    [size, view, sourcesAt, images, themeKey, floorCache],
  );

  // The other phases' floors, painted while nothing happens, so the first jump into one costs no more than any other.
  useEffect(() => {
    const bounds = floor === null ? null : boundsByFloor(floor);
    if (floor === null || !bounds || !palette || size.w <= 0 || size.h <= 0) return;
    const left = [...phaseStarts];
    let timer = window.setTimeout(function next() {
      const ms = left.shift();
      if (ms === undefined) return;
      floorAtMoment(floor, bounds, ms).paint(palette);
      timer = window.setTimeout(next, 50);
    }, PAINT_AHEAD_MS);
    return () => window.clearTimeout(timer);
  }, [floor, boundsByFloor, palette, size, phaseStarts, floorAtMoment]);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas || !palette || size.w <= 0 || size.h <= 0) return;
    const started = performance.now();
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const ms = Math.min(durationMs, Math.max(0, clock.now() ?? 0));
    const floor = floorAt(units, ms);
    if (floor !== floorRef.current) {
      floorRef.current = floor;
      setFloor(floor);
      onFloor?.(floor);
    }
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size.w, size.h);
    const bounds = floor === null ? null : boundsByFloor(floor);
    if (floor === null || !bounds) {
      ctx.fillStyle = palette.bg;
      ctx.fillRect(0, 0, size.w, size.h);
      frameRef.current = null;
      return;
    }
    const { v, source, url, image, paint } = floorAtMoment(floor, bounds, ms);
    if (source.kind !== sourceRef.current) {
      sourceRef.current = source.kind;
      onSource?.(source.kind);
    }
    ctx.drawImage(paint(palette), 0, 0, size.w, size.h);
    const frame = buildFrame(units, ms, floor, v, layers.npcs);
    const active = activeMarks(marks, markTimes, ms, reducedMotion);
    const keeps = lensKeeps(lens, { players: playerUnits, selection, followKey, ms });
    const linkedKey = link?.get() ?? null;
    const placed = placeSelection(selection, ms, floor, v, layers.judged);
    const drawn = drawScene(ctx, {
      view: v,
      floor,
      frame,
      marks: active,
      layers,
      followKey,
      reducedMotion,
      palette,
      hoverKey,
      keeps,
      zoom: view.zoom,
      linkedKey,
      ringed,
      npcMarks: enemyMarks,
      npcPortraits,
      bossImage: portrait,
      overlay,
      placer,
      now: started,
      keepClear: overlay ? [...(fills ? [] : [zoomButtonsBox(size.w)]), ...selectionBoxes(ctx, placed)] : [],
    });
    drawSelection(ctx, placed, palette);
    canvas.dataset.floorArt = image && url ? new URL(url, window.location.href).pathname : source.kind;
    canvas.dataset.selection = selection?.ref ?? "";
    canvas.dataset.spots = describePlaced(placed);
    canvas.dataset.distance = describeDistance(placed);
    canvas.dataset.layers = overlay?.layers.map((l) => l.id).join(" ") ?? "";
    canvas.dataset.labels = drawn?.labels.map((l) => l.text).join("|") ?? "";
    canvas.dataset.labelsDropped = String(drawn?.dropped ?? 0);
    canvas.dataset.dimmed = keeps ? String(frame.players.filter((pl) => !keeps.has(pl.unit.key)).length) : "0";
    frameRef.current = { frame, floor, marks: active };
    canvas.dataset.ms = String(Math.round(ms));
    canvas.dataset.drawMs = (performance.now() - started).toFixed(2);
    canvas.dataset.players = String(frame.players.length);
    canvas.dataset.npcs = String(frame.npcs.length);
    canvas.dataset.npcStates = describeNpcStates(frame);
    canvas.dataset.linked = linkedKey && frame.players.some((pl) => pl.unit.key === linkedKey) ? linkedKey : "";
    canvas.dataset.initials = view.zoom >= INITIALS_ZOOM ? "on" : "off";
    canvas.dataset.npcArt = String(frame.npcs.filter((n) => npcPortraits.has(n.unit.key)).length);
    canvas.dataset.bossArt = portrait ? "image" : "fallback";
    // A picture that plays by itself keeps one label, so it isn't read out again and again.
    canvas.setAttribute("aria-label", still ?? `The raid's positions at ${formatClock(ms)}`);
  }, [clock, still, ringed, durationMs, palette, size, units, playerUnits, boundsByFloor, view, floorAtMoment, layers, marks, markTimes, reducedMotion, followKey, hoverKey, onFloor, onSource, selection, lens, link, enemyMarks, npcPortraits, portrait, overlay, placer, fills]);

  // The backing store follows the size and the screen's pixel ratio.
  useLayoutEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || size.w <= 0) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(size.w * dpr);
    canvas.height = Math.round(size.h * dpr);
  }, [size]);

  useLayoutEffect(() => {
    draw();
    const offClock = clock.subscribe(draw);
    const offLink = link?.subscribe(draw);
    return () => {
      offClock();
      offLink?.();
    };
  }, [draw, clock, link]);

  // ---- The pointer -------------------------------------------------------
  const press = useRef<{ x: number; y: number; panX: number; panY: number; dragging: boolean; id: number } | null>(null);
  const local = (e: { clientX: number; clientY: number }) => {
    const r = canvasRef.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top] as const;
  };
  const latest = useRef({ view, size, props });
  useLayoutEffect(() => {
    latest.current = { view, size, props };
  });

  const zoomBy = useCallback(
    (factor: number, at?: readonly [number, number]) => {
      const { size: s } = latest.current;
      const floor = floorRef.current;
      const bounds = floor === null ? null : boundsByFloor(floor);
      if (!bounds) return;
      setView((v) => zoomAt(v, factor, at?.[0] ?? s.w / 2, at?.[1] ?? s.h / 2, bounds, s.w, s.h));
    },
    [boundsByFloor],
  );
  const reset = useCallback(() => setView(RESET_VIEW), []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || fills) return;
    const onWheel = (event: WheelEvent) => {
      if (event.deltaY === 0) return;
      const out = event.deltaY > 0;
      if (out && latest.current.view.zoom <= 1) return; // the whole floor already: the page scrolls
      event.preventDefault();
      zoomBy(out ? 1 / WHEEL_STEP : WHEEL_STEP, local(event));
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [zoomBy, fills]);

  // The player under the pointer, told to the raid frames only when it changes.
  const pointedAt = useRef<string | null>(null);
  const linkPlayer = (key: string | null) => {
    if (pointedAt.current === key) return;
    pointedAt.current = key;
    latest.current.props.link?.set(key);
  };

  const onPointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    press.current = { x: e.clientX, y: e.clientY, panX: view.panX, panY: view.panY, dragging: false, id: e.pointerId };
  };
  const onPointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const p = press.current;
    if (p && p.id === e.pointerId) {
      const dx = e.clientX - p.x;
      const dy = e.clientY - p.y;
      if (!p.dragging && Math.hypot(dx, dy) >= DRAG_PX && view.zoom > 1) {
        p.dragging = true;
        e.currentTarget.setPointerCapture?.(e.pointerId);
      }
      if (p.dragging) {
        const floor = floorRef.current;
        const bounds = floor === null ? null : boundsByFloor(floor);
        if (bounds) setView((v) => clampView({ ...v, panX: p.panX + dx, panY: p.panY + dy }, bounds, size.w, size.h));
        return;
      }
    }
    const f = frameRef.current;
    if (!f) return;
    const [x, y] = local(e);
    const hit = hitTest({ view: makeView(boundsByFloor(f.floor)!, size.w, size.h, view), frame: f.frame, marks: f.marks, layers, floor: f.floor, npcPortraits, zoom: view.zoom, overlay, reducedMotion }, x, y);
    e.currentTarget.style.cursor = hit && (hit.kind !== "npc" || hit.mark) ? "pointer" : view.zoom > 1 ? "grab" : "default";
    setHoverKey(hit?.kind === "npc" ? hit.placed.unit.key : null);
    linkPlayer(hit?.kind === "player" ? hit.placed.unit.key : null);
  };
  const onPointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const p = press.current;
    press.current = null;
    if (!p || p.id !== e.pointerId || p.dragging) return;
    const f = frameRef.current;
    if (!f) return;
    const bounds = boundsByFloor(f.floor);
    if (!bounds) return;
    const [x, y] = local(e);
    const hit = hitTest({ view: makeView(bounds, size.w, size.h, clampView(view, bounds, size.w, size.h)), frame: f.frame, marks: f.marks, layers, floor: f.floor, npcPortraits, zoom: view.zoom, overlay, reducedMotion }, x, y);
    if (hit && "mark" in hit && hit.mark) latest.current.props.onSelectMark?.(hit.mark);
    else if (hit?.kind === "player") latest.current.props.onFollow?.(hit.placed.unit);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.target !== e.currentTarget || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      zoomBy(WHEEL_STEP);
    } else if (e.key === "-") {
      e.preventDefault();
      zoomBy(1 / WHEEL_STEP);
    } else if (e.key === "0") {
      e.preventDefault();
      reset();
    }
  };

  if (fills) {
    return (
      <div className="relative size-full min-w-0 overflow-hidden bg-bg" ref={wrapRef}>
        <canvas ref={canvasRef} role="img" aria-label={still} data-testid="replay-canvas" className="absolute inset-0 block" style={{ width: size.w, height: size.h }} />
      </div>
    );
  }
  return (
    <div className="relative min-w-0 bg-bg" ref={wrapRef}>
      <div
        tabIndex={0}
        role="group"
        aria-label="Replay floor"
        aria-describedby="replay-keys"
        data-testid="replay-floor"
        onKeyDown={onKeyDown}
        className="outline-none focus-visible:ring-2 focus-visible:ring-info focus-visible:ring-inset"
      >
        <canvas
          ref={canvasRef}
          role="img"
          aria-label="The raid's positions"
          data-testid="replay-canvas"
          className="block touch-none select-none"
          style={{ width: size.w || "100%", height: size.h || 320 }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => (press.current = null)}
          onPointerLeave={() => {
            setHoverKey(null);
            linkPlayer(null);
          }}
        />
      </div>
      <div role="group" aria-label="Floor zoom" className="absolute top-3 right-3 flex flex-col gap-1.5">
        <ZoomButton label="Zoom in on the floor" onClick={() => zoomBy(WHEEL_STEP)} disabled={view.zoom >= 4}>
          <path d="M7 2v10M2 7h10" />
        </ZoomButton>
        <ZoomButton label="Zoom out of the floor" onClick={() => zoomBy(1 / WHEEL_STEP)} disabled={view.zoom <= 1}>
          <path d="M2 7h10" />
        </ZoomButton>
        <ZoomButton label="Reset the floor's zoom" onClick={reset} disabled={view.zoom <= 1}>
          <path d="M2 5V2h3M12 5V2H9M2 9v3h3M12 9v3H9" />
        </ZoomButton>
      </div>
    </div>
  );
});

function ZoomButton({
  label,
  onClick,
  disabled,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="inline-flex size-8 items-center justify-center rounded-sm border border-line bg-s2 text-ink hover:bg-s3 disabled:text-mut disabled:opacity-60"
    >
      <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.6">
        {children}
      </svg>
    </button>
  );
}
