// apps/web/src/components/timeline/timeline-chart.tsx
//
// The timeline itself: lanes on one time scale, drawn with visx. Loaded only in the browser (pull-timeline.tsx,
// next/dynamic with ssr: false), behind a placeholder of the same height.
//
// Layers, bottom to top:
//   1. an SVG (visx Group, scaleLinear, Brush): lane backgrounds, phase bands, the raid buff bands (Bloodlust and its
//      kin, shaded across every lane), tick lines and labels, the cutoff line and its label, the zoomed window, and
//      the brush that picks a window (30 s at most);
//   2. the markers, real <button>s placed by percentage over the lanes, so they are focusable, named, and need no
//      pixel width to lay out. The group is one tab stop: arrow keys move focus between the drawn markers in time
//      order across lanes (roving tabindex), Enter or a click selects (`onSelect`, with a mechanic's cluster number),
//      Escape clears, Z zooms to 10 s;
//   3. one tooltip for the marker under the pointer or with keyboard focus, in a portal.
//
// Burn windows (an encounter file's stretches to spend offensives in) get a row of their own right above the offensive
// lane, as damage windows sit above raid defensives: one labelled button per occurrence ("VH 2 · 2 held"), warn-toned
// when an offensive was held through a critical window, muted ("· 2 to check") through an optimal one, and the
// occurrence shaded over that row and the offensive lane. A damage
// window's button adds a muted "· n ready" (raid and external defensives ready and not used), and a death whose player
// had a personal ready gets a warn cap above its bar. Questions (`prompt` items) never count in these numbers.
//
// Cooldown lanes (markers.ts sorts casts into them): raid buffs (a labelled button in its own row over the band),
// raid defensives, externals and battle rez (each cast its spell icon with a tail as long as the effect lasted and
// the caster, `→ recipient` for externals and rezzes, packed into rows), offensive (a density strip, or with the
// "Offensive per player" toggle one row per caster), personals (shown for the selected death's player, or for every
// player with the "Every player's personals" toggle). The toggles are component state: they change what is drawn,
// not what is selected, so a shared link doesn't carry them. Other utility casts aren't drawn; the marker list
// names every cast the chart doesn't draw.
//
// Selecting a window, a death or a cast dims every marker it doesn't link to (`linkedIds` in markers.ts). The dim is
// one CSS rule on the group (`data-linking`) over the markers not flagged `data-linked`, so a selection re-renders
// only the linked markers, not the thousand others.
//
// Mechanics carry KhadBot's tooltip, never Wowhead's: a lane label's name opens the compact one (hover and focus),
// and a mechanic marker's tooltip is the mechanic's card (the cooldown card's look) when the encounter file
// describes it. `mechanics` gives the facts; without it the labels and markers show names only.
//
// A cast marker draws its spell's icon from `GET /v1/art/spells` (served by the KhadBot API), read once here and
// passed down; without one, or when the image fails to load, it shows the spell's initials.
//
// Deaths closer together than a marker's width stack into rows of the death lane (markers.ts), which grows to fit
// them, so each death has its own target for the pointer; the arrow keys and the list follow time order as before.
//
// Axis zoom: the mouse wheel, or a trackpad's two-finger scroll or pinch, over the track zooms the time axis around the
// pointer, from the whole pull out to 10 s across the track in (scale.ts); + and - (keys and buttons) zoom around the
// middle, 0 shows the whole pull. A pinch arrives as a wheel event with Ctrl held (Chrome, Edge, Firefox) or as
// Safari's gesture events, and over the track it always zooms the chart, never the page. The track grows to that many
// times its box and scrolls sideways (shift + wheel, a trackpad's sideways swipe, the scrollbar); the lane labels stay
// put. Markers are placed by percentage, so they follow at once; what depends on how much time a pixel is (cast rows
// and labels, stacked deaths, the strip's slices, the ticks) is laid out again for the new zoom (`zoomModel` in
// markers.ts) a moment later, off the wheel's path. Wheeling down at the whole pull scrolls the page. The zoom is
// component state, like the view toggles: a shared link doesn't carry it.
//
// Focus (the 2 px info ring) and selection (the accent ring with its halo) are separate and may sit on different
// markers. The component takes its state and callbacks as props; the URL lives in pull-timeline.tsx.
//
// A long pull has about a thousand markers, so the marker layer renders once per model and view (the offensive
// toggle): each marker reads whether it is selected, linked and the tab stop from a small store (`MarkerUiStore`),
// and a selection or a keyboard step re-renders only the markers whose answer changed. The personal rows, which
// follow the selected death, are a layer of their own below the others, so showing them moves nothing above. The
// markers share one tooltip instead of one each.

"use client";

import { Brush } from "@visx/brush";
import { Group } from "@visx/group";
import { scaleLinear } from "@visx/scale";
import {
  memo,
  useCallback,
  useDeferredValue,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";

import { IconFallback } from "@/components/shared/ability-name";
import { heldIsFinding, heldText } from "@/components/shared/availability";
import { useImageFailed, useSpellIconUrls } from "@/components/shared/boss-art";
import { MechanicIcon, MechanicTooltip, hasMechanicTip, type MechanicFacts } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { Button } from "@/components/ui/button";
import type { TimeWindow } from "@/lib/focus";
import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";

import { MarkerTip, tipIsCard } from "./marker-tip";
import {
  castText,
  hiddenMarkers,
  indexOfRef,
  isStepKey,
  linkedIds,
  personalPlayersFor,
  stepIndex,
  visibleMarkers,
  type CastGroup,
  type CooldownMark,
  type DeathMark,
  type MechanicMark,
  type Marker,
  type OffensiveDensity,
  type TimelineModel,
  type BurnMark,
  type WindowMark,
  zoomModel,
} from "./markers";
import {
  anchoredScroll,
  clampWindow,
  formatTick,
  makeTimeScale,
  maxZoom,
  stepZoom,
  tickStepMs,
  PINCH_STEP_PX,
  tickTimes,
  WHEEL_STEP_PX,
  type TimeScale,
} from "./scale";

// ---------------------------------------------------------------------------
// Layout (lane heights, px)
// ---------------------------------------------------------------------------

const H_PHASE = 30;
/** The raid buffs row under the phases, when the pull has a raid buff. */
const H_BAND = 20;
const H_MECH = 24;
const H_DEATH = 40;
/** A stacked death lane's row, and the padding above and below its rows. */
const H_DEATH_ROW = 14;
const DEATH_PAD = 4;
const H_WINDOW = 30;
/** The burn windows row, when the pull has a burn window. */
const H_BURN = 22;
/** A packed cast lane's row (raid defensives, externals, battle rez), and the padding above and below its rows. */
const H_CAST_ROW = 22;
const CAST_PAD = 3;
/** The offensive density strip, and its bars' tallest height. */
const H_STRIP = 40;
const STRIP_BAR = 32;
/** A per-caster offensive row and a player's personal row. */
const H_PLAYER_ROW = 24;
const H_TICKS = 18;

/** How many rows each lane needs; a lane left out takes its default. */
export interface LaneCounts {
  mechanicRows: number;
  deathRows?: number;
  /** Whether the pull has a raid buff (the band row shows only then). */
  bands?: boolean;
  raidRows?: number;
  externalRows?: number;
  /** 0 hides the battle rez lane. */
  rezRows?: number;
  /** 0 draws the density strip; otherwise one row per caster. */
  offensiveRows?: number;
  /** Whether the pull has a burn window (the burn windows row shows only then). */
  burns?: boolean;
}

export interface TimelineLayout {
  phase: number;
  /** The raid buffs row's top, or null without one. */
  band: number | null;
  mech: number[];
  death: number;
  /** The death lane's height: one 40 px row, or a 14 px row per stacked row. */
  deathHeight: number;
  /** The death lane's rows (1 when no deaths crowd). */
  deathRows: number;
  window: number;
  raid: number;
  raidHeight: number;
  external: number;
  externalHeight: number;
  /** The battle rez lane's top, or null when the pull has none. */
  rez: number | null;
  rezHeight: number;
  /** The burn windows row's top, or null when the pull has none. */
  burn: number | null;
  offensive: number;
  offensiveHeight: number;
  /** 0 for the strip. */
  offensiveRows: number;
  personal: number;
  personalRows: number;
  ticks: number;
  total: number;
}

const packedHeight = (rows: number) => Math.max(1, rows) * H_CAST_ROW + 2 * CAST_PAD;

export function layoutLanes(counts: LaneCounts, personalRows = 0): TimelineLayout {
  const { mechanicRows, deathRows = 1, bands = false, raidRows = 1, externalRows = 1, rezRows = 0, burns = false } = counts;
  const offensiveRows = counts.offensiveRows ?? 0;
  const band = bands ? H_PHASE : null;
  const top = H_PHASE + (bands ? H_BAND : 0);
  const mech = Array.from({ length: mechanicRows }, (_, i) => top + i * H_MECH);
  const death = top + mechanicRows * H_MECH;
  const deathHeight = deathRows > 1 ? Math.max(H_DEATH, deathRows * H_DEATH_ROW + 2 * DEATH_PAD) : H_DEATH;
  const window = death + deathHeight;
  const raid = window + H_WINDOW;
  const raidHeight = packedHeight(raidRows);
  const external = raid + raidHeight;
  const externalHeight = packedHeight(externalRows);
  const rez = rezRows > 0 ? external + externalHeight : null;
  const rezHeight = rezRows > 0 ? packedHeight(rezRows) : 0;
  const burn = burns ? external + externalHeight + rezHeight : null;
  const offensive = external + externalHeight + rezHeight + (burns ? H_BURN : 0);
  const offensiveHeight = offensiveRows > 0 ? offensiveRows * H_PLAYER_ROW : H_STRIP;
  const personal = offensive + offensiveHeight;
  const ticks = personal + personalRows * H_PLAYER_ROW;
  return {
    phase: 0,
    band,
    mech,
    death,
    deathHeight,
    deathRows,
    window,
    raid,
    raidHeight,
    external,
    externalHeight,
    rez,
    rezHeight,
    burn,
    offensive,
    offensiveHeight,
    offensiveRows,
    personal,
    personalRows,
    ticks,
    total: ticks + H_TICKS,
  };
}

/** The chart's height before it has data, so the placeholder and the chart are the same size. */
export const PLACEHOLDER_HEIGHT = layoutLanes({ mechanicRows: 8 }).total;

function useElementWidth(ref: React.RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(Math.round(el.getBoundingClientRect().width));
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const w = Math.round(entries[0]?.contentRect.width ?? 0);
      setWidth((prev) => (prev === w ? prev : w));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

// ---------------------------------------------------------------------------
// Marker state: which marker is selected, focused and the tab stop
// ---------------------------------------------------------------------------

interface MarkerUi {
  /** The selected evidence ref (a mechanic's clusters share theirs). */
  selectedRef: string | null;
  /** The marker with keyboard focus (or last focused), the tab stop when set. */
  activeId: string | null;
  /** The tab stop while nothing has been focused: the selected marker, else the first. */
  defaultTabId: string | null;
  /** The marker the tooltip is for, and the element it is anchored to. */
  tip: { id: string; anchor: HTMLElement } | null;
  /** The ids the selection links to, or null when nothing dims. */
  linked: Set<string> | null;
}

class MarkerUiStore {
  private state: MarkerUi = { selectedRef: null, activeId: null, defaultTabId: null, tip: null, linked: null };
  private listeners = new Set<() => void>();

  get = (): MarkerUi => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  set(patch: Partial<MarkerUi>) {
    const next = { ...this.state, ...patch };
    const s = this.state;
    if (
      next.selectedRef === s.selectedRef &&
      next.activeId === s.activeId &&
      next.defaultTabId === s.defaultTabId &&
      next.tip === s.tip &&
      next.linked === s.linked
    )
      return;
    this.state = next;
    this.listeners.forEach((listener) => listener());
  }
}

/** Safari's GestureEvent, which the DOM types don't include: the pinch's factor since it began, and where it is. */
interface GestureLike extends Event {
  scale: number;
  clientX: number;
}

const SELECTED = 1;
const TABBABLE = 2;
const ACTIVE = 4;
const LINKED = 8;

/** A marker's flags (selected, tab stop, focused, linked) as one number, so it re-renders only when one changes. */
function useMarkerFlags(store: MarkerUiStore, m: Marker): number {
  return useSyncExternalStore(store.subscribe, () => flagsOf(store.get(), m), () => 0);
}

function flagsOf(ui: MarkerUi, m: Marker): number {
  return (
    (m.ref === ui.selectedRef ? SELECTED : 0) |
    ((ui.activeId ?? ui.defaultTabId) === m.id ? TABBABLE : 0) |
    (ui.activeId === m.id ? ACTIVE : 0) |
    (ui.linked?.has(m.id) ? LINKED : 0)
  );
}

/** Dims every `data-dim` element under a group with `data-linking` that isn't flagged `data-linked`. */
const DIM_UNLINKED = "[&[data-linking]_[data-dim]:not([data-linked])]:opacity-20";

/** What a marker does, shared by every marker and stable for the chart's life. */
interface MarkerActions {
  store: MarkerUiStore;
  select: (m: Marker) => void;
  focus: (m: Marker, el: HTMLElement) => void;
  blur: (m: Marker) => void;
  hover: (m: Marker, el: HTMLElement) => void;
  leave: (m: Marker) => void;
}

// ---------------------------------------------------------------------------
// The chart
// ---------------------------------------------------------------------------

export interface TimelineChartProps {
  code: string;
  model: TimelineModel;
  durationMs: number;
  cutoffMs: number | null;
  phases: Array<{ id: string; name: string | null; start_ms: number; end_ms: number }>;
  /** The selected evidence ref (`?ref=`). */
  selectedRef: string | null;
  /** The zoomed window (`?t=`), already fitted to the fight. */
  zoom: TimeWindow | null;
  /** A marker's ref, and for a mechanic marker its cluster's place among the mechanic's (1-based); null clears. */
  onSelect: (ref: string | null, cluster?: number) => void;
  onZoom: (window: TimeWindow | null) => void;
  /** Z: zoom to 10 s around a marker's time. */
  onZoomAround: (atMs: number) => void;
  /** A mechanic's facts from the encounter's names lookup (description, rule, icon); names only without it. */
  mechanics?: (id: string) => MechanicFacts;
}

export default function TimelineChart(props: TimelineChartProps) {
  const icons = useSpellIconUrls();
  const { code, model: baseModel, durationMs, cutoffMs, phases, selectedRef: urlRef, zoom, onZoom, mechanics } = props;
  // The axis zoom: the track is `axisZoom` times its box. The markers' layout follows a moment later (`layoutZoom`).
  const [axisZoom, setAxisZoom] = useState(1);
  const layoutZoom = useDeferredValue(axisZoom);
  const model = useMemo(() => zoomModel(baseModel, durationMs, layoutZoom), [baseModel, durationMs, layoutZoom]);
  // A click or Escape shows at once; the URL catches up and then wins.
  const [local, setLocal] = useState<{ from: string | null; value: string | null } | null>(null);
  // Once the URL moves off the value it had at the click (caught up, or changed elsewhere, as closing the detail
  // window does), the URL wins for good: kept, the click would come back when the URL returned to that value.
  if (local && local.from !== urlRef) setLocal(null);
  const selectedRef = local && local.from === urlRef ? local.value : urlRef;
  const [offensiveByCaster, setOffensiveByCaster] = useState(false);
  const [allPersonals, setAllPersonals] = useState(false);
  const personalKey = personalPlayersFor(model, selectedRef, allPersonals).join("\n");
  const personalPlayers = useMemo(() => (personalKey ? personalKey.split("\n") : []), [personalKey]);
  const ordered = useMemo(
    () => visibleMarkers(model, { offensiveByCaster, personalPlayers }),
    [model, offensiveByCaster, personalPlayers],
  );
  const linked = useMemo(() => linkedIds(model, selectedRef), [model, selectedRef]);
  const counts = useMemo<LaneCounts>(
    () => ({
      mechanicRows: model.rows.length,
      deathRows: model.deathRows,
      bands: model.bands.length > 0,
      raidRows: model.raidRows,
      externalRows: model.externalRows,
      rezRows: model.rez.length ? model.rezRows : 0,
      offensiveRows: offensiveByCaster ? model.offensiveCasters.length : 0,
      burns: model.burns.length > 0,
    }),
    [model, offensiveByCaster],
  );
  // The lanes above the personal rows don't move when those rows change, so the main marker layer keeps its layout.
  const baseLayout = useMemo(() => layoutLanes(counts), [counts]);
  const layout = useMemo(() => layoutLanes(counts, personalPlayers.length), [counts, personalPlayers.length]);
  const viewportRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const groupRef = useRef<HTMLDivElement>(null);
  const width = useElementWidth(trackRef);
  const scale = useMemo(() => makeTimeScale(durationMs, width), [durationMs, width]);
  // Markers are placed by percentage, which doesn't depend on the measured width, so they don't re-render for it.
  const pctScale = useMemo(() => makeTimeScale(durationMs, 100), [durationMs]);

  const [store] = useState(() => new MarkerUiStore());
  const selectedIndex = indexOfRef(ordered, selectedRef);
  const defaultTabId = ordered[Math.max(0, selectedIndex)]?.id ?? null;

  // The latest props and selection, for the stable marker actions below.
  const latest = useRef({ props });
  useLayoutEffect(() => {
    latest.current = { props };
  });

  useLayoutEffect(() => {
    store.set({ selectedRef, defaultTabId, linked });
  }, [store, selectedRef, defaultTabId, linked]);

  // A toggle or a selection can hide the marker that was the tab stop: fall back to the default one.
  useLayoutEffect(() => {
    const { activeId } = store.get();
    if (activeId && !ordered.some((m) => m.id === activeId)) store.set({ activeId: null });
  }, [store, ordered]);

  // The zoom as of the last change (state lags a render behind), and the scroll a change must keep anchored: the
  // zoom and scroll before the first change not yet drawn, and the point under the pointer.
  const zoomNow = useRef(1);
  const anchor = useRef<{ from: number; scrollLeft: number; atPx: number } | null>(null);
  const zoomTo = useCallback((next: number, atPx?: number) => {
    if (next === zoomNow.current) return;
    const vp = viewportRef.current;
    const at = atPx ?? (vp ? vp.clientWidth / 2 : 0);
    anchor.current = anchor.current
      ? { ...anchor.current, atPx: at }
      : { from: zoomNow.current, scrollLeft: vp?.scrollLeft ?? 0, atPx: at };
    zoomNow.current = next;
    setAxisZoom(next);
  }, []);
  useLayoutEffect(() => {
    const a = anchor.current;
    const vp = viewportRef.current;
    anchor.current = null;
    if (a && vp) vp.scrollLeft = anchoredScroll(a.scrollLeft, a.atPx, vp.clientWidth, a.from, axisZoom);
  }, [axisZoom]);
  const zoomBy = useCallback(
    (steps: number) => zoomTo(stepZoom(zoomNow.current, steps, durationMs)),
    [zoomTo, durationMs],
  );

  // The wheel zooms around the pointer. It needs a listener that isn't passive (React's wheel handler is), so it can
  // keep the page from scrolling; sideways and shift + wheel are left to scroll the track. A trackpad pinch arrives as
  // a wheel event with Ctrl held (Chrome, Edge, Firefox) or as Safari's gesture events; over the track both always
  // zoom the chart, never the page.
  useEffect(() => {
    const vp = viewportRef.current;
    if (!vp) return;
    const offset = (clientX: number) => clientX - vp.getBoundingClientRect().left;
    let pending = 0;
    const onWheel = (event: WheelEvent) => {
      const pinch = event.ctrlKey;
      if (!pinch && (event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY))) return;
      const dy = event.deltaMode === 1 ? event.deltaY * 40 : event.deltaMode === 2 ? event.deltaY * 800 : event.deltaY;
      if (!pinch && dy > 0 && zoomNow.current <= 1) return; // the whole pull already: the page scrolls
      event.preventDefault();
      const stepPx = pinch ? PINCH_STEP_PX : WHEEL_STEP_PX;
      pending += pinch ? Math.min(stepPx, Math.max(-stepPx, dy)) : dy;
      const steps = Math.trunc(pending / stepPx);
      if (!steps) return;
      pending -= steps * stepPx;
      zoomTo(stepZoom(zoomNow.current, -steps, durationMs), offset(event.clientX));
    };
    // Safari: `scale` is the pinch's factor since it began, so the zoom follows it from the zoom at the start.
    let startZoom = 1;
    const onGestureStart = (event: Event) => {
      event.preventDefault();
      startZoom = zoomNow.current;
    };
    const onGestureChange = (event: Event) => {
      event.preventDefault();
      const { scale, clientX } = event as GestureLike;
      if (!Number.isFinite(scale) || scale <= 0) return;
      zoomTo(stepZoom(startZoom * scale, 0, durationMs), offset(clientX));
    };
    vp.addEventListener("wheel", onWheel, { passive: false });
    vp.addEventListener("gesturestart", onGestureStart);
    vp.addEventListener("gesturechange", onGestureChange);
    return () => {
      vp.removeEventListener("wheel", onWheel);
      vp.removeEventListener("gesturestart", onGestureStart);
      vp.removeEventListener("gesturechange", onGestureChange);
    };
  }, [zoomTo, durationMs]);

  // Scrolling the track moves the markers out from under their tooltip.
  const onScroll = useCallback(() => {
    if (store.get().tip) store.set({ tip: null });
  }, [store]);

  // A selection made elsewhere (a chip, the panel, Back) moves the tab stop to it, unless focus is in the timeline,
  // and scrolls a zoomed track to show it.
  useEffect(() => {
    if (!selectedRef || selectedIndex < 0) return;
    const vp = viewportRef.current;
    if (vp && zoomNow.current > 1 && durationMs > 0) {
      const x = (ordered[selectedIndex]!.tMs / durationMs) * vp.scrollWidth;
      if (x < vp.scrollLeft || x > vp.scrollLeft + vp.clientWidth) vp.scrollLeft = x - vp.clientWidth / 2;
    }
    if (groupRef.current?.contains(document.activeElement)) return;
    store.set({ activeId: ordered[selectedIndex]!.id });
  }, [store, selectedRef, selectedIndex, ordered, durationMs]);

  const chooseRef = useCallback(
    (value: string | null, cluster?: number) => {
      const { props: p } = latest.current;
      setLocal({ from: p.selectedRef, value });
      store.set({ selectedRef: value });
      if (cluster === undefined) p.onSelect(value);
      else p.onSelect(value, cluster);
    },
    [store],
  );

  const actions = useMemo<MarkerActions>(
    () => ({
      store,
      select: (m) => {
        store.set({ activeId: m.id });
        chooseRef(m.ref, m.lane === "mechanic" ? m.clusterN : undefined);
      },
      focus: (m, el) => store.set({ activeId: m.id, tip: { id: m.id, anchor: el } }),
      blur: (m) => {
        if (store.get().tip?.id === m.id) store.set({ tip: null });
      },
      hover: (m, el) => store.set({ tip: { id: m.id, anchor: el } }),
      leave: (m) => {
        const tip = store.get().tip;
        // Keyboard focus keeps its tooltip when the pointer moves off another marker.
        if (tip?.id === m.id && document.activeElement !== tip.anchor) store.set({ tip: null });
      },
    }),
    [store, chooseRef],
  );

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const { activeId } = store.get();
    const activeIndex = activeId ? ordered.findIndex((m) => m.id === activeId) : -1;
    if (isStepKey(event.key)) {
      event.preventDefault();
      const next = ordered[stepIndex(ordered.length, activeIndex, event.key)];
      if (next) focusMarker(groupRef.current, next.id);
    } else if (event.key === "Escape") {
      store.set({ tip: null });
      chooseRef(null);
    } else if (event.key === "z" || event.key === "Z") {
      const at = ordered[activeIndex];
      if (at) {
        event.preventDefault();
        latest.current.props.onZoomAround(at.tMs);
      }
    } else if (event.key === "+" || event.key === "=") {
      event.preventDefault();
      zoomBy(1);
    } else if (event.key === "-") {
      event.preventDefault();
      zoomBy(-1);
    } else if (event.key === "0") {
      event.preventDefault();
      zoomTo(1);
    }
  };
  const top = maxZoom(durationMs);

  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto">
        <div className="grid min-w-[760px] grid-cols-[150px_minmax(0,1fr)] gap-x-2.5">
          <LaneLabels
            model={model}
            layout={layout}
            code={code}
            offensiveByCaster={offensiveByCaster}
            personalPlayers={personalPlayers}
            mechanics={mechanics}
          />
          <div
            ref={viewportRef}
            data-testid="timeline-viewport"
            data-zoom={axisZoom}
            onScroll={onScroll}
            className="relative min-w-0 overflow-x-auto overflow-y-hidden"
          >
            <div ref={trackRef} className="relative" style={{ height: layout.total, width: `${axisZoom * 100}%` }}>
              {width > 0 && (
                <ChartSvg
                  width={width}
                  layout={layout}
                  scale={scale}
                  tickStep={tickStepMs(durationMs / layoutZoom)}
                  durationMs={durationMs}
                  cutoffMs={cutoffMs}
                  phases={phases}
                  bands={model.bands}
                  burns={model.burns}
                  zoom={zoom}
                  onZoom={onZoom}
                />
              )}
              <div
                ref={groupRef}
                role="group"
                aria-label="Timeline markers"
                aria-describedby="timeline-keys"
                onKeyDown={onKeyDown}
                data-linking={linked ? "" : undefined}
                // Clipped sideways: a marker or label at the pull's end would otherwise widen the scroll box.
                className={cn("pointer-events-none absolute inset-0 overflow-x-clip", DIM_UNLINKED)}
              >
                <MarkerLayer
                  model={model}
                  layout={baseLayout}
                  scale={pctScale}
                  actions={actions}
                  icons={icons}
                  offensiveByCaster={offensiveByCaster}
                />
                <PersonalLayer
                  model={model}
                  players={personalPlayers}
                  top={layout.personal}
                  scale={pctScale}
                  actions={actions}
                  icons={icons}
                />
              </div>
            </div>
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Time axis zoom" className="flex items-center gap-1">
          <Button type="button" variant="secondary" size="sm" onClick={() => zoomBy(-1)} disabled={axisZoom <= 1}>
            Zoom out
          </Button>
          <Button type="button" variant="secondary" size="sm" onClick={() => zoomBy(1)} disabled={axisZoom >= top}>
            Zoom in
          </Button>
          <Button type="button" variant="secondary" size="sm" onClick={() => zoomTo(1)} disabled={axisZoom <= 1}>
            Whole pull
          </Button>
        </div>
        <ViewToggle pressed={offensiveByCaster} onChange={setOffensiveByCaster}>
          Offensive per player
        </ViewToggle>
        <ViewToggle pressed={allPersonals} onChange={setAllPersonals}>
          Every player&apos;s personals
        </ViewToggle>
        <span className="text-xs text-mut">Select a death to show that player&apos;s personals.</span>
      </div>
      <Legend burns={model.burns.length > 0} />
      <MarkerList ordered={ordered} model={model} store={store} />
      <MarkerTooltip store={store} model={model} code={code} phases={phases} mechanics={mechanics} />
    </div>
  );
}

/** Focus a marker by id (the buttons carry it as data-marker). */
function focusMarker(group: HTMLElement | null, id: string) {
  group?.querySelectorAll<HTMLElement>("[data-marker]").forEach((el) => {
    if (el.dataset.marker === id) el.focus();
  });
}

/** Every marker above the personal rows, rendered once per model and view; each re-renders itself when its state changes. */
const MarkerLayer = memo(function MarkerLayer({
  model,
  layout,
  scale,
  actions,
  icons,
  offensiveByCaster,
}: {
  model: TimelineModel;
  layout: TimelineLayout;
  scale: TimeScale;
  actions: MarkerActions;
  /** Cooldown spell icon URLs by spell ID (`GET /v1/art/spells`); undefined until read. */
  icons: Record<string, string> | undefined;
  offensiveByCaster: boolean;
}) {
  const packed = (marks: CooldownMark[], top: number) =>
    marks.map((m) => (
      <CastButton
        key={m.id}
        m={m}
        top={top + CAST_PAD + m.row * H_CAST_ROW + 1}
        scale={scale}
        actions={actions}
        icon={icons?.[String(m.spellId)]}
        text={m.showText ? castText(m) : undefined}
      />
    ));
  return (
    <>
      {layout.band !== null &&
        model.bands.map((m) => <BandButton key={m.id} m={m} top={layout.band!} scale={scale} actions={actions} />)}
      {model.rows.flatMap((row, i) =>
        row.marks.map((m) => <MechanicButton key={m.id} m={m} top={layout.mech[i]!} scale={scale} actions={actions} />),
      )}
      {model.deaths.map((m) => (
        <DeathButton key={m.id} m={m} top={layout.death} stacked={layout.deathRows > 1} scale={scale} actions={actions} />
      ))}
      {model.windows.map((m) => (
        <WindowButton key={m.id} m={m} top={layout.window} scale={scale} actions={actions} />
      ))}
      {packed(model.raid, layout.raid)}
      {packed(model.externals, layout.external)}
      {layout.rez !== null && packed(model.rez, layout.rez)}
      {layout.burn !== null &&
        model.burns.map((m) => <BurnButton key={m.id} m={m} top={layout.burn!} scale={scale} actions={actions} />)}
      {offensiveByCaster ? (
        model.offensive.map((m) => (
          <CastButton
            key={m.id}
            m={m}
            top={layout.offensive + m.row * H_PLAYER_ROW + 2}
            scale={scale}
            actions={actions}
            icon={icons?.[String(m.spellId)]}
          />
        ))
      ) : (
        <OffensiveStrip density={model.density} top={layout.offensive} scale={scale} />
      )}
    </>
  );
});

/** The personal rows shown (the selected death's player, or everyone's), one row per player below the others. */
const PersonalLayer = memo(function PersonalLayer({
  model,
  players,
  top,
  scale,
  actions,
  icons,
}: {
  model: TimelineModel;
  players: readonly string[];
  top: number;
  scale: TimeScale;
  actions: MarkerActions;
  icons: Record<string, string> | undefined;
}) {
  return (
    <>
      {players.map((player, i) => {
        const marks = model.personals.get(player) ?? [];
        const rowTop = top + i * H_PLAYER_ROW;
        if (!marks.length)
          return (
            <span
              key={player}
              data-personal-row={player}
              className="absolute left-1 text-[11px] text-mut"
              style={{ top: rowTop + 5 }}
            >
              No personal cooldowns used
            </span>
          );
        return marks.map((m) => (
          <CastButton
            key={m.id}
            m={m}
            top={rowTop + 2}
            scale={scale}
            actions={actions}
            icon={icons?.[String(m.spellId)]}
            text={m.showText ? castText(m) : undefined}
          />
        ));
      })}
    </>
  );
});

/** How many offensive cooldowns are active in each slice of the pull: one bar per slice, scaled to the peak. */
const OffensiveStrip = memo(function OffensiveStrip({
  density,
  top,
  scale,
}: {
  density: OffensiveDensity;
  top: number;
  scale: TimeScale;
}) {
  const { binMs, counts, peak, peakMs } = density;
  const label = peak
    ? `Offensive cooldowns active at once: at most ${peak}, first at ${formatClockTenths(peakMs)}`
    : "No offensive cooldowns";
  return (
    <div
      role="img"
      aria-label={label}
      data-testid="offensive-strip"
      data-dim=""
      className="absolute inset-x-0"
      style={{ top, height: H_STRIP }}
    >
      {counts.map((n, i) => {
        if (!n) return null;
        const h = Math.max(2, Math.round((n / peak) * STRIP_BAR));
        return (
          <span
            key={i}
            data-count={n}
            className="absolute rounded-t-[1px] bg-acc opacity-70"
            style={{
              left: pct(scale, i * binMs),
              width: `calc(${scale.toPct(binMs)}% - 1px)`,
              top: 4 + STRIP_BAR - h,
              height: h,
            }}
          />
        );
      })}
    </div>
  );
});

// ---------------------------------------------------------------------------
// The SVG layer
// ---------------------------------------------------------------------------

const ChartSvg = memo(function ChartSvg({
  width,
  layout,
  scale,
  tickStep,
  durationMs,
  cutoffMs,
  phases,
  bands,
  burns,
  zoom,
  onZoom,
}: {
  width: number;
  layout: TimelineLayout;
  scale: TimeScale;
  /** Time between ticks, ms: a round step for the time the track's box shows. */
  tickStep: number;
  durationMs: number;
  cutoffMs: number | null;
  phases: TimelineChartProps["phases"];
  /** Raid buffs (Bloodlust and its kin), shaded across every lane under the phases. */
  bands: readonly CooldownMark[];
  /** Burn windows, shaded over their row and the offensive lane. */
  burns: readonly BurnMark[];
  zoom: TimeWindow | null;
  onZoom: (window: TimeWindow | null) => void;
}) {
  const xScale = useMemo(() => scaleLinear<number>({ domain: [0, durationMs], range: [0, width] }), [durationMs, width]);
  const yScale = useMemo(() => scaleLinear<number>({ domain: [0, layout.ticks], range: [0, layout.ticks] }), [layout.ticks]);
  const ticks = useMemo(() => tickTimes(durationMs, tickStep), [durationMs, tickStep]);
  const laneRects: Array<{ y: number; h: number; fill: string }> = [
    ...(layout.band !== null ? [{ y: layout.band, h: H_BAND, fill: "fill-s2" }] : []),
    ...layout.mech.map((y) => ({ y, h: H_MECH, fill: "fill-s1" })),
    { y: layout.death, h: layout.deathHeight, fill: "fill-s2" },
    { y: layout.window, h: H_WINDOW, fill: "fill-s1" },
    { y: layout.raid, h: layout.raidHeight, fill: "fill-s2" },
    { y: layout.external, h: layout.externalHeight, fill: "fill-s1" },
    ...(layout.rez !== null ? [{ y: layout.rez, h: layout.rezHeight, fill: "fill-s2" }] : []),
    ...(layout.burn !== null ? [{ y: layout.burn, h: H_BURN, fill: layout.rez !== null ? "fill-s1" : "fill-s2" }] : []),
    {
      y: layout.offensive,
      h: layout.offensiveHeight,
      fill: (layout.rez !== null) !== (layout.burn !== null) ? "fill-s1" : "fill-s2",
    },
    ...Array.from({ length: layout.personalRows }, (_, i) => ({
      y: layout.personal + i * H_PLAYER_ROW,
      h: H_PLAYER_ROW,
      fill: "fill-warnt",
    })),
  ];
  const bandTop = layout.band ?? H_PHASE;
  const cutoffLabel = cutoffMs === null ? "" : `Cutoff ${formatClockTenths(cutoffMs)}`;
  const cutoffX = cutoffMs === null ? 0 : scale.toX(cutoffMs);
  const labelW = cutoffLabel.length * 6.6 + 12;
  const labelX = cutoffX - labelW - 3 >= 0 ? cutoffX - labelW - 3 : cutoffX + 3;

  return (
    <svg width={width} height={layout.total} className="absolute inset-0 block" aria-hidden="true" focusable="false">
      <Group>
        <rect x={0} y={0} width={width} height={H_PHASE} className="fill-s2 stroke-line" />
        {laneRects.map((r) => (
          <rect key={r.y} x={0} y={r.y} width={width} height={r.h} className={cn(r.fill, "stroke-line")} />
        ))}
        {phases.map((p, i) => {
          const x = scale.toX(p.start_ms);
          const w = Math.max(0, scale.toX(p.end_ms) - x);
          return (
            <g key={`${p.id}-${i}`}>
              <rect x={x} y={0} width={w} height={H_PHASE} className={cn(i % 2 ? "fill-s3" : "fill-s2", "stroke-line")} />
              <svg x={x} y={0} width={w} height={H_PHASE}>
                <text x={8} y={19} className="fill-ink" style={{ fontSize: 12, fontWeight: 500 }}>
                  {p.name ?? p.id}
                </text>
              </svg>
            </g>
          );
        })}
        {bands.map((b) => {
          const x = scale.toX(b.tMs);
          const w = Math.max(2, scale.toX(b.endMs) - x);
          return (
            <g key={b.id} data-band={b.spellId}>
              <rect x={x} y={bandTop} width={w} height={layout.ticks - bandTop} className="fill-acc" fillOpacity={0.08} />
              {[x, x + w].map((lx) => (
                <line
                  key={lx}
                  x1={lx}
                  x2={lx}
                  y1={bandTop}
                  y2={layout.ticks}
                  className="stroke-acc"
                  strokeOpacity={0.45}
                  strokeDasharray="3 3"
                />
              ))}
            </g>
          );
        })}
        {layout.burn !== null &&
          burns.map((b) => {
            const x = scale.toX(b.tMs);
            const w = Math.max(2, scale.toX(b.endMs) - x);
            const top = layout.burn!;
            const bottom = layout.offensive + layout.offensiveHeight;
            return (
              <g key={b.id} data-burn-band={b.id}>
                <rect x={x} y={top} width={w} height={bottom - top} className="fill-warn" fillOpacity={0.09} />
                {[x, x + w].map((lx) => (
                  <line key={lx} x1={lx} x2={lx} y1={top} y2={bottom} className="stroke-warn" strokeOpacity={0.5} />
                ))}
              </g>
            );
          })}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={scale.toX(t)} x2={scale.toX(t)} y1={H_PHASE} y2={layout.ticks} className="stroke-line" opacity={0.45} />
            <text
              x={scale.toX(t)}
              y={layout.ticks + 13}
              textAnchor={t === 0 ? "start" : "middle"}
              className="fill-mut"
              style={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
            >
              {formatTick(t)}
            </text>
          </g>
        ))}
        {zoom && (
          <rect
            data-testid="zoom-window"
            x={scale.toX(zoom.startMs)}
            y={H_PHASE}
            width={Math.max(2, scale.toX(zoom.endMs) - scale.toX(zoom.startMs))}
            height={layout.ticks - H_PHASE}
            className="fill-acct stroke-acc"
            fillOpacity={0.6}
          />
        )}
        {cutoffMs !== null && (
          <g>
            <line x1={cutoffX} x2={cutoffX} y1={0} y2={layout.ticks} className="stroke-acc" strokeWidth={2} strokeDasharray="5 3" />
            <rect x={labelX} y={34} width={labelW} height={17} rx={2} className="fill-acc" />
            <text x={labelX + 6} y={46} className="fill-s1" style={{ fontSize: 11, fontWeight: 600 }}>
              {cutoffLabel}
            </text>
          </g>
        )}
        <Brush
          xScale={xScale}
          yScale={yScale}
          width={width}
          height={layout.ticks}
          margin={{ top: 0, left: 0, right: 0, bottom: 0 }}
          handleSize={8}
          brushDirection="horizontal"
          resizeTriggerAreas={[]}
          disableDraggingSelection
          resetOnEnd
          selectedBoxStyle={{ fill: "var(--acct)", fillOpacity: 0.5, stroke: "var(--acc)", strokeWidth: 1 }}
          onBrushEnd={(bounds) => {
            if (!bounds) return;
            const next = clampWindow(bounds.x0, bounds.x1, durationMs);
            if (next) onZoom(next);
          }}
        />
      </Group>
    </svg>
  );
});

// ---------------------------------------------------------------------------
// Labels, legend, list, tooltip
// ---------------------------------------------------------------------------

const LaneLabels = memo(function LaneLabels({
  model,
  layout,
  code,
  offensiveByCaster,
  personalPlayers,
  mechanics,
}: {
  model: TimelineModel;
  layout: TimelineLayout;
  code: string;
  offensiveByCaster: boolean;
  personalPlayers: readonly string[];
  mechanics?: (id: string) => MechanicFacts;
}) {
  const plain = "flex shrink-0 items-center text-xs text-mut";
  const strong = "flex shrink-0 items-center text-xs font-medium text-ink";
  const player = "flex shrink-0 min-w-0 items-center gap-1 truncate text-xs";
  return (
    <div className="flex flex-col" style={{ height: layout.total }}>
      <span className={plain} style={{ height: H_PHASE }}>
        Phases
      </span>
      {layout.band !== null && (
        <span className={plain} style={{ height: H_BAND }}>
          Raid buffs
        </span>
      )}
      {model.rows.map((row) => (
        <LaneLabel key={row.mechanicId} row={row} facts={mechanics?.(row.mechanicId)} />
      ))}
      <span className={plain} style={{ height: layout.deathHeight }}>
        Deaths
      </span>
      <span className={strong} style={{ height: H_WINDOW }}>
        Damage windows
      </span>
      <span className={strong} style={{ height: layout.raidHeight }}>
        Raid defensives
      </span>
      <span className={plain} style={{ height: layout.externalHeight }}>
        Externals
      </span>
      {layout.rez !== null && (
        <span className={plain} style={{ height: layout.rezHeight }}>
          Battle rez
        </span>
      )}
      {layout.burn !== null && (
        <span className={strong} style={{ height: H_BURN }}>
          Burn windows
        </span>
      )}
      {offensiveByCaster ? (
        model.offensiveCasters.map((name) => (
          <span key={name} className={player} style={{ height: H_PLAYER_ROW }} data-offensive-row={name}>
            <PlayerName name={name} code={code} className="truncate" />
          </span>
        ))
      ) : (
        <span className={plain} style={{ height: H_STRIP }}>
          Offensive, active at once
        </span>
      )}
      {personalPlayers.map((name) => (
        <span key={name} className={player} style={{ height: H_PLAYER_ROW }} data-personal-label={name}>
          <PlayerName name={name} code={code} className="truncate" />
          <span className="shrink-0 text-mut">· personal</span>
        </span>
      ))}
    </div>
  );
});

/** A mechanic's lane label: its icon, its name (KhadBot's compact tooltip when there is more to say) and failures. */
function LaneLabel({ row, facts }: { row: TimelineModel["rows"][number]; facts: MechanicFacts | undefined }) {
  const tip = !!facts && hasMechanicTip(facts);
  const name = (
    <span
      tabIndex={tip ? 0 : undefined}
      className={cn(
        "min-w-0 flex-1 truncate",
        row.failures ? "font-medium" : "text-mut",
        tip && "cursor-help underline decoration-mut decoration-dotted underline-offset-2",
      )}
      title={tip ? undefined : row.name}
    >
      {row.name}
    </span>
  );
  return (
    <span className="flex min-w-0 items-center gap-1.5 text-xs" style={{ height: H_MECH }} data-lane-label={row.mechanicId}>
      {facts ? (
        <MechanicIcon facts={facts} className={row.failures ? "" : "opacity-60"} />
      ) : (
        <IconFallback size={16} className={row.failures ? "" : "opacity-60"} />
      )}
      {tip ? (
        <MechanicTooltip facts={{ ...facts, name: row.name }} side="right">
          {name}
        </MechanicTooltip>
      ) : (
        name
      )}
      {row.failures > 0 && (
        <span className="shrink-0 font-semibold text-bad">
          {row.failures}
          <span className="sr-only"> failures</span>
        </span>
      )}
    </span>
  );
}

const Legend = memo(function Legend({ burns }: { burns: boolean }) {
  const item = "inline-flex items-center gap-1.5";
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-mut">
      <span className={item}>
        <span className="inline-block h-3.5 w-2.5 rounded-sm bg-bad" />
        Cluster with failures
      </span>
      <span className={item}>
        <span className="inline-block h-3.5 w-2.5 rounded-sm bg-line" />
        Cluster, no failures
      </span>
      <span className={item}>
        <span className="inline-block h-3.5 w-[3px] bg-bad" />
        Death before cutoff
      </span>
      <span className={item}>
        <span className="inline-block h-3.5 w-[3px] bg-mut opacity-50" />
        Death after cutoff
      </span>
      <span className={item}>
        <span className="inline-flex flex-col items-center">
          <span className="mb-0.5 inline-block size-[7px] rounded-[1px] bg-warn" />
          <span className="inline-block h-2.5 w-[3px] bg-bad" />
        </span>
        Death with a personal defensive ready, not used
      </span>
      <span className={item}>
        <span className="rounded-sm bg-okt px-1.5 font-semibold text-ok">✓ Covered</span>
        <span className="rounded-sm bg-badt px-1.5 font-semibold text-bad">✗ Missed</span>
        Damage window; · n ready: raid and external defensives ready, not used
      </span>
      <span className={item}>
        <span className="relative inline-flex h-3.5 w-9 items-center">
          <span className="absolute inset-y-0.5 inset-x-0 rounded-sm bg-info/25" />
          <IconFallback size={16} className="relative" />
        </span>
        Cooldown: icon at the cast, tail for as long as it lasted
      </span>
      <span className={item}>
        <span className="inline-block h-3.5 w-5 border-x border-dashed border-acc bg-acc/10" />
        Raid buff (Bloodlust and its kin)
      </span>
      {burns ? (
        <span className={item}>
          <span className="rounded-sm bg-warnt px-1.5 font-semibold text-warn shadow-[inset_0_0_0_1px_var(--warn)]">n held</span>
          <span className="rounded-sm bg-s2 px-1.5 font-semibold text-mut">n to check</span>
          <span className="rounded-sm bg-okt px-1.5 font-semibold text-ok">none held</span>
          <span className="inline-block h-3.5 w-5 border-x border-warn bg-warn/10" />
          Burn window: offensives ready the whole window and not cast are held; through an optimal window, a question
        </span>
      ) : null}
      <span className={item}>
        <span className="inline-block h-2.5 w-3.5 rounded-sm border-2 border-acc" />
        Selected; markers it doesn&apos;t link to are dimmed
      </span>
    </div>
  );
});

/** A two-state button for what the chart draws (a pressed button shows a check as well as its colour). */
function ViewToggle({
  pressed,
  onChange,
  children,
}: {
  pressed: boolean;
  onChange: (next: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      type="button"
      variant="secondary"
      size="sm"
      aria-pressed={pressed}
      onClick={() => onChange(!pressed)}
      className={cn(pressed && "border-acc bg-acct")}
    >
      <span aria-hidden className="inline-block w-3 text-center">
        {pressed ? "✓" : ""}
      </span>
      {children}
    </Button>
  );
}

/**
 * The markers as a list, in the order the arrow keys follow, then every cast the chart doesn't draw (other utility
 * casts, and offensives and personals while their lanes are folded). Its rows are rendered only while it is open.
 */
function MarkerList({ ordered, model, store }: { ordered: Marker[]; model: TimelineModel; store: MarkerUiStore }) {
  const [open, setOpen] = useState(false);
  const hidden = useMemo(() => (open ? hiddenMarkers(model, ordered) : []), [open, model, ordered]);
  return (
    <details className="text-[13px]" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer font-medium text-info">Markers as a list (same order the arrow keys follow)</summary>
      {open && (
        <>
          <ol className="m-0 mt-2 grid list-none grid-cols-2 gap-x-6 gap-y-0.5 p-0">
            {ordered.map((m) => (
              <MarkerListItem key={m.id} m={m} store={store} />
            ))}
          </ol>
          {hidden.length > 0 && (
            <>
              <h3 className="mt-3 mb-1 text-[13px] font-medium">Casts not drawn on the chart</h3>
              <ol className="m-0 grid list-none grid-cols-2 gap-x-6 gap-y-0.5 p-0" data-testid="hidden-casts">
                {hidden.map((m) => (
                  <MarkerListItem key={m.id} m={m} store={store} />
                ))}
              </ol>
            </>
          )}
        </>
      )}
    </details>
  );
}

const MarkerListItem = memo(function MarkerListItem({ m, store }: { m: Marker; store: MarkerUiStore }) {
  const flags = useMarkerFlags(store, m);
  const selected = !!(flags & SELECTED);
  return (
    <li
      aria-current={selected ? "true" : undefined}
      className={cn(
        "grid grid-cols-[56px_minmax(0,1fr)] gap-2 rounded-sm px-1.5 py-0.5",
        selected && "bg-acct",
        flags & ACTIVE && "outline-2 -outline-offset-2 outline-info",
      )}
    >
      <span className="font-mono text-mut">{formatClockTenths(m.tMs)}</span>
      <span>
        {m.listText}
        {selected && <span className="text-mut"> (selected)</span>}
      </span>
    </li>
  );
});

/** "Stage One: Fury of the Serpent Mother" -> "Stage One", as the names route's short_name does. */
function shortPhase(name: string | null | undefined): string | null {
  if (!name) return null;
  const head = name.split(": ")[0];
  return head || name;
}

const TIP_ID = "timeline-marker-tip";
const TIP_GAP = 6;

/**
 * The one tooltip the markers share: the marker under the pointer or with keyboard focus, above it (below when
 * there is no room). It names itself on the marker with aria-describedby while it is open, as Radix's does.
 */
function MarkerTooltip({
  store,
  model,
  code,
  phases,
  mechanics,
}: {
  store: MarkerUiStore;
  model: TimelineModel;
  code: string;
  phases: TimelineChartProps["phases"];
  mechanics?: (id: string) => MechanicFacts;
}) {
  const tip = useSyncExternalStore(store.subscribe, () => store.get().tip, () => null);
  const byId = useMemo(() => new Map(model.ordered.map((m) => [m.id, m])), [model]);
  const marker = tip ? byId.get(tip.id) : undefined;
  const spellName = useMemo(() => {
    const byId = new Map(model.cooldowns.map((c) => [c.spellId, c.spell]));
    return (id: number) => byId.get(id) ?? `Spell ${id}`;
  }, [model]);
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!tip || !marker) return;
    const anchor = tip.anchor;
    anchor.setAttribute("aria-describedby", TIP_ID);
    const place = () => {
      const el = ref.current;
      if (!el) return;
      const a = anchor.getBoundingClientRect();
      const h = el.offsetHeight;
      const w = el.offsetWidth;
      const above = a.top - TIP_GAP - h >= 0;
      const left = Math.min(Math.max(4, a.left + a.width / 2 - w / 2), window.innerWidth - w - 4);
      el.style.left = `${left}px`;
      el.style.top = `${above ? a.top - TIP_GAP - h : a.bottom + TIP_GAP}px`;
      el.style.visibility = "visible";
    };
    place();
    // A scroll (the page, or the chart's own box) moves the marker: follow it.
    let frame = 0;
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(place);
    };
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    // A mechanic's tooltip grows when its evidence arrives: place it again.
    const resize = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    if (ref.current) resize?.observe(ref.current);
    return () => {
      resize?.disconnect();
      cancelAnimationFrame(frame);
      anchor.removeAttribute("aria-describedby");
      window.removeEventListener("scroll", onScroll, { capture: true });
    };
  }, [tip, marker, store]);

  if (!tip || !marker) return null;
  const mechanic = marker.lane === "mechanic" ? mechanics?.(marker.mechanicId) : undefined;
  const phase =
    marker.lane === "mechanic" || marker.lane === "window" || marker.lane === "burn"
      ? shortPhase(phases.find((p) => marker.tMs >= p.start_ms && marker.tMs < p.end_ms)?.name)
      : null;
  const wide = tipIsCard(marker, mechanic);
  return createPortal(
    <div
      ref={ref}
      id={TIP_ID}
      role="tooltip"
      data-slot="tooltip-content"
      style={{ position: "fixed", left: 0, top: 0, visibility: "hidden" }}
      className={cn(
        "pointer-events-none z-50 max-w-80 rounded-sm px-2.5 py-1.5 text-xs leading-snug",
        wide ? "w-72 max-w-72 border border-line bg-s1 p-3 text-ink shadow-lg" : "bg-ink text-bg",
      )}
    >
      <MarkerTip marker={marker} code={code} context={{ mechanic, phase, deaths: model.deaths, spellName }} />
    </div>,
    document.body,
  );
}

// ---------------------------------------------------------------------------
// Marker buttons
// ---------------------------------------------------------------------------

interface MarkerProps<M extends Marker> {
  m: M;
  top: number;
  scale: TimeScale;
  actions: MarkerActions;
}

const RING = "shadow-[0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]";
/** The selection ring on a marker that also draws an inset outline (a missed window, a burn window with holds). */
const RING_ON_BAD = "shadow-[inset_0_0_0_1px_var(--bad),0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]";
const RING_ON_WARN = "shadow-[inset_0_0_0_1px_var(--warn),0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]";
const FOCUS_RING = "focus-visible:outline-2 focus-visible:outline-offset-[3px] focus-visible:outline-info";

function pct(scale: TimeScale, ms: number): string {
  return `${scale.toPct(ms)}%`;
}

/** The props every marker button shares: its name, roving tabindex, selection and the shared handlers. */
function useMarkerButton(m: Marker, actions: MarkerActions, lane: Marker["lane"]) {
  const flags = useMarkerFlags(actions.store, m);
  const selected = !!(flags & SELECTED);
  return {
    selected,
    button: {
      type: "button" as const,
      tabIndex: flags & TABBABLE ? 0 : -1,
      "aria-label": m.label,
      "aria-pressed": selected,
      "data-marker": m.id,
      "data-lane": lane,
      "data-dim": "",
      "data-linked": flags & LINKED ? "" : undefined,
      onClick: () => actions.select(m),
      onFocus: (e: React.FocusEvent<HTMLButtonElement>) => actions.focus(m, e.currentTarget),
      onBlur: () => actions.blur(m),
      onPointerEnter: (e: React.PointerEvent<HTMLButtonElement>) => actions.hover(m, e.currentTarget),
      onPointerLeave: () => actions.leave(m),
    },
  };
}

const MechanicButton = memo(function MechanicButton({ m, top, scale, actions }: MarkerProps<MechanicMark>) {
  const { selected, button } = useMarkerButton(m, actions, "mechanic");
  const failed = m.failures > 0;
  return (
    <button
      {...button}
      className={cn(
        "pointer-events-auto absolute min-w-[8px] rounded-sm border-0 p-0",
        FOCUS_RING,
        failed ? "bg-bad opacity-90" : "bg-line",
        selected && RING,
      )}
      style={{
        top: top + (failed ? 3 : 8),
        height: failed ? 18 : 8,
        left: pct(scale, m.tMs),
        width: `max(8px, ${scale.toPct(Math.min(m.endMs, scale.durationMs)) - scale.toPct(m.tMs)}%)`,
      }}
    />
  );
});

/** A death: one tall bar in a lane of its own, or a short one in its row when crowded deaths stack. */
const DeathButton = memo(function DeathButton({
  m,
  top,
  stacked,
  scale,
  actions,
}: MarkerProps<DeathMark> & { stacked: boolean }) {
  const { selected, button } = useMarkerButton(m, actions, "death");
  const place = stacked
    ? { top: top + DEATH_PAD + m.row * H_DEATH_ROW, height: H_DEATH_ROW }
    : { top: top + 2, height: H_DEATH - 6 };
  return (
    <button
      {...button}
      data-row={m.row}
      data-personals-ready={m.personalsReady.length || undefined}
      className="group pointer-events-auto absolute flex w-2 -translate-x-1/2 flex-col items-center justify-end border-0 bg-transparent p-0 outline-none"
      style={{ ...place, left: pct(scale, m.tMs) }}
    >
      {m.personalsReady.length ? (
        <span aria-hidden data-cap="" className={cn("block shrink-0 rounded-[1px] bg-warn", stacked ? "mb-px size-[5px]" : "mb-0.5 size-[7px]")} />
      ) : null}
      <span
        className={cn(
          "block w-[3px] rounded-[1px]",
          m.afterCutoff ? "bg-mut opacity-50" : "bg-bad",
          stacked ? (m.afterCutoff ? "h-2" : "h-3") : m.afterCutoff ? "h-[22px]" : "h-8",
          "group-focus-visible:outline-2 group-focus-visible:outline-offset-[3px] group-focus-visible:outline-info",
          selected && RING,
        )}
      />
    </button>
  );
});

function initials(spell: string): string {
  const words = spell.split(/[\s'-]+/).filter(Boolean);
  return (words.length > 1 ? words[0]!.charAt(0) + words[1]!.charAt(0) : spell.slice(0, 2)).toUpperCase();
}

/** A cast icon's size, px. */
const CAST_ICON = 20;

/** Each cast lane's tone: the tail's fill and the icon's border. */
const CAST_TONE: Record<CastGroup, { tail: string; icon: string }> = {
  band: { tail: "bg-acc/15", icon: "border-acc" },
  raid: { tail: "bg-info/25", icon: "border-info" },
  external: { tail: "bg-q-epic/25", icon: "border-q-epic" },
  rez: { tail: "bg-ok/25", icon: "border-ok" },
  offensive: { tail: "bg-acc/25", icon: "border-acc" },
  personal: { tail: "bg-warn/30", icon: "border-warn" },
  utility: { tail: "bg-line", icon: "border-line" },
};

/**
 * A cast: its spell's icon at the cast time, a tail to the end of its effect (none when the end is unknown) and,
 * when given, a text after the tail (the caster, or the spell in a player's own row).
 */
const CastButton = memo(function CastButton({
  m,
  top,
  scale,
  actions,
  icon,
  text,
}: MarkerProps<CooldownMark> & { icon: string | undefined; text?: string }) {
  const { selected, button } = useMarkerButton(m, actions, "cooldown");
  const [failed, onError] = useImageFailed(icon);
  const drawn = !!icon && !failed;
  const tone = CAST_TONE[m.group];
  const tailPct = +(scale.toPct(Math.min(m.endMs, scale.durationMs)) - scale.toPct(m.tMs)).toFixed(3);
  return (
    <button
      {...button}
      data-group={m.group}
      data-initials={drawn ? undefined : initials(m.spell)}
      data-art={drawn ? "image" : "fallback"}
      className={cn("group pointer-events-auto absolute flex h-5 items-center border-0 bg-transparent p-0 outline-none")}
      style={{ top, left: pct(scale, m.tMs), width: m.hasEnd ? `max(${CAST_ICON}px, ${tailPct}%)` : CAST_ICON }}
    >
      {m.hasEnd && <span aria-hidden data-tail="" className={cn("absolute inset-x-0 inset-y-[3px] rounded-sm", tone.tail)} />}
      <span
        data-initials={drawn ? undefined : initials(m.spell)}
        className={cn(
          "relative flex size-5 shrink-0 items-center justify-center overflow-hidden rounded-sm border bg-s3",
          "font-mono text-[9px] font-semibold text-mut group-hover:border-ink",
          tone.icon,
          !drawn && "before:content-[attr(data-initials)]",
          "group-focus-visible:outline-2 group-focus-visible:outline-offset-[3px] group-focus-visible:outline-info",
          selected && RING,
        )}
      >
        {drawn ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={icon} alt="" width={18} height={18} onError={onError} className="block size-[18px]" />
        ) : null}
      </span>
      {text ? (
        <span
          aria-hidden
          data-text={text}
          className="absolute left-[calc(100%+4px)] whitespace-nowrap text-[11px] leading-5 text-ink after:content-[attr(data-text)]"
        />
      ) : null}
    </button>
  );
});

/** A raid buff's button in the raid buffs row: the spell's name over the band's span. */
const BandButton = memo(function BandButton({ m, top, scale, actions }: MarkerProps<CooldownMark>) {
  const { selected, button } = useMarkerButton(m, actions, "cooldown");
  const spanPct = +(scale.toPct(Math.min(m.endMs, scale.durationMs)) - scale.toPct(m.tMs)).toFixed(3);
  return (
    <button
      {...button}
      data-group="band"
      data-text={m.spell}
      className={cn(
        "pointer-events-auto absolute flex h-4 items-center overflow-visible whitespace-nowrap rounded-sm border-0 bg-acc/15 px-1.5 py-0",
        "text-[11px] font-semibold text-acc after:content-[attr(data-text)]",
        FOCUS_RING,
        selected && RING,
      )}
      style={{ top: top + 2, left: pct(scale, m.tMs), minWidth: `max(8px, ${spanPct}%)` }}
    />
  );
});

const WindowButton = memo(function WindowButton({ m, top, scale, actions }: MarkerProps<WindowMark>) {
  const { selected, button } = useMarkerButton(m, actions, "window");
  const ready = m.readyUnused.length;
  return (
    <button
      {...button}
      className={cn(
        "pointer-events-auto absolute inline-flex h-5 items-center gap-1 whitespace-nowrap rounded-sm border-0 py-0 pr-1.5 pl-[3px] text-[11px] font-semibold",
        m.covered ? "bg-okt text-ok" : "bg-badt text-bad",
        FOCUS_RING,
        selected ? (m.covered ? RING : RING_ON_BAD) : !m.covered && "shadow-[inset_0_0_0_1px_var(--bad)]",
      )}
      style={{ top: top + 4, left: pct(scale, m.tMs) }}
    >
      <IconFallback size={16} className="align-middle" />
      <span data-text={`${m.covered ? "✓" : "✗"} ${m.short} ${m.occurrence}`} className="after:content-[attr(data-text)]" />
      {ready ? (
        <span data-ready={ready} data-text={`· ${ready} ready`} className="font-medium text-mut after:content-[attr(data-text)]" />
      ) : null}
    </button>
  );
});

/**
 * A burn window's button in its row over the occurrence's span: "VH 2 · 2 held", warn-toned, when an offensive was held
 * through a critical window; "VH 2 · 2 to check", muted, through an optimal one, where a hold is a question.
 */
const BurnButton = memo(function BurnButton({ m, top, scale, actions }: MarkerProps<BurnMark>) {
  const { selected, button } = useMarkerButton(m, actions, "burn");
  const count = m.held.length;
  const held = heldIsFinding(m.stakes) ? count : 0;
  const spanPct = +(scale.toPct(Math.min(m.endMs, scale.durationMs)) - scale.toPct(m.tMs)).toFixed(3);
  return (
    <button
      {...button}
      data-held={held}
      data-stakes={m.stakes}
      data-text={`${m.short} ${m.occurrence} · ${heldText(m.stakes, count)}`}
      className={cn(
        "pointer-events-auto absolute flex h-4 items-center overflow-visible whitespace-nowrap rounded-sm border-0 px-1.5 py-0",
        "text-[11px] font-semibold after:content-[attr(data-text)]",
        held ? "bg-warnt text-warn" : count ? "bg-s2 text-mut" : "bg-okt text-ok",
        FOCUS_RING,
        selected ? (held ? RING_ON_WARN : RING) : held && "shadow-[inset_0_0_0_1px_var(--warn)]",
      )}
      style={{ top: top + 3, left: pct(scale, m.tMs), minWidth: `max(8px, ${spanPct}%)` }}
    />
  );
});
