// apps/web/src/components/replay/wording.ts
//
// How the replay's labels and feed read. A label is "What: detail", starts with a capital, and times end in "s". Who
// acts gets the noun (Kick, Grip, Dispel); who it happens to gets the past form (Kicked, Gripped, Dispelled).

import { formatSecondsFromZero } from "@/lib/format";

/** "Screams: 3.7 s", or the first part alone without a detail. */
export function say(what: string, detail?: string | null): string {
  return detail ? `${what}: ${detail}` : what;
}

/** "3.7 s"; never below zero. */
export const seconds = formatSecondsFromZero;

/** "4× Launch"; one stays as it is. */
export function times(n: number, what: string): string {
  return n > 1 ? `${n}× ${what}` : what;
}

export type Act = "kick" | "grip" | "dispel";

const ACTS: Record<Act, { acted: string; received: string }> = {
  kick: { acted: "Kick", received: "Kicked" },
  grip: { acted: "Grip", received: "Gripped" },
  dispel: { acted: "Dispel", received: "Dispelled" },
};

/** At the one who acts: "Grip: Leap of Faith". */
export function acted(act: Act, detail?: string | null): string {
  return say(ACTS[act].acted, detail);
}

/** At the one it happens to: "Gripped: Leap of Faith". */
export function received(act: Act, detail?: string | null): string {
  return say(ACTS[act].received, detail);
}

/** What reaching a stack limit does: kills the player, or bursts on the raid. */
export type StackOutcome = "kills" | "bursts";

/** At a player one stack short of a limit: "Next stack kills". */
export function nextStack(outcome: StackOutcome): string {
  return `Next stack ${outcome}`;
}

/** A line of the feed: "Priest 2: Leap of Faith, Death Knight 3". */
export function feedLine(who: string, spell: string, ...details: ReadonlyArray<string | null | undefined>): string {
  return say(who, [spell, ...details.filter(Boolean)].join(", "));
}

/** The feed line's detail for a spell whose place the log doesn't tell; it has no mark on the floor. */
export const PLACE_NOT_KNOWN = "place not known";
