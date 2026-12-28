// apps/web/src/components/replay/raid-frames.tsx
//
// The replay's Raid tab: one frame per player at the playhead, styled after the game's default raid frames. A frame
// is the player's health filled in their class colour, their name, "Dead" once dead, the game's shield or cross icon
// for a tank or a healer (their spec's role, from the positions route, as on the floor; damage dealers get none), and
// their encounter debuffs at the
// playhead (debuffs.ts): the newest three with stacks and time left, then "+n". The time left is counted from the
// debuff's normal length, never from its logged end, which would give a dispel away; without a length there is none. Only encounter debuffs are ever
// shown; a player's buffs and other debuffs never are (the route doesn't send them). A debuff's icon comes from
// `GET /v1/art/spells`, its two-letter stand-in without one.
//
// Tooltips: a frame's debuff icon sits inside the frame's button, where a link can't go, so it gets KhadBot's own
// tooltip on hover (the mechanic's name, stacks, time left, description and failure rule); the frame's accessible name
// already says the same for keyboard and screen reader users. The followed card and the key name each debuff's spell
// with `AbilityName`, a Wowhead link with the spell's tooltip.
//
// The log carries no raid groups, so the frames run in role order (tanks, healers, then the rest), by name, as many to
// a row as fit. Clicking a frame follows that player (`?follow`); a card under the frames
// lists the followed player's encounter debuffs, and a key under it names every encounter debuff the pull has and
// says that player auras are hidden. Every frame's accessible name gives the name, role (in words), health and
// debuffs. Pointing at a frame, or focusing it, links it to the player's marker on the floor (`link`, link.ts), and the
// frame of the player pointed at on the floor is highlighted.
// Reads the playhead four times a second (`usePlayhead(250)`), and at a death's own moment, so a playhead paused on one
// shows it. A frame re-renders only when what it shows changes, the player pointed at included.

"use client";

import { memo, useMemo, type ComponentProps, type ReactElement } from "react";

import { AbilityName } from "@/components/shared/ability-name";
import { useSpellIconUrls, useImageFailed } from "@/components/shared/boss-art";
import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { classTextClass } from "@/lib/classes";
import { formatClock } from "@/lib/format";
import { usePlayhead, usePlayheadSlice } from "@/lib/playhead";
import { cn } from "@/lib/utils";

import {
  debuffAbbr,
  debuffKey,
  debuffsAt,
  debuffsByActor,
  formatLeft,
  frameDebuffs,
  timeLeft,
  type ActiveDebuff,
} from "./debuffs";
import { useIsLinked, type LinkStore } from "./link";
import { healthAt, lastDeathMs, playerAt, roleName, roleShape, type PullPositionsData, type RoleShape, type Unit } from "./tracks";

const CLASS_FILL: Record<string, string> = {
  DeathKnight: "bg-cls-deathknight",
  DemonHunter: "bg-cls-demonhunter",
  Druid: "bg-cls-druid",
  Evoker: "bg-cls-evoker",
  Hunter: "bg-cls-hunter",
  Mage: "bg-cls-mage",
  Monk: "bg-cls-monk",
  Paladin: "bg-cls-paladin",
  Priest: "bg-cls-priest",
  Rogue: "bg-cls-rogue",
  Shaman: "bg-cls-shaman",
  Warlock: "bg-cls-warlock",
  Warrior: "bg-cls-warrior",
};

const ROLE_ORDER = { tank: 0, healer: 1, damage: 2 } as const;
/** Text over the class fill: white on a dark pill, so it reads on every class colour in both themes. */
const ON_FILL = "rounded-[2px] bg-art-track text-on-art";

export interface RaidFramesProps {
  positions: Pick<PullPositionsData, "debuffs">;
  players: readonly Unit[];
  followKey: string | null;
  onFollow: (unit: Unit) => void;
  /** A mechanic's display name. */
  mechanicName: (id: string) => string;
  /** What the encounter's names lookup says about a mechanic, for the icons' tooltips; the name alone without it. */
  mechanicFacts?: (id: string) => MechanicFacts;
  /** The mechanic an ability belongs to in the encounter's names lookup; null while the lookup is unknown or empty. */
  mechanicOfAbility: ((abilityId: number) => string | null) | null;
  /** A debuff's normal length, ms; null when it isn't known, and the frames then show no time left. */
  lengthMs: (abilityId: number) => number | null;
  /** The player pointed at on the floor or here, whose frame is highlighted; a pointed or focused frame sets it. */
  link: LinkStore;
}

/** "DeathKnight" -> "Death Knight". */
export function className(name: string | null): string | null {
  return name ? name.replace(/([a-z])([A-Z])/g, "$1 $2") : null;
}

/** The frames' order: tanks, healers, the rest, then by name. */
export function frameOrder(players: readonly Unit[]): Unit[] {
  const rank = (u: Unit) => (u.role ? ROLE_ORDER[u.role] : 3);
  return [...players].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
}

/** What is known of a debuff beside its name: "2 stacks", "12.4 s left", both or neither. */
function debuffFacts(d: ActiveDebuff): string[] {
  return [d.stacks > 1 ? `${d.stacks} stacks` : null, formatLeft(d.leftMs)].filter((x) => x !== null);
}

/** One debuff in words: "Curse, 2 stacks, 12.4 s left". */
export function debuffWords(d: ActiveDebuff, name: string): string {
  return [name, ...debuffFacts(d)].join(", ");
}

/** A frame's accessible name: name, role, health or "dead", then its debuffs. */
export function frameLabel(
  unit: Pick<Unit, "name" | "role">,
  state: { seen: boolean; dead: boolean; health: number | null },
  debuffs: readonly ActiveDebuff[],
  mechanicName: (id: string) => string,
): string {
  const parts = [unit.name];
  const role = roleName(unit.role);
  if (role) parts.push(role);
  if (state.dead) parts.push("dead");
  else if (!state.seen) parts.push("not seen yet");
  else parts.push(state.health === null ? "health unknown" : `${Math.round(state.health)}% health`);
  if (!state.dead) {
    parts.push(
      debuffs.length
        ? debuffs.map((d) => debuffWords(d, mechanicName(d.mechanicId))).join("; ")
        : "no encounter debuffs",
    );
  }
  return parts.join(", ");
}

/** The facts a tooltip shows when the lookup has nothing more than the name. */
function nameOnly(id: string, name: string): MechanicFacts {
  return { id, name, description: null, failureSummary: null, abilityIds: [], iconAbilityId: null, kind: null, severity: null };
}

/** Memoized: the replay around it renders for things that change nothing here. */
export const RaidFrames = memo(function RaidFrames({
  positions,
  players,
  followKey,
  onFollow,
  mechanicName,
  mechanicFacts,
  mechanicOfAbility,
  lengthMs,
  link,
}: RaidFramesProps) {
  const factsOf = useMemo(
    () => mechanicFacts ?? ((id: string) => nameOnly(id, mechanicName(id))),
    [mechanicFacts, mechanicName],
  );
  const step = usePlayhead(250) ?? 0;
  const died = usePlayheadSlice((at) => lastDeathMs(players, at ?? 0));
  const ms = Math.max(step, died);
  const byActor = useMemo(() => debuffsByActor(positions), [positions]);
  const ordered = useMemo(() => frameOrder(players), [players]);
  const key = useMemo(() => debuffKey(positions, mechanicOfAbility), [positions, mechanicOfAbility]);
  const frames = ordered.map((u) => {
    const at = playerAt(u, ms);
    const dead = at?.dead ?? false;
    const health = dead ? 0 : healthAt(u, ms);
    const active = debuffsAt(byActor.get(u.actorId) ?? [], ms, { dead, mechanicOfAbility }).map((d) => ({
      ...d,
      leftMs: timeLeft(d, ms, lengthMs(d.abilityId)),
    }));
    return { unit: u, seen: at !== null, dead, health, active };
  });
  const followed = frames.find((f) => f.unit.key === followKey) ?? null;
  return (
    <div className="flex flex-col pb-3" data-testid="raid-frames">
      <p className="m-0 px-3 pt-2.5 pb-2 text-xs text-mut">
        Raid frames at {formatClock(ms)}. Click a frame to follow that player.
      </p>
      <ul
        aria-label="Raid frames"
        data-testid="replay-roster"
        className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(104px,1fr))] gap-1 px-3 pb-1"
      >
        {frames.map((f) => (
          <li key={f.unit.key} className="min-w-0">
            <Frame
              {...f}
              on={followKey === f.unit.key}
              onFollow={onFollow}
              link={link}
              mechanicName={mechanicName}
              factsOf={factsOf}
            />
          </li>
        ))}
      </ul>
      {followed && <FollowedCard {...followed} ms={ms} mechanicName={mechanicName} />}
      <div className="mx-3 mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-mut" data-testid="debuff-key">
        {key.map((k) => (
          <AbilityName key={k.mechanicId} spellId={k.abilityId} name={mechanicName(k.mechanicId)} />
        ))}
        <span className="basis-full">
          {key.length ? "" : "No encounter debuffs on this pull. "}
          Encounter debuffs only. Player buffs and other debuffs are hidden in this view.
        </span>
      </div>
    </div>
  );
});

interface FrameProps {
  unit: Unit;
  seen: boolean;
  dead: boolean;
  health: number | null;
  active: ActiveDebuff[];
  on: boolean;
  onFollow: (unit: Unit) => void;
  link: LinkStore;
  mechanicName: (id: string) => string;
  factsOf: (id: string) => MechanicFacts;
}

/** Whether two readings of a player's debuffs draw the same: each reading is a new array. */
function sameDebuffs(a: readonly ActiveDebuff[], b: readonly ActiveDebuff[]): boolean {
  return (
    a.length === b.length &&
    a.every((d, i) => {
      const e = b[i]!;
      return (
        d.abilityId === e.abilityId &&
        d.mechanicId === e.mechanicId &&
        d.startMs === e.startMs &&
        d.stacks === e.stacks &&
        formatLeft(d.leftMs) === formatLeft(e.leftMs)
      );
    })
  );
}

function sameFrame(a: FrameProps, b: FrameProps): boolean {
  return (Object.keys(b) as (keyof FrameProps)[]).every((k) =>
    k === "active" ? sameDebuffs(a.active, b.active) : Object.is(a[k], b[k]),
  );
}

const Frame = memo(function Frame({ unit, seen, dead, health, active, on, onFollow, link, mechanicName, factsOf }: FrameProps) {
  const linked = useIsLinked(link, unit.key);
  const shape = roleShape(unit.role);
  const { shown, more } = frameDebuffs(active);
  const fill = dead || !seen ? 0 : Math.max(0, Math.min(100, health ?? 100));
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={() => onFollow(unit)}
      onPointerEnter={() => link.set(unit.key)}
      onPointerLeave={() => link.set(null)}
      onFocus={() => link.set(unit.key)}
      onBlur={() => link.set(null)}
      data-actor={unit.actorId}
      data-linked={linked || undefined}
      data-dead={dead || undefined}
      data-debuffs={active.length}
      className={cn(
        "relative block h-[50px] w-full cursor-pointer overflow-hidden rounded-[2px] border border-line bg-s3 text-left",
        on && "outline-2 outline-offset-1 outline-acc",
        linked && !on && "outline-2 outline-offset-1 outline-info",
      )}
    >
      {/* The accessible name, in words; what's drawn below is hidden from assistive tech. */}
      <span className="sr-only" data-frame-label>
        {frameLabel(unit, { seen, dead, health }, active, mechanicName)}
      </span>
      <span
        aria-hidden
        className={cn("absolute inset-y-0 left-0", CLASS_FILL[unit.className ?? ""] ?? "bg-mut", !seen && "opacity-40")}
        style={{ width: `${fill}%` }}
      />
      <span aria-hidden className="absolute top-1 right-1 left-1 flex">
        <span className={cn("max-w-full truncate px-1 text-xs leading-4 font-semibold", ON_FILL)}>{unit.name}</span>
      </span>
      {dead && (
        <span aria-hidden className="absolute top-[24px] left-1.5 text-[11px] font-medium text-mut">
          Dead
        </span>
      )}
      {shape !== "dot" && (
        <span aria-hidden className={cn("absolute bottom-1 left-1 inline-flex p-[2px]", ON_FILL)} data-role-icon={shape}>
          <RoleIcon shape={shape} />
        </span>
      )}
      {shown.length > 0 && (
        <span aria-hidden className="absolute right-[3px] bottom-[3px] flex gap-0.5">
          {shown.map((d, i) => (
            <DebuffTip key={`${d.abilityId}:${d.startMs}:${i}`} debuff={d} facts={factsOf(d.mechanicId)}>
              <DebuffIcon abilityId={d.abilityId} name={mechanicName(d.mechanicId)} stacks={d.stacks} />
            </DebuffTip>
          ))}
          {more > 0 && <span className={cn("self-end px-0.5 font-mono text-[9px] leading-3", ON_FILL)}>+{more}</span>}
        </span>
      )}
    </button>
  );
}, sameFrame);

function FollowedCard({
  unit,
  dead,
  seen,
  health,
  active,
  ms,
  mechanicName,
}: {
  unit: Unit;
  dead: boolean;
  seen: boolean;
  health: number | null;
  active: ActiveDebuff[];
  ms: number;
  mechanicName: (id: string) => string;
}) {
  const meta = [className(unit.className), roleName(unit.role)].filter(Boolean).join(" · ");
  return (
    <section
      aria-label={`${unit.name}'s encounter debuffs`}
      className="mx-3 mt-3 flex flex-col gap-1.5 rounded-sm border border-line bg-s2 px-3 py-2.5"
      data-testid="followed-card"
    >
      <div className="flex items-baseline gap-2">
        <span className={cn("font-semibold", classTextClass(unit.className))}>{unit.name}</span>
        {meta && <span className="text-xs text-mut">{meta}</span>}
        <span className="ml-auto font-mono text-xs">
          {dead ? "Dead" : !seen ? "Not seen yet" : health === null ? "—" : `${Math.round(health)}%`}
        </span>
      </div>
      {active.length === 0 ? (
        <span className="text-xs text-mut">
          {dead ? "Dead: no debuffs" : `No encounter debuffs at ${formatClock(ms)}`}
        </span>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {active.map((d, i) => (
            <li key={`${d.abilityId}:${d.startMs}:${i}`} className="flex items-center gap-2 text-[13px]">
              <AbilityName spellId={d.abilityId} name={mechanicName(d.mechanicId)} />
              <span className="ml-auto font-mono text-xs text-mut">{debuffFacts(d).join(" · ")}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** A frame icon's hover tooltip: the mechanic, its stacks and time left, then what the names lookup says about it. */
function DebuffTip({ debuff, facts, children }: { debuff: ActiveDebuff; facts: MechanicFacts; children: ReactElement }) {
  const known = debuffFacts(debuff).join(" · ");
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent className="w-72">
        <span className="flex flex-col gap-0.5" data-debuff-tip={debuff.abilityId}>
          <b className="font-semibold">{facts.name}</b>
          {known ? <span>{known}</span> : null}
          {facts.description ? <span>{facts.description}</span> : null}
          {facts.failureSummary ? <span className="opacity-80">{facts.failureSummary}</span> : null}
        </span>
      </TooltipContent>
    </Tooltip>
  );
}

/** A debuff's 17 px icon, or its two letters on the neutral square without one, with its stack count when over 1. */
function DebuffIcon({
  abilityId,
  name,
  stacks = 1,
  ...rest
}: { abilityId: number; name: string; stacks?: number } & ComponentProps<"span">) {
  const icons = useSpellIconUrls();
  const src = icons?.[String(abilityId)];
  const [failed, onError] = useImageFailed(src);
  const drawn = !!src && !failed;
  return (
    <span
      {...rest}
      data-icon-ability-id={abilityId}
      data-art={drawn ? "image" : "fallback"}
      className="relative inline-flex size-[17px] shrink-0 items-center justify-center overflow-visible rounded-[2px] border border-line bg-bg font-mono text-[8.5px] leading-none font-semibold text-ink"
    >
      {drawn ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" width={15} height={15} onError={onError} className="block size-[15px]" />
      ) : (
        debuffAbbr(name)
      )}
      {stacks > 1 && (
        <b className={cn("absolute -right-1 -bottom-1 px-px font-mono text-[9px] leading-[10px] font-bold", ON_FILL)}>{stacks}</b>
      )}
    </span>
  );
}

/** The game's role icons, as on the floor (draw.ts): a tank's shield and a healer's cross, 10 px, in the text colour. */
export function RoleIcon({ shape, size = 10 }: { shape: Exclude<RoleShape, "dot">; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden className="block fill-current">
      {shape === "shield" ? (
        <path d="M1 0h14v7c0 3.5-3.5 6.5-7 9C4.5 13.5 1 10.5 1 7z" />
      ) : (
        <path d="M5.25 0h5.5v5.25H16v5.5h-5.25V16h-5.5v-5.25H0v-5.5h5.25z" />
      )}
    </svg>
  );
}
