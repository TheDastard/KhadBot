// apps/web/src/components/timeline/rows/channel-tanks.tsx
//
// The Tanks channel (tank-lanes.ts): per boss, a band spanning each stretch a player held it, named inside where it
// fits, and a tick for each taunt under it. A page about tanks adds a row of dots per swap mechanic, one past its limit
// red with its stacks, and a row of defensives per holder. A holder's bands, taunts and hits are in their class
// colour, as their name is; where two holders share a class, or one's isn't known, the colour is their place by
// swings instead. The names say who, so colour carries nothing alone.

"use client";

import { memo } from "react";

import { PlayerName } from "@/components/shared/player-name";
import { classToken } from "@/lib/classes";
import { usePlayers } from "@/lib/queries";
import { parseRef } from "@/lib/refs";
import { cn } from "@/lib/utils";

import { CastButton, FOCUS_RING, RING, pct, spanPct, useMarkerButton, type MarkerProps } from "./marker-button";
import type { MarkerActions } from "../marker-store";
import { TRACK_MIN_PX } from "../marker-packing";
import type { HitMark, HoldMark, TimelineModel } from "../markers";
import { MARKER_MOTION, atY } from "../motion";
import type { TimeScale } from "../scale";
import { H_TANK_BAND, H_TANK_ROW, H_TAUNTS, TANK_PAD } from "../tank-lanes";

const BAND = ["bg-acc/30", "bg-info/30", "bg-ok/25", "bg-s3"];
const SOLID = ["bg-acc", "bg-info", "bg-ok", "bg-mut"];
const tone = <T,>(of: readonly T[], i: number): T => of[Math.min(i, of.length - 1)]!;
/** The holder's class colour, where the channel uses them. */
type Coloured = { colour: string | undefined };
/** A name's drawn width per character, px. */
const CHAR_PX = 7;

/** Each holder's class colour; empty unless every holder's class is known and no two share one. */
function useHolderColours(model: TimelineModel): ReadonlyMap<string, string> {
  const holds = model.tanks.flatMap((r) => r.holds);
  const ref = holds.length ? parseRef(holds[0]!.ref) : null;
  const players = usePlayers(ref && ref.kind !== "plan" ? ref.report : undefined).data?.players;
  const names = [...new Set(holds.map((h) => h.player))];
  const classes = names.map((name) => players?.find((p) => p.name === name)?.class_name);
  if (classes.some((c) => !c) || new Set(classes).size !== names.length) return new Map();
  return new Map(names.map((name, i) => [name, `var(--${classToken(classes[i]!)})`]));
}

/** A band's tint of a class colour. */
const tint = (colour: string | undefined) => colour && `color-mix(in srgb, ${colour} 30%, transparent)`;

const HoldButton = memo(function HoldButton({ m, top, scale, actions, colour }: MarkerProps<HoldMark> & Coloured) {
  const { selected, button } = useMarkerButton(m, actions, "hold");
  const share = scale.durationMs > 0 ? (m.endMs - m.tMs) / scale.durationMs : 0;
  const room = share * TRACK_MIN_PX;
  const text = room >= m.player.length * CHAR_PX + 8 ? m.player : room >= 14 ? m.player.charAt(0) : "";
  return (
    <button
      {...button}
      data-player={m.player}
      className={cn(
        "pointer-events-auto absolute flex h-5 min-w-0.5 items-center overflow-hidden rounded-sm border-0 p-0 outline-none",
        "text-[11px] leading-5 text-ink",
        !colour && tone(BAND, m.tone),
        FOCUS_RING,
        selected && RING,
        MARKER_MOTION,
      )}
      style={{
        ...atY(top),
        left: pct(scale, m.tMs),
        width: `max(2px, calc(${spanPct(scale, m.tMs, m.endMs)}% - 1px))`,
        backgroundColor: tint(colour),
      }}
    >
      <span aria-hidden data-text={text} className="truncate pl-1 before:content-[attr(data-text)]" />
    </button>
  );
});

const HitButton = memo(function HitButton({ m, top, scale, actions, colour }: MarkerProps<HitMark> & Coloured) {
  const { selected, button } = useMarkerButton(m, actions, "hit");
  return (
    <button
      {...button}
      data-past={m.past || undefined}
      className={cn(
        "pointer-events-auto absolute flex -translate-x-1/2 items-center justify-center rounded-full border-0 p-0 outline-none",
        m.past ? "size-4 bg-bad font-mono text-[10px] font-semibold text-s1" : cn("size-2.5", !colour && tone(SOLID, m.tone)),
        FOCUS_RING,
        selected && RING,
        MARKER_MOTION,
      )}
      style={{ ...atY(top + (m.past ? 2 : 5)), left: pct(scale, m.tMs), backgroundColor: m.past ? undefined : colour }}
    >
      {m.past ? <span aria-hidden>{m.stacks}</span> : null}
    </button>
  );
});

export const TankMarkers = memo(function TankMarkers({
  model,
  scale,
  actions,
  icons,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
  icons: Record<string, string> | undefined;
}) {
  const boss = H_TANK_BAND + H_TAUNTS;
  const hitsTop = TANK_PAD + model.tanks.length * boss;
  const defensivesTop = hitsTop + model.tankHits.length * H_TANK_ROW;
  const colours = useHolderColours(model);
  return (
    <>
      {model.tanks.map((row, i) => (
        <div key={row.npcId} className="contents" data-tank-boss={row.npc}>
          {row.holds.map((m) => (
            <HoldButton
              key={m.id}
              m={m}
              top={TANK_PAD + i * boss + 2}
              scale={scale}
              actions={actions}
              colour={colours.get(m.player)}
            />
          ))}
          {row.taunts.map((t, k) => (
            <span
              key={k}
              aria-hidden
              data-taunt={t.player}
              className={cn(
                "absolute h-2 w-2 -translate-x-1/2 [clip-path:polygon(0_0,100%_0,50%_100%)]",
                !colours.get(t.player) && tone(SOLID, t.tone),
              )}
              style={{
                ...atY(TANK_PAD + i * boss + H_TANK_BAND + 2),
                left: pct(scale, t.tMs),
                backgroundColor: colours.get(t.player),
              }}
            />
          ))}
        </div>
      ))}
      {model.tankHits.map((row, i) =>
        row.marks.map((m) => (
          <HitButton
            key={m.id}
            m={m}
            top={hitsTop + i * H_TANK_ROW + 1}
            scale={scale}
            actions={actions}
            colour={colours.get(m.player)}
          />
        )),
      )}
      {model.tankDefensives.map((row, i) =>
        row.marks.map((m) => (
          <CastButton
            key={m.id}
            m={m}
            top={defensivesTop + i * H_TANK_ROW + 1}
            scale={scale}
            actions={actions}
            icon={icons?.[String(m.spellId)]}
          />
        )),
      )}
    </>
  );
});

function Label({ children, height, title }: { children: React.ReactNode; height: number; title?: string }) {
  return (
    <span title={title} className="flex min-w-0 shrink-0 items-center text-xs" style={{ height }}>
      <span className="truncate">{children}</span>
    </span>
  );
}

export function TankLabels({ model, code }: { model: TimelineModel; code: string }) {
  return (
    <div className="flex flex-col" style={{ paddingTop: TANK_PAD }}>
      {model.tanks.map((row) => (
        <div key={row.npcId} className="flex flex-col">
          <Label height={H_TANK_BAND} title={`Held ${row.npc}`}>
            <span className="font-medium">Held {row.npc}</span>
          </Label>
          <Label height={H_TAUNTS}>
            <span className="text-mut">Taunts</span>
          </Label>
        </div>
      ))}
      {model.tankHits.map((row) => (
        <Label key={row.mechanicId} height={H_TANK_ROW} title={row.name}>
          {row.name}
        </Label>
      ))}
      {model.tankDefensives.map((row) => (
        <Label key={row.player} height={H_TANK_ROW} title={`Defensives on ${row.player}`}>
          <PlayerName name={row.player} code={code} />
          <span className="sr-only"> defensives</span>
        </Label>
      ))}
    </div>
  );
}
