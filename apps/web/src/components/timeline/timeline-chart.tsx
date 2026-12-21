// apps/web/src/components/timeline/timeline-chart.tsx
//
// The timeline itself: the reader's channels as rows on one time scale. Loaded only in the browser (pull-timeline.tsx,
// next/dynamic with ssr: false), behind a placeholder of about the same height.
//
// Above the chart, the channel controls (channels-menu.tsx): the presets and the Channels menu, with this pull's
// counts per channel and "Not in this pull" for a channel it has nothing for. The settings are saved in this browser
// (channels.ts); the rows are `visibleChannels(settings)` top to bottom, each laid out by channel-layout.ts and drawn by
// its channel component (channel-rows.tsx picks it: channel-mechanics, -deaths, -spans, -casts, -series, -dispels). A
// channel with nothing on this pull keeps its place in the settings and isn't drawn. The Mechanics channel's layout
// (mechanics-channel.ts) is worked out here, from the model, the mechanics' facts and the two folds in the settings
// (`mechanicsOpen`, `damageSourcesOpen`), and passed to its row, its label and the row heights.
//
// The row labels sit in a column whose width is the reader's (`labelWidth` in the settings, 150 to 320 px), set as one
// CSS variable the chart and the whole-pull strip both read. Its handle (label-column.tsx) fills the gap between the
// labels and the track; a drag widens the column at once and saves the width on release.
//
// This file owns what the rows share:
//   1. the row backgrounds and the SVG (chart-svg.tsx:
//      phases, each drawn span's shading across every row, ticks, cutoff, the zoomed window);
//   2. one marker group over every row: real <button>s placed by percentage, inside a box per row. The group is one
//      tab stop: arrow keys move focus between the drawn markers in time order across rows (ties by row order, top to
//      bottom; `visibleMarkers` in markers.ts), Enter or a click selects (`onSelect`, with a mechanic's cluster
//      number), Escape clears, Z zooms to 10 s;
//   3. one tooltip for the marker under the pointer or with keyboard focus (marker-tooltip.tsx), the legend and the
//      marker list (marker-list.tsx), which names every cast the chart doesn't draw.
//
// Selecting a window, a death or a cast dims every marker it doesn't link to (`linkedIds` in markers.ts). The dim is
// one CSS rule on the group (`data-linking`) over the markers not flagged `data-linked`, so a selection re-renders
// only the linked markers, not the thousand others. Each marker reads whether it is selected, linked and the tab stop
// from a small store (marker-store.ts). The marker layer renders once per model, rows and view; the personal rows,
// which follow the selected death, are a layer of their own below the channels, so showing them moves nothing above.
//
// The zoom buttons sit above the chart, beside the channel controls. Under the chart, view toggles beyond the
// channels: "Offensives per player" (shown while the Offensives channel is drawn: it as one row per caster instead of
// the density strip) and "Every player's personals" (personals belong to no channel; otherwise they show for the
// selected death's player). They are component state, like the zoom: a shared link doesn't carry them. Row
// backgrounds are one shade with a separator under each row, so nothing changes shade while rows slide.
//
// Axis zoom: the mouse wheel, or a trackpad's two-finger scroll or pinch, over the track zooms the time axis around the
// pointer, from the whole pull out to 10 s across the track in (scale.ts); + and - (keys and buttons) zoom around the
// middle, 0 shows the whole pull. A pinch arrives as a wheel event with Ctrl held (Chrome, Edge, Firefox) or as
// Safari's gesture events, and over the track it always zooms the chart, never the page. The track grows to that many
// times its box and scrolls sideways (shift + wheel, a trackpad's sideways swipe, the scrollbar); the row labels stay
// put. Markers are placed by percentage, so they follow at once; what depends on how much time a pixel is (packed
// rows and labels, stacked deaths, the strip's slices, the ticks) is laid out again for the new zoom (`zoomModel` in
// markers.ts) a moment later, off the wheel's path, and the rows grow or shrink to fit. Wheeling down at the whole
// pull scrolls the page.
//
// The pointer (track-gestures.ts, geometry in pan.ts): a crosshair line across every row follows it, with its time on
// the axis, and the series label reads out at it. The replay's playhead (lib/playhead.ts) is a second, accent line;
// a click on the track off the markers moves it (`onScrub`) (crosshair-store.ts; a marker given keyboard focus moves it there
// while the pointer is elsewhere). Dragging the track pans it sideways; dragging on the phases band or the time axis,
// or with Shift held anywhere, is the brush, which picks a window for `?t` (30 s at most). A drag never selects a
// marker. While zoomed in, the whole-pull strip (whole-pull-strip.tsx) shows above the chart with a box for the part
// in view; the track's scroll and zoom move the box (the view store, updated on every scroll and zoom) and moving the
// box scrolls the track.
//
// Following the playhead (`followMs`, the Beside layout): the axis is zoomed so the track's box shows `followMs` of
// the pull, and every playhead change scrolls it to keep the playhead in the middle (held inside the pull at either
// end; `followWindow`). The zoom buttons, the wheel and the zoom keys stand down meanwhile (the window's own control
// replaces them), and the whole-pull strip sits under the chart, where moving its box moves the playhead. Leaving it
// shows the whole pull again.
//
// Focus (the 2 px info ring) and selection (the accent ring with its halo) are separate and may sit on different
// markers. The component takes its state and callbacks as props; the URL lives in pull-timeline.tsx.
//
// Motion (motion.ts, one duration and easing for all of it, off under reduced motion): rows slide to their place
// (translateY), grow and shrink, fade in when they appear and collapse out when they leave (row-presence.ts keeps a
// leaving row one motion, inert); markers slide to their new row on a repack; the axis and the crosshair follow the
// track's foot. The zoom itself (the track's width, every x) never animates. Motion starts with the reader's first
// press, key or wheel in the chart, so the first render and the data landing right after it stay still.

"use client";

import {
  memo,
  useCallback,
  useDeferredValue,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";

import { followWindow } from "@/components/replay/layout-state";
import { useSpellIconUrls } from "@/components/shared/boss-art";
import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { Button } from "@/components/ui/button";
import type { TimeWindow } from "@/lib/focus";
import { currentPlayhead, subscribePlayhead } from "@/lib/playhead";
import { cn } from "@/lib/utils";

import { PersonalLabels, PersonalLayer } from "./channel-casts";
import { H_PHASE, H_PLAYER_ROW, H_TICKS, channelNotes, layoutChannels, type ChartLayout } from "./channel-layout";
import type { MechanicsView } from "./channel-mechanics";
import { type WipeToggle } from "./channel-deaths";
import { ChannelLabel, ChannelMarkers } from "./channel-rows";
import { useChannelSettings, visibleChannels, type ChannelId } from "./channels";
import { ChannelControls } from "./channels-menu";
import { Legend, ViewToggle } from "./chart-legend";
import { ChartSvg, type Phase } from "./chart-svg";
import { BrushBox, Crosshair, PlayheadLine } from "./crosshair";
import { CrosshairStore, ViewStore } from "./crosshair-store";
import { fitLabelWidth, LABEL_COL_VAR, LabelColumnHandle } from "./label-column";
import { MarkerList } from "./marker-list";
import { DIM_UNLINKED, MarkerUiStore, type MarkerActions } from "./marker-store";
import { MarkerTooltip } from "./marker-tooltip";
import {
  densityBins,
  indexOfRef,
  isStepKey,
  linkedIds,
  foldWipe,
  personalPlayersFor,
  stepIndex,
  visibleMarkers,
  zoomModel,
  type TimelineModel,
  mechanicPlace,
  type MechanicPlace,
} from "./markers";
import { layoutMechanics } from "./mechanics-channel";
import { ENTER_FADE, HEIGHT_MOTION, MOTION_OFF, ROW_MOTION, atY, settleMotion } from "./motion";
import { scrollForStart, visibleWindow } from "./pan";
import { useLeavingRows, type DrawnRow } from "./row-presence";
import { anchoredScroll, makeTimeScale, maxZoom, stepZoom, tickStepMs, PINCH_STEP_PX, WHEEL_STEP_PX, type TimeScale } from "./scale";
import { useTrackGestures } from "./track-gestures";
import { WholePullStrip, revealStrip } from "./whole-pull-strip";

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

/** Safari's GestureEvent, which the DOM types don't include: the pinch's factor since it began, and where it is. */
interface GestureLike extends Event {
  scale: number;
  clientX: number;
}

const EMPTY: never[] = [];

// ---------------------------------------------------------------------------
// The chart
// ---------------------------------------------------------------------------

export interface TimelineChartProps {
  code: string;
  model: TimelineModel;
  durationMs: number;
  cutoffMs: number | null;
  phases: Phase[];
  /** The selected evidence ref (`?ref=`). */
  selectedRef: string | null;
  /** The zoomed window (`?t=`), already fitted to the fight. */
  zoom: TimeWindow | null;
  /** A marker's ref, and for a mechanic marker its cluster's or failure's place among the mechanic's; null clears. */
  onSelect: (ref: string | null, place?: MechanicPlace) => void;
  onZoom: (window: TimeWindow | null) => void;
  /** Z: zoom to 10 s around a marker's time. */
  onZoomAround: (atMs: number) => void;
  /** A click on the track off the markers: move the shared playhead there. */
  onScrub?: (ms: number) => void;
  /** A mechanic's facts from the encounter's names lookup (description, rule, icon); names only without it. */
  mechanics?: (id: string) => MechanicFacts;
  /** Follow the playhead in a window this long (ms); null or absent shows the axis as the reader zooms it. */
  followMs?: number | null;
}

export default function TimelineChart(props: TimelineChartProps) {
  const icons = useSpellIconUrls();
  const { code, model: baseModel, durationMs, cutoffMs, phases, selectedRef: urlRef, zoom, onZoom, mechanics } = props;
  const followMs = props.followMs ?? null;
  const followRef = useRef(followMs);
  useLayoutEffect(() => {
    followRef.current = followMs;
  }, [followMs]);
  const { settings, actions: channelActions } = useChannelSettings();
  // The row labels' column: saved in the settings, and while its handle is dragged the drag's width.
  const [dragLabelWidth, setDragLabelWidth] = useState<number | null>(null);
  const labelWidth = dragLabelWidth ?? settings.labelWidth;
  const labelGridRef = useRef<HTMLDivElement>(null);
  const commitLabelWidth = useCallback(
    (width: number) => {
      setDragLabelWidth(null);
      channelActions.setLabelWidth(width);
    },
    [channelActions],
  );
  const fitLabels = useCallback(() => fitLabelWidth(labelGridRef.current, labelWidth), [labelWidth]);
  const channels = useMemo(() => visibleChannels(settings), [settings]);
  const notes = useMemo(() => channelNotes(baseModel), [baseModel]);
  // The axis zoom: the track is `axisZoom` times its box. The markers' layout follows a moment later (`layoutZoom`).
  const [axisZoom, setAxisZoom] = useState(1);
  const layoutZoom = useDeferredValue(axisZoom);
  const zoomed = useMemo(() => zoomModel(baseModel, durationMs, layoutZoom), [baseModel, durationMs, layoutZoom]);
  const { mechanicsOpen, damageSourcesOpen } = settings;
  const mechLayout = useMemo(
    () =>
      layoutMechanics(zoomed, mechanics, {
        open: mechanicsOpen,
        sourcesOpen: damageSourcesOpen,
        durationMs,
        bins: densityBins(layoutZoom),
      }),
    [zoomed, mechanics, mechanicsOpen, damageSourcesOpen, durationMs, layoutZoom],
  );
  const mechanicsView = useMemo<MechanicsView>(
    () => ({
      layout: mechLayout,
      setOpen: channelActions.setMechanicsOpen,
      setSourcesOpen: channelActions.setDamageSourcesOpen,
    }),
    [mechLayout, channelActions],
  );
  // A click or Escape shows at once; the URL catches up and then wins.
  const [local, setLocal] = useState<{ from: string | null; value: string | null } | null>(null);
  // Once the URL moves off the value it had at the click (caught up, or changed elsewhere, as closing the detail
  // window does), the URL wins for good: kept, the click would come back when the URL returned to that value.
  if (local && local.from !== urlRef) setLocal(null);
  const selectedRef = local && local.from === urlRef ? local.value : urlRef;
  // The wipe's deaths fold into one marker until it is opened, or one of them is selected (by the URL, or the list).
  const [wipeOpened, setWipeOpened] = useState(false);
  const wipeOpen = wipeOpened || zoomed.deaths.some((d) => d.afterCutoff && d.ref === selectedRef);
  const model = useMemo(
    () => (wipeOpen ? zoomed : foldWipe(zoomed, durationMs, layoutZoom)),
    [wipeOpen, zoomed, durationMs, layoutZoom],
  );
  const wipe = useMemo<WipeToggle>(
    () => ({ open: wipeOpen, setOpen: setWipeOpened, locked: wipeOpen && !wipeOpened }),
    [wipeOpen, wipeOpened],
  );
  const [offensiveByCaster, setOffensiveByCaster] = useState(false);
  const [allPersonals, setAllPersonals] = useState(false);
  const personalKey = personalPlayersFor(model, selectedRef, allPersonals).join("\n");
  const personalPlayers = useMemo(() => (personalKey ? personalKey.split("\n") : EMPTY), [personalKey]);
  const ordered = useMemo(
    () => visibleMarkers(model, { channels, offensiveByCaster, personalPlayers }),
    [model, channels, offensiveByCaster, personalPlayers],
  );
  const linked = useMemo(() => linkedIds(model, selectedRef), [model, selectedRef]);
  // The channel rows don't move when the personal rows change, so the main marker layer keeps its layout.
  const baseLayout = useMemo(
    () => layoutChannels(channels, model, { offensiveByCaster, mechanics: mechLayout }),
    [channels, model, offensiveByCaster, mechLayout],
  );
  const layout = useMemo<ChartLayout>(() => {
    const ticks = baseLayout.personal + personalPlayers.length * H_PLAYER_ROW;
    return { ...baseLayout, personalRows: personalPlayers.length, ticks, total: ticks + H_TICKS };
  }, [baseLayout, personalPlayers.length]);
  const drawn = useMemo(() => new Set<ChannelId>(baseLayout.rows.map((r) => r.id)), [baseLayout]);
  // The rows drawn: the layout's, plus any that just left, collapsing (row-presence.ts).
  const drawnRows = useLeavingRows(baseLayout.rows, baseLayout.personal);
  // Motion starts with the reader's first press, key or wheel in the chart (`settleMotion`): until then the timing is
  // 0 ms, so the first render and what lands right after it (the mechanics' facts, the icons) never animate.
  const rootRef = useRef<HTMLDivElement>(null);
  const settle = useCallback(() => settleMotion(rootRef.current), []);
  const viewportRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const groupRef = useRef<HTMLDivElement>(null);
  const width = useElementWidth(trackRef);
  const scale = useMemo(() => makeTimeScale(durationMs, width), [durationMs, width]);
  // Markers are placed by percentage, which doesn't depend on the measured width, so they don't re-render for it.
  const pctScale = useMemo(() => makeTimeScale(durationMs, 100), [durationMs]);

  const [store] = useState(() => new MarkerUiStore());
  const [crosshair] = useState(() => new CrosshairStore());
  const [view] = useState(() => new ViewStore(durationMs));
  const brushRef = useRef<HTMLDivElement>(null);
  // The zoom the track is drawn at (`zoomNow` runs ahead of it until the next commit), and the rulers' edges.
  const drawnZoom = useRef(1);
  const rulers = useRef({ top: H_PHASE, bottom: layout.ticks });
  useLayoutEffect(() => {
    rulers.current = { top: H_PHASE, bottom: layout.ticks };
  }, [layout.ticks]);
  const gestures = useTrackGestures({
    viewportRef,
    trackRef,
    brushRef,
    zoomRef: drawnZoom,
    rulersRef: rulers,
    durationMs,
    crosshair,
    onBrush: onZoom,
    onScrub: props.onScrub,
  });
  const { refreshCrosshair, pointerOver } = gestures;
  /** The view store from the track's scroll and zoom: the strip's box follows it. */
  const syncView = useCallback(() => {
    const vp = viewportRef.current;
    if (vp) view.set(visibleWindow(vp.scrollLeft, vp.clientWidth, drawnZoom.current, durationMs));
  }, [view, durationMs]);
  /** Scroll the track so the view starts at `startMs` (the strip's box moved). */
  const moveView = useCallback(
    (startMs: number) => {
      const vp = viewportRef.current;
      if (!vp) return;
      vp.scrollLeft = scrollForStart(startMs, vp.clientWidth, drawnZoom.current, durationMs);
      syncView();
    },
    [syncView, durationMs],
  );
  useLayoutEffect(syncView, [syncView, width]);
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

  // A toggle, a channel or a selection can hide the marker that was the tab stop: fall back to the default one.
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
    drawnZoom.current = axisZoom;
    if (a && vp) vp.scrollLeft = anchoredScroll(a.scrollLeft, a.atPx, vp.clientWidth, a.from, axisZoom);
    syncView();
    refreshCrosshair();
  }, [axisZoom, syncView, refreshCrosshair]);
  const zoomBy = useCallback(
    (steps: number) => zoomTo(stepZoom(zoomNow.current, steps, durationMs)),
    [zoomTo, durationMs],
  );

  // Following the playhead: the zoom that shows `followMs` across the box, and the scroll that centres the playhead,
  // set again on every playhead change. Leaving it shows the whole pull.
  const followed = useRef(false);
  useLayoutEffect(() => {
    if (followMs === null) {
      if (followed.current) zoomTo(1);
      followed.current = false;
      return;
    }
    followed.current = true;
    zoomTo(Math.min(maxZoom(durationMs), Math.max(1, durationMs / followMs)));
  }, [followMs, durationMs, zoomTo]);
  useLayoutEffect(() => {
    if (followMs === null) return;
    const place = () => {
      const vp = viewportRef.current;
      if (!vp) return;
      const { startMs } = followWindow(currentPlayhead() ?? 0, followMs, durationMs);
      vp.scrollLeft = scrollForStart(startMs, vp.clientWidth, drawnZoom.current, durationMs);
      syncView();
    };
    place();
    return subscribePlayhead(place);
  }, [followMs, durationMs, axisZoom, width, syncView]);
  /** The whole-pull strip's box moved while following: the playhead goes to its middle. */
  const moveFollowed = useCallback(
    (startMs: number) => {
      if (followMs === null) return;
      latest.current.props.onScrub?.(Math.min(durationMs, Math.max(0, startMs + followMs / 2)));
    },
    [followMs, durationMs],
  );
  // The Zoom in button from the whole pull opens the whole-pull strip: once it has opened, it is scrolled into view if
  // it isn't (`revealStrip`). The wheel, a pinch and the keys don't scroll the page: the pointer or focus is on the
  // track, which would move under it.
  const stripRef = useRef<HTMLDivElement>(null);
  const zoomByButton = useCallback(
    (steps: number) => {
      const opening = zoomNow.current <= 1;
      zoomBy(steps);
      if (opening && zoomNow.current > 1) revealStrip(stripRef.current);
    },
    [zoomBy],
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
      if (followRef.current !== null) return; // following the playhead: the window's control sets the zoom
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
      if (followRef.current !== null) return;
      event.preventDefault();
      startZoom = zoomNow.current;
    };
    const onGestureChange = (event: Event) => {
      if (followRef.current !== null) return;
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

  // Scrolling the track moves the markers out from under their tooltip, the strip's box with it, and another time
  // under the crosshair.
  const onScroll = useCallback(() => {
    if (store.get().tip) store.set({ tip: null });
    syncView();
    refreshCrosshair();
  }, [store, syncView, refreshCrosshair]);

  // A selection made elsewhere (a chip, the panel, Back) moves the tab stop to it, unless focus is in the timeline,
  // and scrolls a zoomed track to show it.
  useEffect(() => {
    if (!selectedRef || selectedIndex < 0) return;
    const vp = viewportRef.current;
    if (vp && zoomNow.current > 1 && durationMs > 0 && followRef.current === null) {
      const x = (ordered[selectedIndex]!.tMs / durationMs) * vp.scrollWidth;
      if (x < vp.scrollLeft || x > vp.scrollLeft + vp.clientWidth) vp.scrollLeft = x - vp.clientWidth / 2;
    }
    if (groupRef.current?.contains(document.activeElement)) return;
    store.set({ activeId: ordered[selectedIndex]!.id });
  }, [store, selectedRef, selectedIndex, ordered, durationMs]);

  const chooseRef = useCallback(
    (value: string | null, place?: MechanicPlace) => {
      const { props: p } = latest.current;
      setLocal({ from: p.selectedRef, value });
      store.set({ selectedRef: value });
      if (place === undefined) p.onSelect(value);
      else p.onSelect(value, place);
    },
    [store],
  );

  const actions = useMemo<MarkerActions>(
    () => ({
      store,
      select: (m) => {
        store.set({ activeId: m.id });
        // A mechanic marker selects its mechanic at its cluster, or at its failure outside clusters.
        chooseRef(m.ref, m.lane === "mechanic" ? mechanicPlace(m) : undefined);
      },
      focus: (m, el) => {
        store.set({ activeId: m.id, tip: { id: m.id, anchor: el } });
        // Keyboard focus moves the crosshair to the marker; a pointer over the track keeps it.
        if (!pointerOver()) crosshair.set(m.tMs);
      },
      blur: (m) => {
        if (store.get().tip?.id === m.id) store.set({ tip: null });
        if (!pointerOver()) crosshair.set(null);
      },
      hover: (m, el) => store.set({ tip: { id: m.id, anchor: el } }),
      leave: (m) => {
        const tip = store.get().tip;
        // Keyboard focus keeps its tooltip when the pointer moves off another marker.
        if (tip?.id === m.id && document.activeElement !== tip.anchor) store.set({ tip: null });
      },
    }),
    [store, chooseRef, crosshair, pointerOver],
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
    } else if (followRef.current !== null && (event.key === "+" || event.key === "=" || event.key === "-" || event.key === "0")) {
      // Following the playhead: the window's control sets the zoom.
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
  const shade = <T,>(id: ChannelId, list: readonly T[]): readonly T[] => (drawn.has(id) ? list : EMPTY);

  return (
    <div
      ref={rootRef}
      data-testid="timeline-chart"
      className="flex flex-col gap-2"
      style={MOTION_OFF}
      // Capture, so the menu's portalled popover and the track's own handlers count too.
      onPointerDownCapture={settle}
      onKeyDownCapture={settle}
      onWheelCapture={settle}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <ChannelControls settings={settings} actions={channelActions} notes={notes} />
        {/* Above the chart, so the whole-pull strip a zoom opens appears just below the button pressed. */}
        <div role="group" aria-label="Time axis zoom" className={cn("flex items-center gap-1", followMs !== null && "hidden")}>
          <Button type="button" variant="secondary" size="sm" onClick={() => zoomBy(-1)} disabled={axisZoom <= 1}>
            Zoom out
          </Button>
          <Button type="button" variant="secondary" size="sm" onClick={() => zoomByButton(1)} disabled={axisZoom >= top}>
            Zoom in
          </Button>
          <Button type="button" variant="secondary" size="sm" onClick={() => zoomTo(1)} disabled={axisZoom <= 1}>
            Whole pull
          </Button>
        </div>
      </div>
      {baseLayout.rows.length === 0 && (
        <p className="m-0 text-xs text-mut" data-testid="no-channels">
          None of the channels turned on has anything on this pull. Pick a preset or turn more on in Channels.
        </p>
      )}
      {/* The label column's width is one variable both grids read; the chart's least width keeps the track at least
          TRACK_MIN_PX (markers.ts), the width every label and row is packed for, however wide the labels are. */}
      <div className="overflow-x-auto" style={{ [LABEL_COL_VAR]: `${labelWidth}px` } as React.CSSProperties}>
        {followMs === null && (
          <WholePullStrip
            ref={stripRef}
            model={baseModel}
            durationMs={durationMs}
            phases={phases}
            view={view}
            zoomed={axisZoom > 1}
            onMove={moveView}
          />
        )}
        <div
          ref={labelGridRef}
          className="relative grid min-w-[calc(var(--label-col)_+_610px)] grid-cols-[var(--label-col)_minmax(0,1fr)] gap-x-2.5"
        >
          <LabelColumnHandle width={labelWidth} onChange={setDragLabelWidth} onCommit={commitLabelWidth} fit={fitLabels} />
          <RowLabels
            crosshair={crosshair}
            layout={layout}
            rows={drawnRows}
            model={model}
            code={code}
            offensiveByCaster={offensiveByCaster}
            personalPlayers={personalPlayers}
            mechanics={mechanics}
            mechanicsView={mechanicsView}
          />
          <div
            ref={viewportRef}
            data-testid="timeline-viewport"
            data-zoom={axisZoom}
            onScroll={onScroll}
            {...gestures.handlers}
            className={cn(
              "relative min-w-0 overflow-x-auto overflow-y-hidden select-none",
              axisZoom > 1 ? "cursor-grab" : "cursor-crosshair",
              "data-[gesture=pan]:cursor-grabbing data-[gesture=brush]:cursor-col-resize",
            )}
          >
            <div
              ref={trackRef}
              // The height follows the rows; the width is the zoom, so it never transitions.
              className={cn("relative", HEIGHT_MOTION)}
              style={{ height: layout.total, width: `${axisZoom * 100}%` }}
            >
              <RowBackgrounds layout={layout} rows={drawnRows} />
              {width > 0 && (
                <ChartSvg
                  width={width}
                  layout={layout}
                  scale={scale}
                  tickStep={tickStepMs(durationMs / layoutZoom)}
                  durationMs={durationMs}
                  cutoffMs={cutoffMs}
                  phases={phases}
                  bands={shade("raid-buffs", model.bands)}
                  windows={shade("damage-windows", model.windows)}
                  burns={shade("burn-windows", model.burns)}
                  zoom={zoom}
                />
              )}
              <BrushBox boxRef={brushRef} height={layout.ticks} />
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
                  rows={drawnRows}
                  model={model}
                  scale={pctScale}
                  actions={actions}
                  icons={icons}
                  offensiveByCaster={offensiveByCaster}
                  mechanicsView={mechanicsView}
                  wipe={wipe}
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
              <PlayheadLine durationMs={durationMs} top={H_PHASE} axis={layout.ticks} />
              <Crosshair store={crosshair} durationMs={durationMs} top={H_PHASE} axis={layout.ticks} />
            </div>
          </div>
        </div>
        {followMs !== null && (
          <div className="mt-2" data-testid="follow-strip">
            <WholePullStrip
              model={baseModel}
              durationMs={durationMs}
              phases={phases}
              view={view}
              zoomed={axisZoom > 1}
              onMove={moveFollowed}
            />
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {drawn.has("offensives") && (
          <ViewToggle pressed={offensiveByCaster} onChange={setOffensiveByCaster}>
            Offensives per player
          </ViewToggle>
        )}
        <ViewToggle pressed={allPersonals} onChange={setAllPersonals}>
          Every player&apos;s personals
        </ViewToggle>
        <span className="text-xs text-mut">Select a death to show that player&apos;s personals.</span>
      </div>
      <Legend drawn={drawn} />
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

/** Every channel's markers, each in a box at its row's top, rendered once per model, rows and view. */
const MarkerLayer = memo(function MarkerLayer({
  rows,
  model,
  scale,
  actions,
  icons,
  offensiveByCaster,
  mechanicsView,
  wipe,
}: {
  rows: readonly DrawnRow[];
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
  /** Cooldown spell icon URLs by spell ID (`GET /v1/art/spells`); undefined until read. */
  icons: Record<string, string> | undefined;
  offensiveByCaster: boolean;
  mechanicsView: MechanicsView;
  wipe: WipeToggle;
}) {
  return (
    <>
      {rows.map((row) => (
        <div
          key={row.id}
          {...rowAttrs(row, "data-row-channel")}
          className={cn("absolute inset-x-0", ROW_MOTION, ENTER_FADE, row.leaving && "opacity-0")}
          style={{ ...atY(row.top), height: row.height }}
        >
          <ChannelMarkers
            row={row}
            model={model}
            scale={scale}
            actions={actions}
            icons={icons}
            offensiveByCaster={offensiveByCaster}
            mechanicsView={mechanicsView}
            wipe={wipe}
          />
        </div>
      ))}
    </>
  );
});

/**
 * A row's channel attribute (`data-row-channel`, `data-label-channel`), or `data-leaving-channel` while it collapses on
 * its way out; a leaving row is inert and hidden from assistive tech.
 */
function rowAttrs(row: DrawnRow, name: "data-row-channel" | "data-label-channel") {
  return row.leaving
    ? { "data-leaving-channel": row.id, inert: true, "aria-hidden": true as const }
    : { [name]: row.id };
}

/**
 * Each row's background under the SVG: one shade for every channel, a separator under each, the personal rows
 * warn-tinted. Not alternating: an alternation by place would swap shades the moment a row above leaves, while the
 * rows are still sliding, and the window blocks (`bg-s2`) would vanish on every other row.
 */
const RowBackgrounds = memo(function RowBackgrounds({ layout, rows }: { layout: ChartLayout; rows: readonly DrawnRow[] }) {
  return (
    <div aria-hidden className="absolute inset-0">
      {rows.map((row) => (
        <div
          key={row.id}
          className={cn(
            "absolute inset-x-0 border-b border-line bg-s1",
            ROW_MOTION,
            ENTER_FADE,
            row.leaving && "opacity-0",
          )}
          style={{ ...atY(row.top), height: row.height }}
        />
      ))}
      {Array.from({ length: layout.personalRows }, (_, i) => (
        <div
          key={`personal-${i}`}
          className={cn("absolute inset-x-0 border-b border-line bg-warnt", ROW_MOTION, ENTER_FADE)}
          style={{ ...atY(layout.personal + i * H_PLAYER_ROW), height: H_PLAYER_ROW }}
        />
      ))}
    </div>
  );
});

const RowLabels = memo(function RowLabels({
  layout,
  rows,
  model,
  code,
  offensiveByCaster,
  personalPlayers,
  mechanics,
  mechanicsView,
  crosshair,
}: {
  layout: ChartLayout;
  rows: readonly DrawnRow[];
  model: TimelineModel;
  code: string;
  offensiveByCaster: boolean;
  personalPlayers: readonly string[];
  mechanics?: (id: string) => MechanicFacts;
  mechanicsView: MechanicsView;
  crosshair: CrosshairStore;
}) {
  return (
    <div className={cn("flex flex-col", HEIGHT_MOTION)} style={{ height: layout.total }}>
      <span className="flex shrink-0 items-center text-xs text-mut" style={{ height: H_PHASE }}>
        Phases
      </span>
      {rows.map((row) => (
        <div
          key={row.id}
          {...rowAttrs(row, "data-label-channel")}
          className={cn("flex shrink-0 flex-col overflow-hidden", ROW_MOTION, ENTER_FADE, row.leaving && "opacity-0")}
          style={{ height: row.height }}
        >
          <ChannelLabel
            row={row}
            model={model}
            code={code}
            mechanics={mechanics}
            offensiveByCaster={offensiveByCaster}
            mechanicsView={mechanicsView}
            crosshair={crosshair}
          />
        </div>
      ))}
      <PersonalLabels players={personalPlayers} code={code} />
    </div>
  );
});
