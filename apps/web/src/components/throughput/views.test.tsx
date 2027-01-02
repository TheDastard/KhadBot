import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { PullProvider, type PullValue } from "@/components/pull/pull-context";
import { TooltipProvider } from "@/components/ui/tooltip";

import { BurnPage } from "./burn-page";
import { BurnWindowsPage } from "./burn-windows";
import { say } from "./fixtures";
import { byPlayer, tankExtras } from "./logic";
import type { BurnAnswer, BurnCooldown, BurnWindowsData, TanksData } from "./queries";
import { TanksPage } from "./tanks";

vi.mock("next/navigation", () => ({ usePathname: () => "/r/A/p/1/throughput/burns", useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/queries", () => ({
  usePlayers: () => ({ data: { players: [] } }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({ data: undefined }),
}));
vi.mock("@/components/pull/queries", () => ({
  useEncounterNames: () => ({ data: { mechanic_info: { bite: { fix: { text: "Swap on every bite.", authored: true } } } } }),
}));
const slice = vi.hoisted(() => vi.fn(() => <div data-testid="slice" />));
vi.mock("@/components/timeline/slice/slice", () => ({ TimelineSlice: slice }));
const served = vi.hoisted(() => ({ burns: undefined as unknown, other: undefined as unknown, tanks: undefined as unknown }));
vi.mock("./queries", () => ({
  usePullBurnWindows: (_code: string, fight: number) => ({ data: fight === 1 ? served.burns : served.other, isPending: false, error: null }),
  usePullTanks: () => ({ data: served.tanks, error: null }),
  usePullDamageTaken: () => ({ data: undefined }),
}));

const value = {
  code: "A", fight: 1, full: false, names: buildNames(undefined, undefined), overview: { duration_ms: 400_000, deaths: [], outcome: "kill" },
  group: { pulls: [{ fight: 1, label: "P1", outcome: "kill", boss_pct: 0, cause: null }] },
} as unknown as PullValue;
const show = (page: React.ReactNode, over: Partial<PullValue> = {}) =>
  render(
    <TooltipProvider>
      <PullProvider value={{ ...value, ...over }}>{page}</PullProvider>
    </TooltipProvider>,
  );

afterEach(() => {
  cleanup();
  slice.mockClear();
  served.other = undefined;
});

const cooldown = (player: string, over: Partial<BurnCooldown> = {}): BurnCooldown => ({
  player, player_id: 1, spell_id: 9, name: "Surge", ref: `ev:A:1:cd:9:${player.length}`, t_ms: 25_000, before_ms: null, question: false, words: null, ...over,
});
const burn = (occurrence: number, over: Partial<BurnAnswer> = {}): BurnAnswer => ({
  ref: `ev:A:1:burn:venoms:${occurrence}`, burn_id: "venoms", name: "Venoms", occurrence, stakes: "optimal",
  start_ms: occurrence * 60_000, end_ms: occurrence * 60_000 + 30_000, after_wipe: false, ends_with_adds: true,
  length_ms: 30_000, unfinished: null, used: [cooldown("Amy")], held: [], cast_before: [], answer: say(`Venoms #${occurrence} lived 30 seconds.`), detail: [], ...over,
});
const burns = (windows: BurnAnswer[], over: Partial<BurnWindowsData> = {}): BurnWindowsData => ({
  pull_key: "A:1", outcome: "kill", has_encounter_file: true, windows_known: true, answer: say("Venoms #1 lived 30 seconds."), detail: [],
  windows, damage_by_target: "not_stored", ...over,
});

const stillUp = burn(2, { length_ms: null, unfinished: "kill", answer: say("Venoms #2 was still up at the kill.") });
const held = cooldown("Bea", { ref: null, t_ms: null, question: true, words: say("Was there a reason to keep Surge?") });

describe("Burn windows", () => {
  it("shows no length for a set still up at the kill", () => {
    served.burns = burns([burn(1), stillUp]);
    show(<BurnWindowsPage />);
    const sets = screen.getByTestId("section-lifetimes").querySelectorAll("li");
    expect([...sets].map((li) => li.textContent)).toEqual(["Set #130 s", "Set #2Still up"]);
    const row = document.querySelector<HTMLElement>(`[data-burn="ev:A:1:burn:venoms:2"]`)!;
    expect(row.textContent).toContain("Up at the kill");
    expect(row.textContent).not.toMatch(/\d+ s/);
    expect(screen.getByRole("link", { name: "Venoms #2" }).getAttribute("href")).toBe("/r/A/p/1/throughput/burns/venoms/2");
  });

  it("says a set split in two has no length, not how long its pieces lasted", () => {
    served.burns = burns([burn(1, { length_ms: null, unfinished: "split" }), burn(2, { length_ms: null, unfinished: "split" })]);
    show(<BurnWindowsPage />);
    const sets = screen.getByTestId("section-lifetimes").querySelectorAll("li");
    expect([...sets].map((li) => li.textContent)).toEqual(["Set #1Split in two", "Set #2Split in two"]);
    expect(screen.getByTestId("section-burn-windows").textContent).not.toMatch(/\d+ s\b/);
  });

  it("asks about a cooldown kept back through an optimal window, and only says it may be", () => {
    served.burns = burns([burn(1, { held: [held] })]);
    show(<BurnPage id={{ burnId: "venoms", n: 1 }} />);
    const card = screen.getByTestId("burn-held");
    expect(within(card).getByRole("heading", { name: "Kept back: to check" })).toBeTruthy();
    expect(card.querySelector("[data-question]")!.textContent).toContain("Was there a reason to keep Surge?");
    expect(card.textContent).not.toMatch(/missed|wasted|late/i);
  });

  it("says why damage by target isn't here, and offers no button for it", () => {
    for (const [damage_by_target, said] of [["not_stored", "before damage to enemies was stored"], ["not_shown", "isn't shown here yet"]] as const) {
      served.burns = burns([burn(1)], { damage_by_target });
      show(<BurnPage id={{ burnId: "venoms", n: 1 }} />);
      const card = screen.getByTestId("burn-damage");
      expect(card.textContent).toContain(said);
      expect(within(card).queryByRole("button")).toBeNull();
      cleanup();
    }
  });

  it("draws no chart of set lengths when the only measured windows opened after the wipe", () => {
    served.burns = burns([burn(1, { after_wipe: true, length_ms: null })]);
    show(<BurnWindowsPage />);
    expect(screen.queryByTestId("section-lifetimes")).toBeNull();
    expect(screen.getByTestId("section-burn-windows")).toBeTruthy();
  });

  it("heads the column Adds lived only when every row is such a result", () => {
    const head = () => screen.getByTestId("section-burn-windows").querySelectorAll("th")[2]!.textContent;
    served.burns = burns([burn(1), stillUp]);
    show(<BurnWindowsPage />);
    expect(head()).toBe("Adds lived");
    for (const other of [burn(2, { after_wipe: true, length_ms: null }), burn(2, { ends_with_adds: false, length_ms: null })]) {
      cleanup();
      served.burns = burns([burn(1), other]);
      show(<BurnWindowsPage />);
      expect(head()).toBe("Lasted");
    }
  });

  it("stands the list in for an occurrence this pull hasn't", () => {
    served.burns = burns([burn(1)]);
    show(<BurnPage id={{ burnId: "venoms", n: 9 }} />);
    expect(screen.getByRole("status").textContent).toContain("Venoms #9 didn't open on this pull.");
    expect(screen.getByTestId("section-burn-windows")).toBeTruthy();
  });

  it("walks to the sets either side, and back to the list", () => {
    served.burns = burns([burn(1), burn(2), burn(3)]);
    show(<BurnPage id={{ burnId: "venoms", n: 2 }} />);
    const links = within(screen.getByRole("navigation", { name: "Burn windows" })).getAllByRole("link");
    expect(links.map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["‹ All burn windows", "/r/A/p/1/throughput/burns"],
      ["‹ Venoms #1", "/r/A/p/1/throughput/burns/venoms/1"],
      ["Venoms #3 ›", "/r/A/p/1/throughput/burns/venoms/3"],
    ]);
  });

  it("sets a set beside the same one on the kill, and leaves that out until the kill has it", () => {
    served.burns = burns([burn(1)]);
    const group = {
      pulls: [
        { fight: 1, label: "P1", outcome: "wipe", boss_pct: 50, cause: null },
        { fight: 2, label: "P2", outcome: "kill", boss_pct: 0, cause: null },
      ],
    } as unknown as PullValue["group"];
    show(<BurnPage id={{ burnId: "venoms", n: 1 }} />, { group });
    expect(screen.queryByTestId("burn-elsewhere")).toBeNull();
    cleanup();
    served.other = burns([burn(1, { answer: say("Venoms #1 lived 20 seconds."), detail: [say("Cy used Surge.")] })]);
    show(<BurnPage id={{ burnId: "venoms", n: 1 }} />, { group });
    const card = screen.getByTestId("burn-elsewhere");
    expect(within(card).getByRole("heading", { name: "Venoms #1 on the kill" })).toBeTruthy();
    expect(card.textContent).toContain("Venoms #1 lived 20 seconds. Cy used Surge.");
    expect(within(card).getByRole("link", { name: "Open it on P2" }).getAttribute("href")).toBe("/r/A/p/2/throughput/burns/venoms/1");
  });

  it("groups a window's casts by player, the most first", () => {
    const casts = [cooldown("Amy"), cooldown("Cy", { t_ms: 40_000 }), cooldown("Cy", { t_ms: 30_000 })];
    expect(byPlayer(casts).map((p) => [p.player, p.casts.map((c) => c.t_ms)])).toEqual([["Cy", [30_000, 40_000]], ["Amy", [25_000]]]);
  });
});

const tanks: TanksData = {
  pull_key: "A:1", outcome: "kill", has_encounter_file: true, threat_read: true, limits: { holder_share: 0.25, moments: 1, holders: 1 },
  answer: say("2 of 4 Bite landed on a player who still had it."), detail: [],
  bosses: [{ npc_id: 9, npc: "Vex", swings: 30, holders: [{ player: "Bo", player_id: 2, swings: 20, taunts: 1 }, { player: "Ann", player_id: 1, swings: 10, taunts: 2 }] }],
  rules: [{ mechanic_id: "bite", name: "Bite", limit: 1, hits: 4, past: 2 }],
  hits: [{ ref: "ev:A:1:event:7", mechanic_id: "bite", name: "Bite", t_ms: 1_000, player: "Bo", player_id: 2, stacks: 2, past: true, after_wipe: false, npc_id: 9, up: [] }],
  moments: [1, 2].map((n) => ({
    ref: `ev:A:1:event:${n}`, mechanic_id: "bite", t_ms: n * 1_000, player_id: 2, answer: say(`Moment ${n}.`),
    steps: [{ t_ms: n * 1_000, ref: `ev:A:1:event:${n}`, words: say(`Step ${n}.`) }], note: null,
  })),
};

describe("Tanks", () => {
  it("shows who held the boss, the hits past the limit with the rest folded, and the file's line", () => {
    served.tanks = tanks;
    show(<TanksPage />);
    expect(screen.getByRole("heading", { name: "Who held Vex" })).toBeTruthy();
    expect(screen.getByTestId("section-tanks").textContent).toContain("Vex: 30 swingsBo 20 · 1 tauntAnn 10 · 2 taunts");
    expect((slice.mock.calls[0] as unknown[])[0]).toMatchObject({ rows: ["tanks"], tanks: { holders: ["Bo"] } });
    expect(screen.getByTestId("tank-moments").textContent).toContain("Moment 1.");
    expect(screen.queryByText("Moment 2.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "1 more" }));
    expect(screen.getByText("Moment 2.")).toBeTruthy();
    const fix = screen.getByTestId("tank-fix");
    expect(fix.textContent).toContain("Swap on every bite.");
    expect(fix.textContent).toContain("charged to no one");
  });

  it("draws the holders' defensives, those with most swings first, up to the served limit", () => {
    expect(tankExtras({ ...tanks, limits: { ...tanks.limits, holders: 4 } }).holders).toEqual(["Bo", "Ann"]);
    expect(tankExtras(tanks).hits).toEqual([
      { ref: "ev:A:1:event:7", tMs: 1_000, mechanicId: "bite", name: "Bite", player: "Bo", stacks: 2, past: true, up: [] },
    ]);
  });

  it("draws no chart when the log shows nobody holding a boss", () => {
    served.tanks = { ...tanks, threat_read: false, bosses: [], rules: [], hits: [], moments: [], answer: say("Nobody.") };
    show(<TanksPage />);
    expect(screen.getByTestId("tanks-answer").textContent).toBe("Nobody.");
    expect(screen.queryByTestId("section-tanks")).toBeNull();
  });
});
