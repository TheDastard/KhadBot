// The window's store against the real URL and playhead, with the page's selection rule running (replay/
// selection-playhead.tsx): every pair and triple of what a reader can do, checked against what must always hold.

import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { openTab } from "@/components/pull/tab-navigation";
import { useReplaySelection } from "@/components/replay/use-selection";
import type { PullTimelineData } from "@/components/replay/moments/marks";
import { commitPlayhead, currentPlayhead, resetPlayheadForTests } from "@/lib/playhead";
import { parseFocus, replaceFocus } from "@/lib/focus";

import {
  closeWindow,
  closeWindowHolding,
  currentEntry,
  leaveWindow,
  openEvidence,
  openMoment,
  resetOpenRequestForTests,
  selectQuietly,
  setWindowMode,
  showView,
  stepWindow,
  useWindowState,
  watchPresses,
  windowState,
} from "./open-request";

vi.mock("@/components/pull/queries", () => ({ useEvidence: () => ({ isPending: false, data: undefined }) }));

const D1 = "ev:A:1:death:1";
const D2 = "ev:A:1:death:2";
const MECH = "ev:A:1:mech:swirl";
const OWN_TIME: Record<string, number> = { [D1]: 10_000, [D2]: 20_000 };

const place = { x: 0, y: 0, uimap_id: 1 };
const timeline = {
  duration_ms: 60_000,
  mechanics: [1, 2].map((cluster) => ({
    ref: MECH, cluster, t_ms: 30_000 + cluster * 1000, mechanic_id: "swirl", name: "Swirl", failures: 0, failed_players: [], failed_hits: [], place,
  })),
  failures: [],
  deaths: [D1, D2].map((ref) => ({ ref, t_ms: OWN_TIME[ref], name: ref, place })),
  dispels: [],
  cooldowns: [],
  windows: [],
  burns: [],
} as unknown as PullTimelineData;

const nameOf = (id: string) => id;

function Page() {
  useReplaySelection({ code: "A", fight: 1, timeline, nameOf, onJump: commitPlayhead });
  useWindowState();
  const chip = (ref: string, c?: number) => (
    <a
      href="#x"
      data-ref={ref}
      data-testid={`${ref}${c ?? ""}`}
      onClick={(e) => {
        e.preventDefault();
        replaceFocus(c ? { ref, c, t: null } : { ref, t: null });
      }}
    >
      chip
    </a>
  );
  return (
    <>
      {chip(D1)}
      {chip(D2)}
      {chip(MECH, 2)}
    </>
  );
}

const focus = () => parseFocus(new URLSearchParams(window.location.search));
const click = (id: string) => document.querySelector<HTMLElement>(`[data-testid="${id}"]`)!.click();
const go = (path: string) => {
  window.history.replaceState(null, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
};

const ACTIONS: Record<string, () => void> = {
  "chip 1": () => click(D1),
  "chip 2": () => click(D2),
  "chip mech": () => click(`${MECH}2`),
  "time 1": () => openMoment({ tMs: OWN_TIME[D1]!, ref: D1 }),
  "time 1 early": () => openMoment({ tMs: 8_500, ref: D1, caption: "A hit" }),
  "time 2": () => openMoment({ tMs: OWN_TIME[D2]!, ref: D2 }),
  "time mech": () => openMoment({ tMs: 31_000, ref: MECH, cluster: 1 }),
  "time alone": () => openMoment({ tMs: 45_000 }),
  "view replay": () => showView("replay"),
  "view evidence": () => showView("evidence"),
  modal: () => setWindowMode("dialog"),
  back: () => stepWindow(-1),
  forward: () => stepWindow(1),
  "tab replay": () => openTab("replay"),
  "tab deaths": () => openTab("deaths"),
  "browser back": () => go(`/r/A/p/1/deaths?ref=${D1}&t=10000`),
  "other pull": () => go("/r/A/p/2/deaths?t=10000"),
  "strip press": () => commitPlayhead(52_000),
  quiet: () => selectQuietly(D2),
  "open evidence": () => openEvidence(D1),
  close: () => closeWindow(),
  "in timeline": () => {
    closeWindowHolding();
    openTab("replay", { preset: "survival", from: "deaths" });
  },
};

/** What must hold whatever was done, right after it. */
function check(done: string[]) {
  const said = done.join(" > ");
  const s = windowState();
  const e = currentEntry();
  const url = focus();
  const onReplay = window.location.pathname.endsWith("/replay");
  expect(s.pull, said).toBe(window.location.pathname.split("/").slice(0, 5).join("/"));
  if (!e) {
    // Closed: nothing is selected, or what is was selected quietly.
    expect([null, s.held], said).toContain(url.ref);
    return;
  }
  // The address names the record on screen, and nothing holds it closed.
  expect({ ref: url.ref, c: url.c, f: url.f }, said).toEqual({ ref: e.ref, c: e.c, f: e.f });
  if (e.ref !== null) expect(s.held, said).not.toBe(e.ref);
  if (e.view === "replay") {
    expect(s.mode, said).toBe("inspector");
    expect(onReplay, said).toBe(false);
  } else expect(e.ref, said).not.toBeNull();
  if (onReplay) expect(s.entries.every((x) => x.view === "evidence" && x.ref !== null), said).toBe(true);
  // What was just opened or stepped to is where the playhead is: a record never shows beside another's moment.
  const last = done[done.length - 1]!;
  if (/^(chip|time|back|forward)/.test(last)) {
    const own = e.ref === null ? null : (OWN_TIME[e.ref] ?? 30_000 + (e.c ?? 1) * 1000);
    if (!(onReplay && last === "time alone")) {
      const nothingToStepTo = /^(back|forward)/.test(last) && steppedNowhere;
      if (!nothingToStepTo) expect(currentPlayhead(), said).toBe(onReplay && /^time/.test(last) ? timeOf(last) : (e.tMs ?? own));
    }
  }
}
const timeOf = (action: string) => ({ "time 1": 10_000, "time 1 early": 8_500, "time 2": 20_000, "time mech": 31_000 })[action];
let steppedNowhere = false;

function perform(name: string) {
  const { index } = windowState();
  act(() => ACTIONS[name]!());
  steppedNowhere = windowState().index === index;
}

let stop = () => {};
function start(path = "/r/A/p/1/deaths") {
  window.history.replaceState(null, "", path);
  resetOpenRequestForTests();
  resetPlayheadForTests();
  render(<Page />);
}

beforeEach(() => {
  stop = watchPresses();
});
afterEach(() => {
  stop();
  cleanup();
});

describe("every order of actions", () => {
  const names = Object.keys(ACTIONS);
  it.each(names)("after %s, each pair of actions keeps the window, the address and the playhead together", (first) => {
    for (const second of names) {
      for (const third of names) {
        start();
        const done: string[] = [];
        for (const name of [first, second, third]) {
          perform(name);
          done.push(name);
          check(done);
        }
        cleanup();
      }
    }
  }, 20_000); // every triple of actions: under 1 s alone, past the default 5 s with every core busy
});

describe("what each opens", () => {
  const shown = () => {
    const e = currentEntry();
    return e && `${e.view} ${e.ref} ${currentPlayhead()} ${windowState().mode}`;
  };
  const after = (...names: string[]) => {
    start();
    names.forEach(perform);
    return shown();
  };

  it.each([
    [["chip 1"], `evidence ${D1} 10000 dialog`],
    [["time 1"], `replay ${D1} 10000 inspector`],
    // A time inside a record keeps its own moment.
    [["chip 1", "time 1 early"], `replay ${D1} 8500 inspector`],
    [["time 1 early"], `replay ${D1} 8500 inspector`],
    [["time 1 early", "chip 1"], `evidence ${D1} 10000 inspector`],
    [["time 1 early", "chip 1", "back"], `replay ${D1} 8500 inspector`],
    [["time 1", "chip 2", "back"], `replay ${D1} 10000 inspector`],
    [["chip 1", "view replay"], `replay ${D1} 10000 inspector`],
    [["chip 1", "view replay", "chip 1"], `evidence ${D1} 10000 inspector`],
    [["time alone", "chip 1", "back"], "replay null 45000 inspector"],
    [["chip 1", "tab replay"], `evidence ${D1} 10000 dialog`],
    [["time 1", "tab replay"], null],
    [["tab replay", "time 1"], null],
    [["tab replay", "chip 1", "time 2"], `evidence ${D2} 20000 inspector`],
    [["time 1", "other pull"], null],
  ] as Array<[string[], string | null]>)("%j", (names, expected) => {
    expect(after(...names)).toBe(expected);
  });

  it("a time on Replay selects its record quietly at that moment; one without a record only moves the playhead", () => {
    after("tab replay", "time 1 early");
    expect([focus().ref, currentPlayhead()]).toEqual([D1, 8_500]);
    perform("time alone");
    expect([focus().ref, currentPlayhead()]).toEqual([D1, 45_000]);
  });

  it("a page opened with a ref opens its record, and a remount starts the list again", () => {
    start(`/r/A/p/1?ref=${D1}`);
    expect(shown()).toBe(`evidence ${D1} 10000 dialog`);
    perform("chip 2");
    act(() => leaveWindow());
    expect(windowState().entries).toHaveLength(1);
  });

  it("a time keeps a zoomed window it falls inside", () => {
    start(`/r/A/p/1/replay?t=5000-15000`);
    perform("time 1");
    expect(new URLSearchParams(window.location.search).get("t")).toBe("5000-15000");
    expect(currentPlayhead()).toBe(10_000);
  });
});
