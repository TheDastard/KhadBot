// apps/web/src/components/timeline/slice/slice-chart.tsx
//
// What a slice draws (slice.tsx): the timeline's row backgrounds, SVG, labels, markers and marker tooltip over one
// span, on a track that never moves. A span is a track as many times wider than its box as the pull is longer than the
// span, shifted left to the span's start and clipped, so every part draws as it does in the timeline.
//
// The markers are one tab stop: the arrow keys, Home and End step through them, Enter or a click opens the pop-up
// replay at the marker's moment, and Escape hides a tooltip. The crosshair and the damage readout follow the pointer,
// or the focused marker while the pointer is elsewhere. A press off the markers does nothing.
//
// With noted lanes the labels' column is wider, for the player and the spell, and over a whole pull a column at the
// end says how often each was cast. A narrow window scrolls the chart in its own box: noted lanes keep their names in
// view as it does, and it opens with the page's subject in the middle.

"use client";

import { useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from "react";

import { openMoment } from "@/components/panel/open-request";
import { useSpellIconUrls } from "@/components/shared/boss-art";
import { cn } from "@/lib/utils";

import { LaneCounts } from "../rows/channel-healers";
import { H_PHASE } from "../rows/channel-layout";
import { LABEL_COL_MIN, type ChannelId } from "../channels";
import { ChartSvg, type Phase } from "../chart/chart-svg";
import { MarkerLayer, RowBackgrounds, RowLabels } from "../chart/chart-rows";
import { Crosshair } from "../chart/crosshair";
import { CrosshairStore } from "../crosshair-store";
import { LABEL_COL_VAR } from "../chart/label-column";
import { MarkerTooltip } from "../chart/marker-tooltip";
import { visibleMarkers } from "../marker-links";
import type { DeathMark, TimelineModel } from "../markers";
import { MOTION_OFF } from "../motion";
import { makeTimeScale, tickStepMs } from "../scale";
import type { SliceView } from "./slice-layout";
import { SlicePeaks, type SlicePeak } from "./slice-peaks";
import { useElementWidth } from "../use-element-width";
import { useMarkerGroup } from "../chart/use-marker-group";

const NONE: never[] = [];
/** The labels' column with a player and a spell in it; on a phone the player alone, to leave the chart room. */
const NOTED_LABEL_COL = "[--label-col:104px] sm:[--label-col:236px]";
/** The counts' column, px. */
const COUNT_COL = 82;

export interface SliceChartProps {
  code: string;
  label: string;
  view: SliceView;
  durationMs: number;
  cutoffMs: number | null;
  phases: Phase[];
  /** Every death of the pull, which a marker's tooltip counts from. */
  deaths: DeathMark[];
  subject: string | null;
  /** The id of the text saying what the keys do. */
  describedBy: string;
  peaks?: readonly SlicePeak[];
}

export default function SliceChart({
  code,
  label,
  view,
  durationMs,
  cutoffMs,
  phases,
  deaths,
  subject,
  describedBy,
  peaks = NONE,
}: SliceChartProps) {
  const { model, layout, span, zoom } = view;
  const icons = useSpellIconUrls();
  const boxRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const width = useElementWidth(trackRef);
  const scale = useMemo(() => makeTimeScale(durationMs, width), [durationMs, width]);
  const pctScale = useMemo(() => makeTimeScale(durationMs, 100), [durationMs]);
  const [crosshair] = useState(() => new CrosshairStore());
  const over = useRef(false);

  const ordered = useMemo(
    () =>
      visibleMarkers(model, {
        channels: layout.rows.map((r) => r.id),
        offensiveByCaster: false,
        personalPlayers: NONE,
      }),
    [model, layout],
  );
  const { store, actions, groupRef, onKeyDown } = useMarkerGroup({
    ordered,
    selectedRef: subject,
    linked: null,
    opensWindow: true,
    onPress: (m) => openMoment({ tMs: m.tMs, ref: m.ref }),
    onFocus: (m) => {
      if (!over.current) crosshair.set(m ? m.tMs : null);
    },
    onKey: (event) => {
      if (event.key === "Escape") store.set({ tip: null });
    },
  });
  const tipModel = useMemo<TimelineModel>(() => ({ ...model, deaths }), [model, deaths]);

  // The track is the pull's whole length, so a place on it is a time, whatever part of it shows.
  const follow = (event: PointerEvent<HTMLDivElement>) => {
    const track = trackRef.current?.getBoundingClientRect();
    if (event.pointerType === "touch" || !track?.width) return;
    over.current = true;
    crosshair.set(Math.min(span.endMs, Math.max(span.startMs, ((event.clientX - track.left) / track.width) * durationMs)));
  };
  const leave = () => {
    over.current = false;
    crosshair.set(null);
  };
  useLayoutEffect(() => crosshair.set(null), [crosshair, view]);

  // Where the box scrolls, it opens on the subject. Only then: the reader's own scrolling stays.
  const subjectMs = ordered.find((m) => m.ref === subject)?.tMs;
  const measured = width > 0;
  useLayoutEffect(() => {
    const [box, track] = [boxRef.current, trackRef.current];
    if (!box || !track || !measured || subjectMs === undefined || box.scrollWidth <= box.clientWidth) return;
    const [room, line] = [box.getBoundingClientRect(), track.getBoundingClientRect()];
    const labels = box.querySelector("[data-slice-labels]")?.getBoundingClientRect().width ?? 0;
    const at = line.left + (subjectMs / Math.max(1, durationMs)) * line.width;
    box.scrollLeft += at - (room.left + labels + (room.width - labels) / 2);
  }, [measured, subjectMs, durationMs]);

  const drawn = (id: ChannelId) => layout.rows.some((r) => r.id === id);
  const noted = model.healers.some((l) => l.noted);
  const lanesRow = noted && zoom === 1 ? layout.rows.find((r) => r.kind === "healers") : undefined;
  const seriesRow = layout.rows.find((r) => r.kind === "series");
  return (
    <div
      ref={boxRef}
      className={cn("overflow-x-auto", noted && NOTED_LABEL_COL)}
      style={{ ...MOTION_OFF, ...(noted ? {} : { [LABEL_COL_VAR]: `${LABEL_COL_MIN}px` }) } as React.CSSProperties}
    >
      {/* The least width the timeline packs its rows for, as in the timeline itself. */}
      <div
        className="grid gap-x-2.5"
        style={{
          gridTemplateColumns: `var(--label-col) minmax(0, 1fr)${lanesRow ? ` ${COUNT_COL}px` : ""}`,
          minWidth: `calc(var(--label-col) + ${610 + (lanesRow ? COUNT_COL + 10 : 0)}px)`,
        }}
      >
        {/* As wide as the column and its gap, so nothing shows between the names and the track as it scrolls. */}
        <div data-slice-labels="" className={cn(noted && "sticky left-0 z-20 -mr-2.5 bg-s1 pr-2.5")}>
          <RowLabels
            crosshair={crosshair}
            layout={layout}
            rows={layout.rows}
            model={model}
            code={code}
            offensiveByCaster={false}
            personalPlayers={NONE}
            fixed
          />
        </div>
        <div
          data-testid="slice-viewport"
          data-start={span.startMs}
          data-end={span.endMs}
          // `clip`, not `hidden`: a focused marker near an edge must not scroll the track.
          className="relative min-w-0 overflow-clip"
          onPointerMove={follow}
          onPointerLeave={leave}
        >
          <div
            ref={trackRef}
            className="relative"
            style={{
              height: layout.total,
              width: `${zoom * 100}%`,
              left: `${(-span.startMs / Math.max(1, durationMs)) * zoom * 100}%`,
            }}
          >
            <RowBackgrounds layout={layout} rows={layout.rows} />
            {width > 0 && (
              <ChartSvg
                width={width}
                layout={layout}
                scale={scale}
                tickStep={tickStepMs(durationMs / zoom)}
                durationMs={durationMs}
                cutoffMs={cutoffMs}
                phases={phases}
                bands={drawn("raid-buffs") ? model.bands : NONE}
                windows={drawn("damage-windows") ? model.windows : NONE}
                burns={drawn("burn-windows") ? model.burns : NONE}
                zoom={null}
              />
            )}
            <div
              ref={groupRef}
              role="group"
              aria-label={`${label}: timeline markers`}
              aria-describedby={describedBy}
              onKeyDown={onKeyDown}
              className="pointer-events-none absolute inset-0 overflow-x-clip"
            >
              <MarkerLayer
                rows={layout.rows}
                model={model}
                scale={pctScale}
                actions={actions}
                icons={icons}
                offensiveByCaster={false}
              />
            </div>
            {seriesRow && width > 0 && peaks.length > 0 ? (
              <SlicePeaks peaks={peaks} series={model.series} scale={scale} top={seriesRow.top} cutoffMs={cutoffMs} />
            ) : null}
            <Crosshair store={crosshair} durationMs={durationMs} top={H_PHASE} axis={layout.ticks} />
          </div>
        </div>
        {lanesRow ? <LaneCounts lanes={model.healers} top={lanesRow.top} /> : null}
      </div>
      <MarkerTooltip store={store} model={tipModel} code={code} phases={phases} />
    </div>
  );
}
