import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { death, pullDeaths } from "@/components/deaths/fixtures";
import type { DeathsData } from "@/components/deaths/queries";
import type { PullMechanicsData } from "@/components/mechanics/queries";
import { resetOpenRequestForTests, windowState } from "@/components/panel/open-request";
import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import type { EncounterNamesData } from "@/components/pull/queries";
import type { StoryData } from "@/components/summary/queries";
import { TooltipProvider } from "@/components/ui/tooltip";

import { KeyList } from "./key-list";
import { keyMoments, type KeyMoment } from "./key-moments";
import type { PullTimelineData } from "./marks";
import { subjectsOf, WhyCard } from "./why-card";

vi.mock("next/link", () => ({
  default: ({ onNavigate: _n, prefetch: _p, scroll: _s, ...rest }: ComponentProps<"a"> & Record<string, unknown>) => <a {...rest} />,
}));
vi.mock("next/navigation", () => ({
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/lib/queries", () => ({
  usePlayers: () => ({ data: { players: [{ id: 1, name: "Ann", class_name: "Mage" }, { id: 2, name: "Bo", class_name: "Rogue" }] } }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({ data: undefined }),
}));

const NAMES = {
  mechanics: { malignance: "Malignance", waves: "Waves" },
  mechanic_verified: { malignance: false, waves: true },
  mechanic_info: {
    malignance: { ability_ids: [9], icon_ability_id: 9, fix: { text: "Clear every totem.", authored: true } },
    waves: { ability_ids: [8], icon_ability_id: 8, fix: { text: "Move.", authored: true } },
  },
  damage_windows: { imbibe: "Imbibe" },
} as unknown as EncounterNamesData;
vi.mock("@/components/pull/queries", () => ({ useEncounterNames: () => ({ data: NAMES }) }));
vi.mock("@/components/summary/queries", () => ({
  useBossMechanics: (_c: string, _e: number, _d: number, enabled: boolean) => ({
    data: enabled
      ? {
          pulls: [1, 2, 3].map((fight) => ({ fight, outcome: "wipe", state: "ready" })),
          mechanics: [{ mechanic_id: "malignance", wipes_failed: 2, occurrences: [] }],
        }
      : undefined,
  }),
}));

const said = (text: string, refs: string[] = [], parts: object[] = []) => ({ parts: [{ text, kind: "text" }, ...parts], refs });
const WIN = "ev:A:1:win:imbibe:2";
const STORY = {
  sure: false,
  steps: [
    {
      t_ms: 48_000,
      group: "before",
      subject: { kind: "window", id: "imbibe" },
      sentences: [said("Nothing was up for ", [WIN], [{ text: "Imbibe #2", kind: "window", id: "imbibe", value: 2 }])],
    },
    {
      t_ms: 51_000,
      group: "cause",
      subject: { kind: "mechanic", id: "malignance" },
      sentences: [said("Malignance finished casting.", ["ev:A:1:event:7"])],
    },
  ],
  changes: [
    { text: "Have a raid cooldown up for Imbibe #2.", window_id: "imbibe", mechanic_id: null, why: said("Tranquility was cast 6.2 s before it hit.", [WIN]), check: null },
  ],
} as unknown as StoryData;
const MECHANICS = {
  counts: { after_wipe: 0 },
  mechanics: [
    { mechanic_id: "malignance", name: "Malignance", failures: 1, text: [], occurrences: [] },
    {
      mechanic_id: "waves",
      name: "Waves",
      failures: 2,
      why_no_one: null,
      text: [said("Waves hit two players again and again.")],
      occurrences: [
        {
          n: 1,
          ref: "ev:A:1:event:1",
          t_ms: 5_000,
          end_ms: 5_000,
          after_wipe: false,
          players: [
            { actor_id: 1, failures: 1, reason: "repeat" },
            { actor_id: 2, failures: 1, reason: null },
          ],
        },
      ],
    },
  ],
} as unknown as PullMechanicsData;
const share = (id: string, over: object) => ({ subject: { kind: "mechanic", id }, charged: "nobody", passed: true, mass: false, refs: [], ...over });
const raid = { verdict: "raid", hit: { answer: "raid", shares: [share("malignance", {})], window: null, sentences: [] } } as object;
const DEATHS: DeathsData = pullDeaths([
  death(6, { t_ms: 60_000, verdict: "survivable" }),
  death(7, { t_ms: 60_100, ...raid }),
  death(8, { t_ms: 90_000, verdict: null, group: "after" }),
]);
const TIMELINE = {
  mechanics: [],
  failures: [],
  deaths: [],
  windows: [{ ref: WIN, t_ms: 48_000, covered: false }],
} as unknown as PullTimelineData;
const KEYS = keyMoments({ timeline: TIMELINE, story: STORY, deaths: DEATHS, mechanics: MECHANICS });
const [waves, imbibe, cause, died] = KEYS.moments as [KeyMoment, KeyMoment, KeyMoment, KeyMoment];

const pull = {
  code: "A",
  fight: 1,
  full: false,
  group: { encounter_id: 1, difficulty: 5 },
  overview: { deaths: [] },
  names: buildNames(NAMES, undefined),
} as unknown as PullValue;
const show = (node: React.ReactNode) =>
  render(
    <TooltipProvider>
      <PullProvider value={pull}>{node}</PullProvider>
    </TooltipProvider>,
  );
const why = (moment: KeyMoment) => {
  show(<WhyCard moment={moment} story={STORY} mechanics={MECHANICS} timeline={TIMELINE} selection={null} />);
  return screen.getByTestId("replay-moment-card");
};
const advice = () => screen.getByTestId("why-advice").textContent;

beforeEach(() => window.history.replaceState(null, "", "/r/A/p/1/replay"));
afterEach(() => {
  cleanup();
  resetOpenRequestForTests();
});

describe("WhyCard", () => {
  it("says a damage window's step and the story's change for that hit", () => {
    const card = why(imbibe);
    expect(card.textContent).toContain("Nothing was up for Imbibe #2");
    expect(card.textContent).toContain("Not covered");
    expect(advice()).toContain("Have a raid cooldown up for Imbibe #2. Tranquility was cast 6.2 s before it hit.");
    expect(screen.getByRole("link", { name: "Open full page" }).getAttribute("href")).toContain("/throughput/windows/imbibe/2");
  });

  it("gives the cause its mechanic's line, tagged while unverified, and how often it went wrong", () => {
    const card = why(cause);
    expect(card.textContent).toContain("Probable cause");
    expect(advice()).toBe("What to doClear every totem.Unverified");
    expect(screen.getByTestId("why-night").textContent).toContain("Malignance went wrong on 2 of the night's 3 wipes.");
  });

  it("takes the story's word that a step's mechanic was failed", () => {
    const step = { ...cause, step: { ...(cause as { step: object }).step, subject: { kind: "mechanic", id: "waves" } } } as KeyMoment;
    const none = { ...MECHANICS, mechanics: [] } as PullMechanicsData;
    const named = { ...STORY, changes: [{ text: "Move.", mechanic_id: "waves", why: said("Waves.") }] } as unknown as StoryData;
    expect(subjectsOf(step, STORY, none)).toEqual([]);
    expect(subjectsOf(step, named, none)).toEqual([{ mechanic: "waves" }]);
  });

  it("puts the raid's problems first among deaths, and advises only on what a failure did", () => {
    const card = why(died);
    expect(within(card).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["P7Raid problemReason 7.", "P6SurvivableReason 6."]);
    expect(advice()).toContain("Clear every totem.");
    expect(screen.getByRole("link", { name: "Open Deaths" })).not.toBeNull();
  });

  it("names only the players whose failure stands out", () => {
    const card = why(waves);
    expect(card.textContent).toContain("Waves hit two players again and again.");
    expect(screen.getByTestId("why-who").textContent).toBe("Failed this timeAnn");
    expect(advice()).toContain("Move.");
  });
});

describe("KeyList", () => {
  const list = (over: Partial<ComponentProps<typeof KeyList>> = {}) => {
    const onChoose = vi.fn();
    show(<KeyList keys={KEYS} story={STORY} timeline={TIMELINE} chosen={null} onChoose={onChoose} loading={false} missing={[]} {...over} />);
    return onChoose;
  };

  it("has a row for every step, and a press chooses it without opening the window", () => {
    const onChoose = list({ chosen: cause });
    const rows = within(screen.getByTestId("replay-moments")).getAllByRole("button");
    expect(rows.map((r) => r.getAttribute("data-key"))).toEqual(KEYS.moments.map((m) => m.id));
    expect(rows[2]!.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(rows[1]!);
    expect(onChoose).toHaveBeenCalledWith(imbibe);
    expect(windowState().entries).toHaveLength(0);
  });

  it("counts what it leaves out and links to where it is", () => {
    list({ keys: { ...KEYS, left: { deaths: 1, failures: 3 }, after: { deaths: 1, failures: 0 } } });
    const text = screen.getByTestId("key-left-out").textContent!;
    expect(text).toContain("4 more moments qualify: 1 of deaths, on Deaths and 3 of failures, on Mechanics.");
    expect(text).toContain("Not counted, from after the pull was decided: 1 death.");
    expect(within(screen.getByTestId("key-left-out")).getByRole("link", { name: "Mechanics" }).getAttribute("href")).toContain("/mechanics");
  });

  it("says what couldn't be read", () => {
    list({ missing: ["the pull's story"] });
    expect(screen.getByRole("alert").textContent).toContain("the pull's story couldn't be read");
  });
});
