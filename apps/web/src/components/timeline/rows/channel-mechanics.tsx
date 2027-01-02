// apps/web/src/components/timeline/rows/channel-mechanics.tsx
//
// The Mechanics channel, as mechanics-channel.ts lays it out: folded, the activity strip with a red tick per failing
// cluster (and per failure outside clusters); open, under the strip, a row per failing mechanic with a red badge per
// failing cluster, a row per dispel mechanic with a line per debuff from landing to dispel, the clean line and the
// damage sources behind their own toggle. The chart mounts it through channel-rows.tsx; its height is the layout's.
// Opening or closing either fold grows or shrinks the row (the chart's row motion); the inner rows sit at a translateY
// that slides when a repack moves them, and fade in when they appear (motion.ts).
//
// Each failing cluster and each failure outside clusters is one marker button, wherever it is drawn: the strip's tick
// while the channel is folded, the mechanic row's badge while it is open (the strip's ticks are then only drawn).
// So the keyboard reaches every failure once, in time order with the other channels' markers, and selecting one
// selects its mechanic at that cluster (a failure outside clusters selects the mechanic alone). Clusters without
// failures, the dispel lines and the damage sources are drawn, not markers: the dispel lines' text is a native title.
//
// The labels: the channel's name, its failure count and the "Show each mechanic" toggle; each failing mechanic's
// icon and name (KhadBot's compact tooltip when the encounter file describes it) on one line, and its failures on the
// next: the markers' red badge with the count ("n failures" to a screen reader) and who failed most; each dispel
// mechanic's count and median wait; how many have no failures; the "Show N damage sources" toggle.

"use client";

import { memo } from "react";

import { IconFallback } from "@/components/shared/ability-name";
import { MechanicIcon, MechanicTooltip, hasMechanicTip, type MechanicFacts } from "@/components/shared/mechanic-tip";
import { plural } from "@/lib/format";
import { cn } from "@/lib/utils";

import { FOCUS_RING, RING, pct, spanPct, useMarkerButton } from "./marker-button";
import type { MarkerActions } from "../marker-store";
import { type MechanicMark, type MechanicRow } from "../markers";
import {
  ACTIVITY_BAR,
  DISPEL_PAD,
  DISPEL_PITCH,
  H_MECH_LINE,
  H_MECH_ROW,
  H_MECH_SOURCE,
  H_MECH_STRIP,
  dispelText,
  tickHeight,
  type MechanicsLayout,
} from "./mechanics-channel";
import { ENTER_FADE, MARKER_MOTION, ROW_MOTION, atY } from "../motion";
import type { TimeScale } from "../scale";

/** The Mechanics channel's layout and its two folds, as the chart passes them down. */
export interface MechanicsView {
  layout: MechanicsLayout;
  setOpen: (open: boolean) => void;
  setSourcesOpen: (open: boolean) => void;
}

// ---------------------------------------------------------------------------
// The track
// ---------------------------------------------------------------------------

export const MechanicsMarkers = memo(function MechanicsMarkers({
  view,
  scale,
  actions,
}: {
  view: MechanicsView;
  scale: TimeScale;
  actions: MarkerActions;
}) {
  const { layout } = view;
  return (
    <>
      <ActivityStrip layout={layout} scale={scale} />
      {layout.ticks.map((m) =>
        layout.open ? (
          <span
            key={m.id}
            aria-hidden
            data-strip-tick={m.id}
            className="absolute w-[3px] -translate-x-1/2 rounded-[1px] bg-bad"
            style={{ left: pct(scale, m.tMs), bottom: H_MECH_STRIP - 18, height: tickHeight(m) }}
          />
        ) : (
          <TickButton key={m.id} m={m} scale={scale} actions={actions} />
        ),
      )}
      {layout.open && (
        <>
          {layout.failing.map((r) => (
            <div
              key={r.row.mechanicId}
              className={cn("absolute inset-x-0", ROW_MOTION, ENTER_FADE)}
              style={{ ...atY(r.top), height: H_MECH_ROW }}
            >
              <Clusters row={r.row} scale={scale} top={4} height={6} />
              {r.badges.map((m) => (
                <BadgeButton key={m.id} m={m} scale={scale} actions={actions} />
              ))}
            </div>
          ))}
          {layout.dispel.map((r) => (
            <div
              key={r.row.mechanicId}
              data-dispel-row={r.row.mechanicId}
              className={cn("absolute inset-x-0", ROW_MOTION, ENTER_FADE)}
              style={{ ...atY(r.top), height: r.height }}
            >
              {r.lines.map((l, i) => (
                <span
                  key={i}
                  title={l.text}
                  data-dispel-line=""
                  data-sub-row={l.row}
                  className={cn("pointer-events-auto absolute h-[3px] min-w-[2px] rounded-[1px] bg-info opacity-75", MARKER_MOTION)}
                  style={{
                    left: pct(scale, l.startMs),
                    width: `${spanPct(scale, l.startMs, l.endMs)}%`,
                    ...atY(DISPEL_PAD + l.row * DISPEL_PITCH),
                  }}
                />
              ))}
            </div>
          ))}
          {layout.clean && (
            <span
              data-clean-line=""
              className={cn("absolute left-2 truncate text-xs leading-6 text-mut", ROW_MOTION, ENTER_FADE)}
              style={{ ...atY(layout.clean.top), height: H_MECH_LINE, maxWidth: "calc(100% - 16px)" }}
            >
              {layout.clean.names.join(", ")}
            </span>
          )}
          {layout.sources && (
            <>
              <span
                className={cn("absolute left-2 truncate text-xs leading-6 text-mut", ROW_MOTION, ENTER_FADE)}
                style={{ ...atY(layout.sources.top), height: H_MECH_LINE }}
              >
                Unavoidable damage: no failures, but they explain spikes in damage taken
              </span>
              {layout.sourcesOpen &&
                layout.sources.rows.map((s) => (
                  <div
                    key={s.row.mechanicId}
                    data-source-row={s.row.mechanicId}
                    className={cn("absolute inset-x-0", ROW_MOTION, ENTER_FADE)}
                    style={{ ...atY(s.top), height: H_MECH_SOURCE }}
                  >
                    <Clusters row={s.row} scale={scale} top={6} height={8} />
                  </div>
                ))}
            </>
          )}
        </>
      )}
    </>
  );
});

/** Every mechanic's hits as a muted density strip along the bottom of the channel's first row. */
function ActivityStrip({ layout, scale }: { layout: MechanicsLayout; scale: TimeScale }) {
  const { binMs, counts, peak } = layout.activity;
  if (!peak) return null;
  return (
    <div aria-hidden data-activity="" className="absolute inset-x-0" style={{ top: 0, height: H_MECH_STRIP }}>
      {counts.map((n, i) =>
        n > 0 ? (
          <span
            key={i}
            className="absolute bg-mut opacity-50"
            style={{
              left: pct(scale, i * binMs),
              width: `${spanPct(scale, i * binMs, (i + 1) * binMs)}%`,
              bottom: 5,
              height: Math.max(2, Math.round((n / peak) * ACTIVITY_BAR)),
            }}
          />
        ) : null,
      )}
    </div>
  );
}

/** A mechanic's clusters, drawn muted over their spans. */
function Clusters({ row, scale, top, height }: { row: MechanicRow; scale: TimeScale; top: number; height: number }) {
  return (
    <>
      {row.marks.map((m) => (
        <span
          key={m.id}
          aria-hidden
          data-cluster={m.clusterN}
          className="absolute min-w-[2px] rounded-sm bg-line"
          style={{ top, height, left: pct(scale, m.tMs), width: `${spanPct(scale, m.tMs, m.endMs)}%` }}
        />
      ))}
    </>
  );
}

/** A failing cluster on the folded strip: a red tick, taller the more players failed, in a wider hit area. */
const TickButton = memo(function TickButton({
  m,
  scale,
  actions,
}: {
  m: MechanicMark;
  scale: TimeScale;
  actions: MarkerActions;
}) {
  const { selected, button } = useMarkerButton(m, actions, "mechanic");
  const h = tickHeight(m);
  return (
    <button
      {...button}
      data-tick-height={h}
      className={cn(
        "pointer-events-auto absolute flex w-[9px] -translate-x-1/2 items-end justify-center border-0 bg-transparent p-0",
        FOCUS_RING,
      )}
      style={{ left: pct(scale, m.tMs), bottom: H_MECH_STRIP - 18, height: TICK_HIT }}
    >
      <span className={cn("block w-[3px] rounded-[1px] bg-bad", selected && RING)} style={{ height: h }} />
    </button>
  );
});

/** The tick button's height: the tallest tick, so every tick's button lines up on the strip. */
const TICK_HIT = 14;

/** A failing cluster on its mechanic's row: a red badge with the count (a failure outside clusters is outlined). */
const BadgeButton = memo(function BadgeButton({
  m,
  scale,
  actions,
}: {
  m: MechanicMark;
  scale: TimeScale;
  actions: MarkerActions;
}) {
  const { selected, button } = useMarkerButton(m, actions, "mechanic");
  return (
    <button
      {...button}
      data-badge={m.failures}
      data-loose={m.loose ? "" : undefined}
      className={cn(
        "pointer-events-auto absolute bottom-[3px] h-3.5 min-w-3.5 -translate-x-1/2 rounded-sm px-[3px]",
        "font-mono text-[10px] leading-3.5 font-semibold",
        m.loose ? "border border-bad bg-badt text-bad" : "border-0 bg-bad text-s1",
        FOCUS_RING,
        selected && RING,
      )}
      style={{ left: pct(scale, m.tMs) }}
    >
      {m.failures}
    </button>
  );
});

// ---------------------------------------------------------------------------
// The labels
// ---------------------------------------------------------------------------

const TOGGLE = "cursor-pointer self-start border-0 bg-transparent p-0 text-[11px] text-info hover:underline " + FOCUS_RING;

export function MechanicsLabel({
  view,
  mechanics,
}: {
  view: MechanicsView;
  mechanics?: (id: string) => MechanicFacts;
}) {
  const { layout, setOpen, setSourcesOpen } = view;
  return (
    <>
      <span className="flex shrink-0 flex-col justify-center text-xs" style={{ height: H_MECH_STRIP }}>
        <span className="truncate">
          <span className="font-medium text-ink">Mechanics</span>{" "}
          {layout.failures > 0 && (
            <span data-failure-total={layout.failures} className="font-mono text-[11px] text-bad">
              {plural(layout.failures, "failure")}
            </span>
          )}
        </span>
        <button
          type="button"
          aria-expanded={layout.open}
          data-testid="mechanics-toggle"
          onClick={() => setOpen(!layout.open)}
          className={TOGGLE}
        >
          {layout.open ? "Collapse" : "Show each mechanic"}
        </button>
      </span>
      {layout.open && (
        <>
          {layout.failing.map((r) => (
            <MechanicLabel
              key={r.row.mechanicId}
              row={r.row}
              facts={r.facts ?? mechanics?.(r.row.mechanicId)}
              height={H_MECH_ROW}
              failures={r.row.failures}
              sub={r.most}
            />
          ))}
          {layout.dispel.map((r) => (
            <MechanicLabel
              key={r.row.mechanicId}
              row={r.row}
              facts={r.facts}
              height={r.height}
              sub={dispelText(r)}
              testId="dispel"
            />
          ))}
          {layout.clean && (
            <span
              data-clean-count={layout.clean.names.length}
              title={layout.clean.names.join(", ")}
              className="flex shrink-0 items-center truncate pl-3 text-xs text-ok"
              style={{ height: H_MECH_LINE }}
            >
              {layout.clean.names.length} with no failures
            </span>
          )}
          {layout.sources && (
            <>
              <span className="flex shrink-0 items-center pl-3" style={{ height: H_MECH_LINE }}>
                <button
                  type="button"
                  aria-expanded={layout.sourcesOpen}
                  data-testid="damage-sources-toggle"
                  onClick={() => setSourcesOpen(!layout.sourcesOpen)}
                  className={TOGGLE}
                >
                  {layout.sourcesOpen ? "Hide damage sources" : `Show ${plural(layout.sources.rows.length, "damage source")}`}
                </button>
              </span>
              {layout.sourcesOpen &&
                layout.sources.rows.map((s) => (
                  <MechanicLabel
                    key={s.row.mechanicId}
                    row={s.row}
                    facts={s.facts}
                    height={H_MECH_SOURCE}
                    count={<span className="text-[11px] text-mut">{plural(s.hits, "hit")}</span>}
                    muted
                    indent
                  />
                ))}
            </>
          )}
        </>
      )}
    </>
  );
}

/**
 * A mechanic's row label: its icon and its name (KhadBot's compact tooltip when there is more to say) on the first
 * line, and the second line for its numbers. A failing mechanic's second line is its failures: the markers' badge with
 * the count, then who failed most. A one-line row (a damage source) puts its count beside the name.
 */
function MechanicLabel({
  row,
  facts,
  height,
  count,
  failures,
  sub,
  muted,
  indent,
  testId,
}: {
  row: MechanicRow;
  facts: MechanicFacts | undefined;
  height: number;
  count?: React.ReactNode;
  /** The failure count, as a badge leading the second line. */
  failures?: number;
  sub?: string;
  muted?: boolean;
  indent?: boolean;
  testId?: string;
}) {
  const tip = !!facts && hasMechanicTip(facts);
  const display = facts?.name ?? row.name;
  const name = (
    <span
      tabIndex={tip ? 0 : undefined}
      className={cn(
        "min-w-0 truncate",
        muted ? "text-mut" : "font-medium text-ink",
        tip && "cursor-help underline decoration-mut decoration-dotted underline-offset-2",
      )}
      title={tip ? undefined : display}
    >
      {display}
    </span>
  );
  return (
    <span
      className={cn("flex min-w-0 shrink-0 items-center gap-1.5 text-xs", indent ? "pl-6" : "pl-3")}
      style={{ height }}
      data-lane-label={row.mechanicId}
      data-label-kind={testId}
    >
      {facts ? (
        <MechanicIcon facts={facts} className={muted ? "opacity-60" : ""} />
      ) : (
        <IconFallback size={16} className={muted ? "opacity-60" : ""} />
      )}
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="flex min-w-0 items-baseline gap-1.5">
          {tip ? (
            <MechanicTooltip facts={{ ...facts, name: display }} side="right">
              {name}
            </MechanicTooltip>
          ) : (
            name
          )}
          {count ? <span className="shrink-0">{count}</span> : null}
        </span>
        {failures ? (
          <span className="flex min-w-0 items-center gap-1.5 text-[11px] text-mut">
            <FailureBadge count={failures} />
            {sub ? (
              <span className="truncate" title={sub} data-sub={sub}>
                {sub}
              </span>
            ) : null}
          </span>
        ) : sub ? (
          <span className="truncate text-[11px] text-mut" title={sub} data-sub={sub}>
            {sub}
          </span>
        ) : null}
      </span>
    </span>
  );
}

/** A label's failure count, drawn as the markers' badge (MechanicButton) and named "n failures" for screen readers. */
function FailureBadge({ count }: { count: number }) {
  const text = plural(count, "failure");
  return (
    <span
      role="img"
      aria-label={text}
      title={text}
      data-failure-count={count}
      className="h-3.5 min-w-3.5 shrink-0 rounded-sm bg-bad px-[3px] text-center font-mono text-[10px] leading-3.5 font-semibold text-s1"
    >
      {count}
    </span>
  );
}
