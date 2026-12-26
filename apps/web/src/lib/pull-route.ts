// apps/web/src/lib/pull-route.ts
//
// The addresses of a pull's pages: /r/{code}/p/{fight} is Summary, and each other tab adds its segment
// (/r/{code}/p/{fight}/deaths). A tab whose rows get pages of their own takes one more segment, the page's subject
// (/mechanics/{mechanic_id}, /deaths/{n}, /players/{actor_id}). Throughput's subject is a view or one page of a view:
// /throughput is damage taken, /throughput/windows/{window_id}/{n} one hit, /throughput/burns the burn windows,
// /throughput/burns/{burn_id}/{n} one of them, and /throughput/tanks the tanks. Pure: the components that follow these
// addresses are in components/pull/ (tabs.tsx, rail.tsx, tab-navigation.ts).
//
// The query is the pull's focus (lib/focus.ts). What it keeps:
//   another tab    t, ref (with c or f), follow, full
//   another pull   t as one moment, if the other pull lasts that long, follow, full, and the timeline preset a link
//                  opened with its way back (preset, from: components/timeline/visit.ts), which only Replay has. A ref
//                  names a record of the pull being left, so it goes.
// Any other parameter belongs to the page being left and is dropped.

import { pullPagePath, type ParsedRef, type RefKind } from "./refs";

export type PullTabId = "summary" | "deaths" | "mechanics" | "throughput" | "players" | "replay";

export interface PullTab {
  id: PullTabId;
  label: string;
  /**
   * Whether the tab's pages take a subject, and what a pull change does with it: `carries` when the subject means the
   * same on another pull (a mechanic), `own` when it belongs to its pull (death 3 is another death there).
   */
  subject?: "carries" | "own";
  /** What a subject of several segments looks like; one segment, whatever it says, without it. */
  shape?: RegExp;
}

/** The tabs, in the order they are shown. */
export const PULL_TABS: readonly PullTab[] = [
  { id: "summary", label: "Summary" },
  { id: "deaths", label: "Deaths", subject: "own" },
  { id: "mechanics", label: "Mechanics", subject: "carries" },
  { id: "throughput", label: "Throughput", subject: "carries", shape: /^(tanks|burns(\/[^/]+\/[1-9]\d{0,8})?|windows\/[^/]+\/[1-9]\d{0,8})$/ },
  { id: "players", label: "Players", subject: "carries", shape: /^[1-9]\d{0,8}$/ },
  { id: "replay", label: "Replay" },
];

export interface PullAddress {
  code: string;
  fight: number;
  /** Null when the path is under the pull but is none of its pages. */
  tab: PullTabId | null;
  subject: string | null;
}

function decode(segment: string): string {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

/** The pull and tab a path addresses; null when it isn't a pull's address. */
export function parsePullPath(pathname: string): PullAddress | null {
  const match = /^\/r\/([^/]+)\/p\/(\d{1,9})(?:\/(.*?))?\/?$/.exec(pathname);
  if (!match) return null;
  const pull = { code: decode(match[1]!), fight: Number(match[2]) };
  if (!match[3]) return { ...pull, tab: "summary", subject: null };
  const [segment, ...rest] = match[3].split("/");
  const tab = PULL_TABS.find((t) => t.id === segment && t.id !== "summary");
  const subject = rest.length > 0 ? rest.map(decode).join("/") : null;
  const fits = subject === null || (tab?.shape ? tab.shape.test(subject) : !!tab?.subject && rest.length === 1);
  if (!tab || !fits) return { ...pull, tab: null, subject: null };
  return { ...pull, tab: tab.id, subject: subject || null };
}

/** The path of a pull's tab, or of one subject's page on it. */
export function pullTabPath(code: string, fight: number, tab: PullTabId, subject: string | null = null): string {
  const pull = pullPagePath(code, fight);
  if (tab === "summary") return pull;
  if (subject === null) return `${pull}/${tab}`;
  const shaped = PULL_TABS.some((t) => t.id === tab && t.shape);
  return `${pull}/${tab}/${shaped ? subject.split("/").map(encodeURIComponent).join("/") : encodeURIComponent(subject)}`;
}

/** One hit of a damage window: which window, and which of its hits on the pull, from 1. */
export interface WindowPageId {
  windowId: string;
  n: number;
}

/** Throughput's subject for one hit of a damage window. */
export const windowSubject = (windowId: string, n: number) => `windows/${windowId}/${n}`;

/** The hit a Throughput subject names. */
export function parseWindowSubject(subject: string): WindowPageId | null {
  const [kind, windowId, n] = subject.split("/");
  return kind === "windows" && windowId && n ? { windowId, n: Number(n) } : null;
}

/** Throughput's three views; damage taken is the tab's own address. */
export type ThroughputView = "damage" | "burns" | "tanks";

/** Each view's subject. */
export const VIEW_SUBJECT: Record<ThroughputView, string | null> = { damage: null, burns: "burns", tanks: "tanks" };

/** One occurrence of a burn window: which window, and which of its occurrences on the pull, from 1. */
export interface BurnPageId {
  burnId: string;
  n: number;
}

/** Throughput's subject for one occurrence of a burn window. */
export const burnSubject = (burnId: string, n: number) => `burns/${burnId}/${n}`;

/** The occurrence a Throughput subject names. */
export function parseBurnSubject(subject: string): BurnPageId | null {
  const [kind, burnId, n] = subject.split("/");
  return kind === "burns" && burnId && n ? { burnId, n: Number(n) } : null;
}

/** The page a kind of record has of its own, for the kinds that have one. */
type RecordPages = { [K in RefKind]?: (ref: Extract<ParsedRef, { kind: K }>) => string };
const RECORD_PAGES: RecordPages = {
  death: (ref) => pullTabPath(ref.report, ref.fight, "deaths", String(ref.n)),
  mech: (ref) => pullTabPath(ref.report, ref.fight, "mechanics", ref.key),
  win: (ref) => pullTabPath(ref.report, ref.fight, "throughput", windowSubject(ref.key, ref.n)),
  burn: (ref) => pullTabPath(ref.report, ref.fight, "throughput", burnSubject(ref.key, ref.n)),
};

/** The path of a record's own page; null while its kind has none. */
export function recordPagePath(ref: ParsedRef): string | null {
  // Each entry takes its own kind of ref, which looking it up by that kind gives it.
  const page = RECORD_PAGES[ref.kind] as ((of: ParsedRef) => string) | undefined;
  return page?.(ref) ?? null;
}

function kept(current: URLSearchParams, keys: readonly string[]): URLSearchParams {
  const next = new URLSearchParams();
  for (const key of keys) {
    const value = current.get(key);
    if (value !== null) next.set(key, value);
  }
  return next;
}

/** The query another tab of the same pull opens with (without "?"). */
export function tabSearch(current: URLSearchParams): string {
  return kept(current, ["t", "ref", "c", "f", "follow", "full"]).toString();
}

/** The query another pull opens with (without "?"): the playhead as one moment, unless that pull was over by then. */
export function pullSearch(current: URLSearchParams, playheadMs: number | null, durationMs: number): string {
  const next = kept(current, ["follow", "full", "preset", "from"]);
  if (playheadMs !== null && playheadMs <= durationMs) next.set("t", String(Math.round(playheadMs)));
  return next.toString();
}
