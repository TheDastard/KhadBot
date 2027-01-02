// apps/web/src/components/timeline/rows/channel-casts.tsx
//
// The cast channels and the personal rows.
//
// - Cast lanes (raid defensives, externals and battle rez, raid buffs & Power Infusion, utility): each cast its spell's
//   icon with a tail as long as the effect lasted and the caster (`→ recipient` on another player), packed into at
//   most four rows (marker-packing.ts); a raid-wide buff (Bloodlust and its kin) is a labelled band over its span. Casts the
//   rows can't hold are not drawn: the label says "+N more · zoom in" and the marker list names them. A cast's row is a
//   translateY (motion.ts), so a repack slides it to its new row.
// - Offensives: a density strip (how many are active in each slice), or with the "Offensives per player" toggle one
//   row per caster.
// - Personals: one row per player shown (the selected death's player, or everyone with the toggle), below the
//   channels, in a layer of their own so showing them moves nothing above; each row is a box that slides when the
//   channels above grow or shrink and fades in when shown.

"use client";

import { memo } from "react";

import { PlayerName } from "@/components/shared/player-name";
import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";

import { CAST_PAD, H_CAST_ROW, H_PLAYER_ROW, H_STRIP, STRIP_BAR } from "./channel-layout";
import { CastButton, FOCUS_RING, RING, packedText, pct, spanPct, useMarkerButton, type MarkerProps } from "./marker-button";
import type { MarkerActions } from "../marker-store";
import { bandText } from "../marker-packing";
import type { CastLane, CooldownMark, OffensiveDensity, TimelineModel } from "../markers";
import { ENTER_FADE, MARKER_MOTION, ROW_MOTION, atY } from "../motion";
import type { TimeScale } from "../scale";

type Icons = Record<string, string> | undefined;

/** A cast lane's casts in their rows; a cast past the last row (row -1) isn't drawn. */
export const CastLaneMarkers = memo(function CastLaneMarkers({
  lane,
  scale,
  actions,
  icons,
}: {
  lane: CastLane;
  scale: TimeScale;
  actions: MarkerActions;
  /** Cooldown spell icon URLs by spell ID (`GET /v1/art/spells`); undefined until read. */
  icons: Icons;
}) {
  return (
    <>
      {lane.marks.map((m) => {
        if (m.row < 0) return null;
        const top = CAST_PAD + m.row * H_CAST_ROW + 1;
        if (m.group === "band") return <BandButton key={m.id} m={m} top={top + 1} scale={scale} actions={actions} />;
        return (
          <CastButton
            key={m.id}
            m={m}
            top={top}
            scale={scale}
            actions={actions}
            icon={icons?.[String(m.spellId)]}
            text={packedText(m)}
          />
        );
      })}
    </>
  );
});

/** "+3 more · zoom in": the casts a lane's rows can't hold at this zoom; `fixed`: on a chart that has none. */
export function moreText(hidden: number, fixed = false): string | null {
  return hidden > 0 ? `+${hidden} more ${fixed ? "in the timeline" : "· zoom in"}` : null;
}

/** A raid buff's button: the spell's name over the band's span (and, for a partial lust, how many it reached). */
const BandButton = memo(function BandButton({ m, top, scale, actions }: MarkerProps<CooldownMark>) {
  const { selected, button } = useMarkerButton(m, actions, "cooldown");
  return (
    <button
      {...button}
      data-group="band"
      data-row={m.row}
      data-text={bandText(m)}
      className={cn(
        "pointer-events-auto absolute flex h-4 items-center overflow-visible whitespace-nowrap rounded-sm border-0 bg-acc/15 px-1.5 py-0",
        MARKER_MOTION,
        "text-[11px] font-semibold text-acc after:content-[attr(data-text)]",
        FOCUS_RING,
        selected && RING,
      )}
      style={{ ...atY(top), left: pct(scale, m.tMs), minWidth: `max(8px, ${spanPct(scale, m.tMs, m.endMs)}%)` }}
    />
  );
});

/** The offensive casts: one row per caster, or the density strip. */
export const OffensiveMarkers = memo(function OffensiveMarkers({
  model,
  scale,
  actions,
  icons,
  byCaster,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
  icons: Icons;
  byCaster: boolean;
}) {
  if (!byCaster) return <OffensiveStrip density={model.density} scale={scale} />;
  return (
    <>
      {model.offensive.map((m) => (
        <CastButton
          key={m.id}
          m={m}
          top={m.row * H_PLAYER_ROW + 2}
          scale={scale}
          actions={actions}
          icon={icons?.[String(m.spellId)]}
        />
      ))}
    </>
  );
});

/** How many offensive cooldowns are active in each slice of the pull: one bar per slice, scaled to the peak. */
const OffensiveStrip = memo(function OffensiveStrip({ density, scale }: { density: OffensiveDensity; scale: TimeScale }) {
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
      className="absolute inset-x-0 top-0"
      style={{ height: H_STRIP }}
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

/** The offensive channel's label: the strip's name, or a player per row. */
export function OffensiveLabel({ model, code, byCaster }: { model: TimelineModel; code: string; byCaster: boolean }) {
  if (!byCaster)
    return (
      <span className="flex shrink-0 items-center text-xs text-mut" style={{ height: H_STRIP }}>
        Offensive, active at once
      </span>
    );
  return (
    <>
      {model.offensiveCasters.map((name) => (
        <span
          key={name}
          className="flex min-w-0 shrink-0 items-center gap-1 truncate text-xs"
          style={{ height: H_PLAYER_ROW }}
          data-offensive-row={name}
        >
          <PlayerName name={name} code={code} className="truncate" />
        </span>
      ))}
    </>
  );
}

/** The personal rows shown (the selected death's player, or everyone's), one row per player below the channels. */
export const PersonalLayer = memo(function PersonalLayer({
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
  icons: Icons;
}) {
  return (
    <>
      {players.map((player, i) => {
        const marks = model.personals.get(player) ?? [];
        // One box per player's row: it slides when the rows above grow or shrink, and fades in when shown.
        return (
          <div
            key={player}
            data-personal-box={player}
            className={cn("absolute inset-x-0", ROW_MOTION, ENTER_FADE)}
            style={{ ...atY(top + i * H_PLAYER_ROW), height: H_PLAYER_ROW }}
          >
            {marks.length ? (
              marks.map((m) => (
                <CastButton
                  key={m.id}
                  m={m}
                  top={2}
                  scale={scale}
                  actions={actions}
                  icon={icons?.[String(m.spellId)]}
                  text={packedText(m)}
                />
              ))
            ) : (
              <span data-personal-row={player} className="absolute top-[5px] left-1 text-[11px] text-mut">
                No personal cooldowns used
              </span>
            )}
          </div>
        );
      })}
    </>
  );
});

export function PersonalLabels({ players, code }: { players: readonly string[]; code: string }) {
  return (
    <>
      {players.map((name) => (
        <span
          key={name}
          className="flex min-w-0 shrink-0 items-center gap-1 truncate text-xs"
          style={{ height: H_PLAYER_ROW }}
          data-personal-label={name}
        >
          <PlayerName name={name} code={code} className="truncate" />
          <span className="shrink-0 text-mut">· personal</span>
        </span>
      ))}
    </>
  );
}
