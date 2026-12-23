// apps/web/src/components/timeline/slice-chart.tsx
//
// What a slice draws (slice.tsx): the timeline's row backgrounds, SVG, labels, markers and marker tooltip over one
// span, on a track that never moves. A span is a track as many times wider than its box as the pull is longer than the
// span, shifted left to the span's start and clipped, so every part draws as it does in the timeline.
//
// The markers are one tab stop: the arrow keys, Home and End step through them, Enter or a click opens the pop-up
// replay at the marker's moment, and Escape hides a tooltip. The crosshair and the damage readout follow the pointer,
// or the focused marker while the pointer is elsewhere. A press off the markers does nothing.

"use client";

import { useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from "react";

import { openMoment } from "@/components/panel/open-request";
import { useSpellIconUrls } from "@/components/shared/boss-art";

import { H_PHASE } from "./channel-layout";
import { LABEL_COL_MIN, type ChannelId } from "./channels";
import { ChartSvg, type Phase } from "./chart-svg";
import { MarkerLayer, RowBackgrounds, RowLabels } from "./chart-rows";
import { Crosshair } from "./crosshair";
import { CrosshairStore } from "./crosshair-store";
import { LABEL_COL_VAR } from "./label-column";
import { MarkerTooltip } from "./marker-tooltip";
import { visibleMarkers, type DeathMark, type TimelineModel } from "./markers";
import { MOTION_OFF } from "./motion";
import { makeTimeScale, tickStepMs } from "./scale";
import type { SliceView } from "./slice-layout";
import { useElementWidth } from "./use-element-width";
import { useMarkerGroup } from "./use-marker-group";

const NONE: never[] = [];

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
}: SliceChartProps) {
  const { model, layout, span, zoom } = view;
  const icons = useSpellIconUrls();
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

  const drawn = (id: ChannelId) => layout.rows.some((r) => r.id === id);
  return (
    <div className="overflow-x-auto" style={{ ...MOTION_OFF, [LABEL_COL_VAR]: `${LABEL_COL_MIN}px` } as React.CSSProperties}>
      {/* The least width the timeline packs its rows for, as in the timeline itself. */}
      <div className="grid min-w-[calc(var(--label-col)_+_610px)] grid-cols-[var(--label-col)_minmax(0,1fr)] gap-x-2.5">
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
            <Crosshair store={crosshair} durationMs={durationMs} top={H_PHASE} axis={layout.ticks} />
          </div>
        </div>
      </div>
      <MarkerTooltip store={store} model={tipModel} code={code} phases={phases} />
    </div>
  );
}
