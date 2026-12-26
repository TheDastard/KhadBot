// apps/web/src/components/players/logic.ts
//
// The Players pages' pure logic, apart from React so Vitest can test it: each player's figures on the pull, the groups
// they are listed in, what a player has to work on and what each of their cooldown casts met. It puts together what the
// API served and judges nothing: which failures stand out, every verdict and every role is the API's.
//
// Nobody is ordered against a player in another role. A player whose role isn't known is in a group of their own, by
// name: that group may hold anyone, so ordering it by failures would set a tank against a healer.

import type { DeathData } from "@/components/deaths/queries";
import { VERDICT_MEANS } from "@/components/deaths/logic";
import { ordinal } from "@/components/pull/logic";
import type { PullMechanic, PullMechanicsData, Reading } from "@/components/mechanics/queries";
import type { DamageTakenData } from "@/components/throughput/queries";
import type { ApiGet } from "@khadbot/api-client";

export type TimelineData = ApiGet<"/v1/reports/{code}/pulls/{fight}/timeline">;
export type PullPlayer = PullMechanicsData["players"][number];
export type Role = PullPlayer["role"];
export type Reason = NonNullable<Reading["reason"]>;

const sum = (xs: readonly number[]) => xs.reduce((a, b) => a + b, 0);
export const plural = (n: number, noun: string, many = `${noun}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? noun : many}`;

// ---------------------------------------------------------------------------
// One player on the pull
// ---------------------------------------------------------------------------

/** One mechanic's failures charged to the player. `failed` is how many times it came up that they failed. */
export interface PlayerMechanic {
  mechanic: PullMechanic;
  failures: number;
  failed: number;
  chances: number | null;
  standOut: number;
  failedDamage: number;
  reasons: Reason[];
  /** Failures after the pull was decided, which no other number here holds. */
  afterWipe: number;
}

export interface PlayerFacts {
  player: PullPlayer;
  role: Role;
  /** In the mechanics list's own order; only those with a failure of theirs. */
  mechanics: PlayerMechanic[];
  failures: number;
  standOut: number;
  afterWipe: number;
  failedDamage: number;
  /** In time order; empty while the deaths aren't read. */
  deaths: DeathData[];
}

/** A player's role: the pull's own, else the one the timeline knows from a cooldown they cast. Never a guess. */
export function roleOf(player: PullPlayer, cooldowns: TimelineData["cooldowns"] = []): Role {
  return player.role ?? cooldowns.find((c) => c.caster === player.name && c.caster_role)?.caster_role ?? null;
}

function mechanicOf(m: PullMechanic, actorId: number): PlayerMechanic | null {
  const counted = m.players.find((p) => p.actor_id === actorId);
  const readings = m.occurrences.flatMap((o) => o.players.filter((p) => p.actor_id === actorId));
  const afterWipe = sum(readings.map((p) => p.failures_after_wipe));
  if (!counted && !afterWipe) return null;
  return {
    mechanic: m,
    failures: counted?.failures ?? 0,
    failed: counted?.occurrences ?? 0,
    chances: counted?.chances ?? null,
    standOut: counted?.stand_out ?? 0,
    failedDamage: counted?.failed_damage ?? 0,
    reasons: [...new Set(readings.flatMap((p) => (p.reason && p.failures ? [p.reason] : [])))],
    afterWipe,
  };
}

export function playerFacts(
  mechanics: PullMechanicsData,
  deaths: readonly DeathData[],
  cooldowns: TimelineData["cooldowns"] = [],
): PlayerFacts[] {
  return mechanics.players.map((player) => {
    const own = mechanics.mechanics.flatMap((m) => mechanicOf(m, player.actor_id) ?? []);
    return {
      player,
      role: roleOf(player, cooldowns),
      mechanics: own,
      failures: sum(own.map((m) => m.failures)),
      standOut: sum(own.map((m) => m.standOut)),
      afterWipe: sum(own.map((m) => m.afterWipe)),
      failedDamage: sum(own.map((m) => m.failedDamage)),
      deaths: deaths.filter((d) => d.player.actor_id === player.actor_id).sort((a, b) => a.t_ms - b.t_ms),
    };
  });
}

/** A death judged at all: one after the pull was decided has no verdict. */
export const judgedDeath = (p: PlayerFacts) => p.deaths.find((d) => d.verdict !== null) ?? null;

// ---------------------------------------------------------------------------
// The list
// ---------------------------------------------------------------------------

export interface PlayerGroup {
  id: "tank" | "healer" | "damage" | "unknown";
  title: string;
  /** "tank" / "tanks": how the fold names its rows. */
  noun: [string, string];
  players: PlayerFacts[];
}

const GROUPS: readonly (Omit<PlayerGroup, "players"> & { role: Role })[] = [
  { id: "tank", role: "tank", title: "Tanks", noun: ["tank", "tanks"] },
  { id: "healer", role: "healer", title: "Healers", noun: ["healer", "healers"] },
  { id: "damage", role: "damage", title: "Damage", noun: ["damage dealer", "damage dealers"] },
  { id: "unknown", role: null, title: "Role not known", noun: ["player", "players"] },
];

const byName = (a: PlayerFacts, b: PlayerFacts) => a.player.name.localeCompare(b.player.name);

/** Most to work on first, within one role. */
const byWork = (a: PlayerFacts, b: PlayerFacts) =>
  b.standOut - a.standOut ||
  Number(judgedDeath(b) !== null) - Number(judgedDeath(a) !== null) ||
  b.failures - a.failures ||
  byName(a, b);

export function playerGroups(players: readonly PlayerFacts[]): PlayerGroup[] {
  return GROUPS.map(({ role, ...group }) => ({
    ...group,
    players: players.filter((p) => p.role === role).sort(role === null ? byName : byWork),
  })).filter((g) => g.players.length > 0);
}

/** Every player in the order the list shows them, for a page's previous and next. */
export const listOrder = (players: readonly PlayerFacts[]) => playerGroups(players).flatMap((g) => g.players);

/** How many rows of a group show before the rest are folded. */
export const ROWS = 7;

/**
 * A group's rows and those folded away. Only a group that is ordered by what there is to work on folds: folding one
 * that goes by name would hide players by their names. The focus player is never folded.
 */
export function foldRows(group: PlayerGroup, ranked: boolean, focus: number | null): [PlayerFacts[], PlayerFacts[]] {
  if (!ranked || group.id === "unknown" || group.players.length <= ROWS) return [group.players, []];
  const shown = (p: PlayerFacts, i: number) => i < ROWS || p.player.actor_id === focus;
  return [group.players.filter(shown), group.players.filter((p, i) => !shown(p, i))];
}

export interface Columns {
  /** Only a boss with an encounter file has failures. */
  failures: boolean;
  damage: boolean;
  death: boolean;
}

export function columnsOf(mechanics: PullMechanicsData, players: readonly PlayerFacts[]): Columns {
  const failures = mechanics.has_encounter_file;
  return {
    failures,
    damage: failures && players.some((p) => p.failedDamage > 0),
    death: players.some((p) => p.deaths.length > 0),
  };
}

/**
 * The pull's failures as Mechanics counts them (all of them, those that stand out, those under the limits, those after
 * the wipe), and how many of them are in no player's row, so the table below them can be added up.
 */
export function failureTotals(mechanics: PullMechanicsData, players: readonly PlayerFacts[]) {
  const { failures, stand_out: standOut, under, after_wipe: afterWipe } = mechanics.counts;
  return {
    failures,
    standOut,
    under,
    afterWipe,
    noOne: Math.max(0, failures - sum(players.map((p) => p.failures))),
    noOneStandOut: Math.max(0, standOut - sum(players.map((p) => p.standOut))),
  };
}

/** What is said of the failures that are in no player's row; "" where every failure is someone's. */
export function noOneWords({ failures, standOut, under, noOne, noOneStandOut }: ReturnType<typeof failureTotals>): string {
  if (noOne === 0) return "";
  const so = `so ${noOne === 1 ? "it is" : "they are"} in no player's row.`;
  const are = noOne === 1 ? "is" : "are";
  if (noOneStandOut > 0 && noOneStandOut < noOne)
    return `${noOne} of the ${failures} ${are} charged to no one, ${noOneStandOut} of them standing out, ${so}`;
  // All of one kind, so it is said of that kind's number.
  const [of, kind] =
    noOneStandOut > 0 ? [standOut, `that ${standOut === 1 ? "stands" : "stand"} out`] : [under, "under the limits"];
  const who = noOne < of ? `${noOne} of the ${of} ${kind}` : of === 1 ? `The one ${kind}` : `All ${of} ${kind}`;
  return `${who} ${are} charged to no one, ${so}`;
}

/**
 * The sentence the list opens with. `deathsKnown` false leaves the deaths out rather than saying nobody died. Deaths
 * count up to `cutoffMs`, the wipe's death cutoff, as the header counts them. Some just after it still have a verdict,
 * and a row each, so they are counted beside, "in the collapse" where the Deaths tab puts them there.
 */
export function listAnswer(
  mechanics: PullMechanicsData,
  players: readonly PlayerFacts[],
  deathsKnown: boolean,
  cutoffMs: number | null,
): string {
  const wipe = mechanics.outcome === "wipe" && cutoffMs !== null;
  const died = players.filter((p) => p.deaths.some((d) => !wipe || d.t_ms <= cutoffMs)).length;
  const later = players.flatMap((p) => {
    const d = judgedDeath(p);
    return d && wipe && !p.deaths.some((x) => x.t_ms <= cutoffMs) ? [d] : [];
  });
  const where = later.every((d) => d.group === "collapse") ? " in the collapse" : "";
  const just = later.length > 0 ? `, ${later.length}${died > 0 ? " more" : ""}${where} just after` : "";
  const who = died === 0 ? "Nobody" : plural(died, "player");
  const deaths = deathsKnown ? `${who} died${wipe ? " before the wipe was decided" : ""}${just}.` : "";
  if (!mechanics.has_encounter_file) return deaths || "This boss has no rules yet, so no failure is named.";
  const k = players.filter((p) => p.standOut > 0).length;
  const failures =
    k === 0
      ? "Nothing stands out in anyone's failures."
      : `${k} of ${plural(players.length, "player")} ${k === 1 ? "has" : "have"} failures that stand out.`;
  return [failures, deaths].filter(Boolean).join(" ");
}

// ---------------------------------------------------------------------------
// One player
// ---------------------------------------------------------------------------

/** "DemonHunter" -> "Demon Hunter". */
export const classWords = (name: string | null) => (name ? name.replace(/([a-z])([A-Z])/g, "$1 $2") : null);

export const ROLE_WORDS: Record<NonNullable<Role>, string> = { tank: "tank", healer: "healer", damage: "damage dealer" };

/** "Rogue, damage dealer". */
export function whoWords(p: PlayerFacts): string {
  const role = p.role ? ROLE_WORDS[p.role] : "role not known";
  const name = classWords(p.player.class_name);
  return name ? `${name}, ${role}` : role.charAt(0).toUpperCase() + role.slice(1);
}

/** "Failed 3 of 15 times", with the failures beside it where one time held more than one. */
export function failedWords(m: Pick<PlayerMechanic, "failed" | "chances" | "failures">): string {
  const of = m.chances === null ? plural(m.failed, "time") : `${m.failed} of ${plural(m.chances, "time")}`;
  return m.failures > m.failed ? `${of}, ${m.failures} failures` : of;
}

const REASON_WORDS: Record<Reason, string> = {
  killed: "It killed someone, or did much of the damage that did.",
  raid: "Many players failed it at the same moment.",
  job: "The mechanic went wrong again and again, whoever it fell on.",
  repeat: "They failed it again and again.",
};

const REASON_ORDER: readonly Reason[] = ["killed", "raid", "job", "repeat"];

export const reasonWords = (reasons: readonly Reason[]) =>
  REASON_ORDER.filter((r) => reasons.includes(r))
    .map((r) => REASON_WORDS[r])
    .join(" ");

/** The charge of this rule is who carried the debuff, which may not be who was to remove it. */
export const CARRIED_NOTE = "Whoever had it on them, not whoever was late to remove it.";

export type WorkItem =
  | { kind: "death"; key: string; death: DeathData; title: string; line: string }
  | { kind: "mechanic"; key: string; of: PlayerMechanic; title: string; line: string };

/** The most things a player is given to work on. */
export const WORK_SHOWN = 3;

/**
 * What a player has to work on: a death their own failure or unused defensive had a part in, then each mechanic with a
 * failure of theirs that stands out. A death to the raid's failure, or one the log can't settle, is not theirs to fix.
 */
export function workItems(p: PlayerFacts, clock: (ms: number) => string): WorkItem[] {
  const deaths: WorkItem[] = p.deaths.flatMap((d): WorkItem[] => {
    if (d.verdict !== "avoidable" && d.verdict !== "survivable") return [];
    const title =
      d.verdict === "avoidable"
        ? `Their death at ${clock(d.t_ms)} was avoidable`
        : `A defensive was ready when they died at ${clock(d.t_ms)}`;
    // The survivable title says it all, and "with a chance to use it" beside "Was there time? No" reads as a quarrel.
    const line = d.verdict === "avoidable" ? VERDICT_MEANS.avoidable : "";
    return [{ kind: "death", key: d.ref, death: d, title, line }];
  });
  const mechanics: WorkItem[] = p.mechanics
    .filter((m) => m.standOut > 0)
    .map((m) => ({
      kind: "mechanic",
      key: m.mechanic.mechanic_id,
      of: m,
      title: m.mechanic.name,
      line: [`Failed ${failedWords(m)}.`, reasonWords(m.reasons)].filter(Boolean).join(" "),
    }));
  return [...deaths, ...mechanics];
}

/** "once", "twice", "3 times". */
const times = (n: number) => (n === 1 ? "once" : n === 2 ? "twice" : `${n} times`);

export type Headline =
  | { kind: "nothing" }
  | { kind: "died"; death: DeathData; times: string }
  | { kind: "diedLate"; death: DeathData }
  | { kind: "failures"; words: string };

/** What a player's page opens with. */
export function headlineOf(p: PlayerFacts): Headline {
  const judged = p.deaths.filter((d) => d.verdict !== null);
  if (judged.length > 0) return { kind: "died", death: judged[0]!, times: judged.length > 1 ? times(judged.length) : "" };
  if (p.standOut > 0) {
    return { kind: "failures", words: p.standOut === 1 ? "has 1 failure that stands out" : `has ${p.standOut} failures that stand out` };
  }
  return p.deaths.length > 0 ? { kind: "diedLate", death: p.deaths[0]! } : { kind: "nothing" };
}

// ---------------------------------------------------------------------------
// Their cooldowns
// ---------------------------------------------------------------------------

export interface CooldownCast {
  tMs: number;
  ref: string;
  afterWipe: boolean;
  /** What it met, in words; null where nothing served can say. */
  met: string | null;
  /** The health a personal defensive was cast at, in percent; null where none is served. */
  health: number | null;
}

export interface Cooldown {
  spellId: number;
  spell: string;
  casts: CooldownCast[];
  /** Casts before the pull was decided, and after it. Only casts: a buff that procced is no use of the cooldown. */
  used: number;
  usedAfterWipe: number;
  /** Raid cooldowns have lanes on Throughput, which say the same of each cast. */
  raid: boolean;
}

/** What cooldown casts are set against. `damage` is the raid casts' own answer (`GET .../damage-taken`). */
export interface Met {
  damage: DamageTakenData | undefined;
  windowName: (id: string) => string;
  burnName: (id: string, name: string | null) => string;
}

type Cast = TimelineData["cooldowns"][number];

function metOf(c: Cast, timeline: TimelineData, { damage, windowName, burnName }: Met): string | null {
  const own = damage?.casts.find((x) => x.ref === c.ref);
  if (own) {
    const met = own.met.map((m) => m.text).join(", ");
    return met || own.note || null;
  }
  if (c.category === "offensive") {
    if (timeline.burns.length === 0) return null;
    const up = timeline.burns.filter((b) => b.offensives_used.some((u) => u.cast_ref === c.ref));
    if (up.length === 0) return "between burn windows";
    return `up for ${up.map((b) => `${burnName(b.burn_id, b.name)} #${b.occurrence}`).join(" and ")}`;
  }
  const onto = c.target === "external" && c.recipient ? `on ${c.recipient}` : "";
  // A raid cooldown's answer is the server's alone: without it, say nothing.
  if (c.target === "raid" || c.end_ms === null || timeline.windows.length === 0) return onto || null;
  const end = c.end_ms;
  const up = timeline.windows.filter((w) => w.t_ms >= c.t_ms && w.t_ms <= end);
  // With no window's hit under it, nothing is said: a personal is as often for damage no window names, a tank's above all.
  const said = up.length ? `up for ${up.map((w) => `${w.name ?? windowName(w.window_id)} #${w.occurrence}`).join(" and ")}` : "";
  return [onto, said].filter(Boolean).join(", ") || null;
}

/** A player's defensive and offensive casts by spell, in the order they first cast each. Utility is left out. */
export function cooldownsOf(name: string, timeline: TimelineData, met: Met): Cooldown[] {
  const spells = new Map<number, Cooldown>();
  const casts = timeline.cooldowns
    .filter((c) => c.caster === name && c.category !== "utility")
    .sort((a, b) => a.t_ms - b.t_ms);
  for (const c of casts) {
    const spell = spells.get(c.spell_id) ?? { spellId: c.spell_id, spell: c.spell, casts: [], used: 0, usedAfterWipe: 0, raid: false };
    const afterWipe = timeline.cutoff_ms !== null && c.t_ms > timeline.cutoff_ms;
    spell.casts.push({
      tMs: c.t_ms,
      ref: c.ref,
      afterWipe,
      met: afterWipe ? "after the wipe was decided" : metOf(c, timeline, met),
      health: c.health_pct ?? null,
    });
    if (afterWipe) spell.usedAfterWipe += 1;
    else spell.used += 1;
    spell.raid ||= !!met.damage?.casts.some((x) => x.ref === c.ref);
    spells.set(c.spell_id, spell);
  }
  return [...spells.values()];
}

/** "2nd death": which of a player's deaths, when they have more than one. */
export const deathLabel = (p: PlayerFacts, d: DeathData) => (p.deaths.length > 1 ? `${ordinal(d.life)} death` : "Died");
