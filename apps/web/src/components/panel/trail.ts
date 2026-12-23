// apps/web/src/components/panel/trail.ts
//
// What the detail window shows, as one pure reducer: the places it has shown (its own Back and Forward list), which one
// is on screen and in which view, its form, and the ref held closed. open-request.ts keeps the one state, turns what
// the reader does into events and writes the URL; nothing else decides what the window shows.
//
// An entry is a place in the pull: a record (`ref`, with a mechanic's cluster `c` or failure `f`), a moment of one
// (`tMs`, set by a time link), or a moment with no record (`ref` null). It has two views:
//
//   evidence  the log record behind the ref; needs a ref;
//   replay    the moment on the floor. Never modal, and never on the Replay tab, whose page is the replay.
//
// Rules, each an event:
//   - a chip opens its record on Evidence; a time opens its moment on Replay, in the movable form;
//   - a switch of view or form changes the entry on screen, not the list; Back and Forward show an entry in the view it
//     was last seen in;
//   - the URL's `?ref` always names the entry on screen (`url`): a ref set there by anything else opens it, no ref
//     closes the window, unless it shows a moment that has none;
//   - on the Replay tab a time moves the page's replay (a closed window stays closed, its ref held), and arriving there
//     hands a window on Replay over to the page: it closes, its ref still selected;
//   - "Open in timeline" closes the window with its ref held (`hold`), and so does an address opened with a timeline
//     visit (`visiting`): there the record is its marker;
//   - another pull starts again.
//
// Tested in trail.test.ts, and through the store and the URL over every pair and triple of actions in
// open-request.test.ts.

export type WindowView = "evidence" | "replay";
/** How the window shows: a modal dialog over the dimmed page, or the non-modal inspector beside the live page. */
export type WindowMode = "dialog" | "inspector";

/** A record of the pull, as the URL names it. */
export interface RecordPlace {
  ref: string | null;
  /** A mechanic's cluster (1-based). */
  c: number | null;
  /** A mechanic's failure outside clusters (1-based); never with `c`. */
  f: number | null;
}

export interface TrailEntry extends RecordPlace {
  /** The moment a time link named; null for a record opened by its ref, whose moment is its own. */
  tMs: number | null;
  /** What happens at that moment, when the time link says so; else the replay words it from the record. */
  caption: string | null;
  view: WindowView;
}

export interface WindowState {
  /** The pull's address ("/r/<code>/p/<fight>") the state belongs to. */
  pull: string | null;
  /** Whether the pull's Replay tab is open. */
  onReplay: boolean;
  /** The ref selected quietly: the window stays closed for it. */
  held: string | null;
  /** The places shown since the window opened; empty while it is closed. */
  entries: readonly TrailEntry[];
  index: number;
  mode: WindowMode;
}

export const CLOSED: WindowState = {
  pull: null,
  onReplay: false,
  held: null,
  entries: [],
  index: -1,
  mode: "dialog",
};

export type WindowEvent =
  /** The address now: its pull, tab and selected record, and whether a link opened the timeline. `opensAs` is the form a closed window opens in. */
  | ({ type: "url"; pull: string | null; onReplay: boolean; visiting?: boolean; opensAs: WindowMode } & RecordPlace)
  /** A chip or a timeline marker for `ref` was pressed, and the URL already names it. */
  | { type: "chip"; ref: string }
  /** A time was pressed. */
  | ({ type: "moment"; tMs: number; caption: string | null } & RecordPlace)
  /** A record asked for in a form ("Open evidence"). */
  | ({ type: "evidence"; mode: WindowMode } & RecordPlace)
  /** A ref selected without opening the window. */
  | { type: "quiet"; ref: string }
  | { type: "view"; view: WindowView }
  | { type: "mode"; mode: WindowMode }
  | { type: "step"; by: -1 | 1 }
  | { type: "close" }
  /** The window closes and its record stays selected. */
  | { type: "hold" }
  /** The window left the page (the pull's frame unmounted). */
  | { type: "leave" };

/** The entry on screen, or null while the window is closed. */
export function shownEntry(state: WindowState): TrailEntry | null {
  return state.entries[state.index] ?? null;
}

const samePlace = (a: RecordPlace, b: RecordPlace) => a.ref === b.ref && a.c === b.c && a.f === b.f;

/** `entry` after the one on screen, dropping any ahead of it. */
function append(state: WindowState, entry: TrailEntry): WindowState {
  return { ...state, entries: [...state.entries.slice(0, state.index + 1), entry], index: state.index + 1 };
}

/** The entry on screen changed in place. */
function amend(state: WindowState, change: Partial<TrailEntry>): WindowState {
  return { ...state, entries: state.entries.map((e, i) => (i === state.index ? { ...e, ...change } : e)) };
}

function closed(state: WindowState): WindowState {
  return state.entries.length ? { ...state, entries: [], index: -1, mode: "dialog" } : state;
}

const record = (place: RecordPlace): TrailEntry => ({
  ref: place.ref,
  c: place.c,
  f: place.f,
  tMs: null,
  caption: null,
  view: "evidence",
});

/** Arriving on the Replay tab: its page is the replay, so every entry shows its record and moments without one go. */
function handOver(state: WindowState): WindowState {
  const shown = shownEntry(state);
  if (!shown) return state;
  if (shown.view === "replay") return { ...closed(state), held: shown.ref };
  const entries = state.entries.filter((e) => e.ref !== null).map((e) => (e.view === "replay" ? { ...e, view: "evidence" as const } : e));
  return { ...state, entries, index: state.entries.slice(0, state.index).filter((e) => e.ref !== null).length };
}

function atUrl(state: WindowState, url: Extract<WindowEvent, { type: "url" }>): WindowState {
  let next = state;
  if (url.pull !== next.pull) {
    next = { ...closed(next), pull: url.pull, onReplay: url.onReplay, held: url.visiting ? url.ref : next.held };
  }
  if (url.onReplay !== next.onReplay) {
    next = { ...next, onReplay: url.onReplay };
    if (url.onReplay) next = handOver(next);
  }
  const shown = shownEntry(next);
  // The hold ends with another ref, not with none: Back to a page before the selection, then Forward, finds it closed.
  if (url.ref === null || url.ref === next.held) return shown && shown.ref !== null ? closed(next) : next;
  if (next.held !== null) next = { ...next, held: null };
  const place: RecordPlace = { ref: url.ref, c: url.c, f: url.f };
  if (!shown) return { ...next, entries: [record(place)], index: 0, mode: url.opensAs };
  if (shown.ref === url.ref) return samePlace(shown, place) ? next : amend(next, { ...place, tMs: null, caption: null });
  // The record before or after it: a step, not a new place.
  for (const by of [-1, 1] as const) {
    const beside = next.entries[next.index + by];
    if (beside?.ref === url.ref && beside.tMs === null) return amend({ ...next, index: next.index + by }, { ...place, view: "evidence" });
  }
  return append(next, record(place));
}

/** The state after `event`; the same object when nothing changed. */
export function reduceWindow(state: WindowState, event: WindowEvent): WindowState {
  const shown = shownEntry(state);
  switch (event.type) {
    case "url":
      return atUrl(state, event);
    case "chip": {
      const next = state.held !== null && state.held === event.ref ? { ...state, held: null } : state;
      if (!shown || shown.ref !== event.ref) return next;
      // The record of a moment on screen, at its own time again: a place of its own.
      if (shown.tMs !== null) return append(next, record(shown));
      return shown.view === "evidence" ? next : amend(next, { view: "evidence" });
    }
    case "moment": {
      const place: RecordPlace = { ref: event.ref, c: event.c, f: event.f };
      const entry: TrailEntry = { ...place, tMs: event.tMs, caption: event.caption, view: "replay" };
      if (state.onReplay) {
        // The page's replay moves. Without a record nothing else is selected.
        if (!shown) return event.ref === null ? state : { ...state, held: event.ref };
        const live: WindowState = { ...state, mode: "inspector" };
        if (event.ref === null || samePlace(shown, place)) return live;
        return append(live, { ...entry, view: "evidence" });
      }
      const live: WindowState = { ...state, held: null, mode: "inspector" };
      if (shown && samePlace(shown, place) && shown.tMs === event.tMs) return amend(live, entry);
      return append(live, entry);
    }
    case "evidence": {
      const live: WindowState = { ...state, held: null, mode: event.mode };
      const entry = record(event);
      return shown && samePlace(shown, event) ? amend(live, { view: "evidence" }) : append(live, entry);
    }
    case "quiet":
      // An open window follows the URL to it.
      return shown || state.held === event.ref ? state : { ...state, held: event.ref };
    case "view": {
      if (!shown || shown.view === event.view) return state;
      if (event.view === "evidence") return shown.ref === null ? state : amend(state, { view: "evidence" });
      return state.onReplay ? state : amend({ ...state, mode: "inspector" }, { view: "replay" });
    }
    case "mode":
      if (!shown || state.mode === event.mode || (event.mode === "dialog" && shown.view === "replay")) return state;
      return { ...state, mode: event.mode };
    case "step": {
      const target = state.entries[state.index + event.by];
      if (!target) return state;
      return { ...state, index: state.index + event.by, mode: target.view === "replay" ? "inspector" : state.mode };
    }
    case "close":
      return { ...closed(state), held: null };
    case "hold":
      return shown ? { ...closed(state), held: shown.ref } : state;
    case "leave":
      return closed(state);
  }
}
