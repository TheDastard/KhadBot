import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import type { EncounterNamesData } from "@/components/pull/queries";
import { TooltipProvider } from "@/components/ui/tooltip";

import { FrameContext } from "./frame";
import { currentEntry, resetOpenRequestForTests } from "./open-request";
import type { RecordOf } from "./parts";
import { BurnView, fromStart } from "./views/burn";
import { DeathView } from "./views/death";
import { EventView } from "./views/event";
import { MechanicView } from "./views/mechanic";
import { WindowView } from "./views/window";

vi.mock("next/navigation", () => ({
  usePathname: () => "/r/A/p/1",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/queries", () => ({
  usePlayers: () => ({ data: undefined }),
  useSpellIcons: () => ({ data: undefined }),
  usePullTimeline: () => ({
    data: {
      duration_ms: 300_000,
      phases: [
        { id: "p1", name: "One", start_ms: 0, end_ms: 150_000 },
        { id: "p2", name: "Two", start_ms: 150_000, end_ms: 300_000 },
      ],
    },
  }),
}));
vi.mock("@/components/pull/queries", () => ({
  useLazyOverview: () => ({
    data: {
      deaths: [
        { ref: "ev:A:1:death:3", name: "Fay", phase_id: "p1", mechanic_ids: ["rage"], t_ms: 75_600 },
        { ref: "ev:A:1:death:4", name: "Gus", phase_id: null, mechanic_ids: ["waves"], t_ms: 90_000 },
        { ref: "ev:A:1:death:5", name: "Hal", phase_id: null, mechanic_ids: ["rage"], t_ms: 242_300 },
      ],
      windows: [
        { ref: "ev:A:1:win:rots:1", window_id: "rots", occurrence: 1, t_ms: 135_500, covered: true, defensive_cooldowns_active: [357170, 196718], ready_unused: [] },
        { ref: "ev:A:1:win:rots:2", window_id: "rots", occurrence: 2, t_ms: 284_542, covered: false, defensive_cooldowns_active: [], ready_unused: [] },
        {
          ref: "ev:A:1:win:rots:3",
          window_id: "rots",
          occurrence: 3,
          t_ms: 573_700,
          covered: false,
          defensive_cooldowns_active: [],
          ready_unused: [{ player: "Novic", spell_id: 47788, spell_name: "Guardian Spirit", known_by: "cast" }],
        },
        { ref: "ev:A:1:win:other:1", window_id: "other", occurrence: 1, t_ms: 60_000, covered: true, defensive_cooldowns_active: [64843], ready_unused: [] },
      ],
    },
  }),
  useReportAbilities: () => ({
    data: {
      code: "A",
      abilities: [
        { id: 1301007, name: "Unchecked Rage", icon: null },
        { id: 1302000, name: "Venom", icon: null },
      ],
    },
  }),
}));

afterEach(cleanup);

const ENCOUNTER = {
  encounter_id: 1,
  difficulty: 4,
  difficulty_name: "heroic",
  encounter_name: "Boss",
  phases: { p1: { name: "Stage One: Start", short_name: "Stage One" } },
  mechanics: { rage: "Unchecked Rage", waves: "Caustic Waves" },
  mechanic_descriptions: { rage: "The boss hits the raid when nobody is in melee." },
  mechanic_verified: { rage: false, waves: true },
  mechanic_info: {
    rage: {
      ability_ids: [1301007, 1301009],
      icon_ability_id: 1301007,
      kind: "avoidable",
      severity: "high",
      failure_summary: "Every occurrence is a failure, charged to whoever last held the NPC's aggro.",
      fix: null,
    },
    waves: { ability_ids: [1301100], icon_ability_id: 1301100, kind: "avoidable", severity: "medium", failure_summary: null, fix: null },
  },
  damage_windows: {},
  burn_windows: {},
} as EncounterNamesData;
const names = buildNames(ENCOUNTER, undefined);

const MECH: RecordOf<"mech"> = {
  mechanic_id: "rage",
  ref: "ev:A:1:mech:rage",
  hits: 40,
  failures: 2,
  clusters: 2,
  damage_taken: 4_812_330,
  deaths_in_window: 1,
  failures_by_player: { Ana: 1, Bob: 1 },
  cluster_rows: [
    {
      cluster: 1,
      event_ref: "ev:A:1:event:812",
      t_ms: 72_400,
      end_ms: 72_900,
      hits: 20,
      failures: 1,
      damage: 1,
      players: 20,
      phase_id: "p1",
      failed_players: [],
      blamed: "Ana",
      blame_state: "beyond_reach",
      blame_dist_yd: 26.8,
      blame_reach_yd: 21,
    },
    {
      cluster: 2,
      event_ref: "ev:A:1:event:2930",
      t_ms: 242_100,
      end_ms: 242_400,
      hits: 20,
      failures: 1,
      damage: 1,
      players: 20,
      phase_id: "p1",
      failed_players: [],
      blamed: "Bob",
      blame_state: "dead",
    },
  ],
  failure_rows: [
    { failure: 1, event_ref: "ev:A:1:event:1500", t_ms: 120_300, player: "Cy", target: "Cy" },
    { failure: 2, event_ref: "ev:A:1:event:2100", t_ms: 180_000, player: null, target: "Dee" },
  ],
};

function renderIn(node: React.ReactNode) {
  return render(<TooltipProvider>{node}</TooltipProvider>);
}

describe("MechanicView", () => {
  it("lists the mechanic's abilities as Wowhead links with their IDs", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const list = screen.getByTestId("mechanic-abilities");
    const links = within(list).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "https://www.wowhead.com/spell=1301007",
      "https://www.wowhead.com/spell=1301009",
    ]);
    expect(links[0]!.textContent).toBe("Unchecked Rage");
    expect(links[1]!.textContent).toBe("Spell 1301009");
    expect(list.textContent).toContain("1301009");
  });

  it("says what it is, how failures count, and draws the blame context", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(screen.getByText("The boss hits the raid when nobody is in melee.")).toBeTruthy();
    expect(screen.getByTestId("mechanic-rule").textContent).toContain("last held the NPC's aggro");
    expect(screen.getByText("Avoidable")).toBeTruthy();
    expect(screen.getByText("Severity high")).toBeTruthy();
    expect(screen.getByText(/Mechanic not yet verified/)).toBeTruthy();
    const clusters = screen.getByRole("region", { name: "Clusters" });
    expect(within(clusters).getByText("Charged to")).toBeTruthy();
    expect(within(clusters).getByText("Beyond reach")).toBeTruthy();
    expect(within(clusters).getByText("26.8 yd of 21")).toBeTruthy();
    expect(within(clusters).getByText("Dead")).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "Failures by player" })).getAllByRole("listitem")).toHaveLength(2);
  });

  it("chips each cluster's start time to its first hit", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const rows = within(screen.getByRole("region", { name: "Clusters" })).getAllByRole("row").slice(1);
    const chips = rows.map((r) => within(r).getByRole("link", { name: /open evidence ev:A:1:event:/ }));
    expect(chips.map((c) => c.textContent)).toEqual(["1:12.4", "4:02.1"]);
    expect(chips.map((c) => c.getAttribute("data-ref"))).toEqual(["ev:A:1:event:812", "ev:A:1:event:2930"]);
    expect(new URL(chips[0]!.getAttribute("href")!, "http://x").searchParams.get("ref")).toBe("ev:A:1:event:812");
    expect(rows[0]!.textContent).toContain("1:12.4–1:12.9");
  });

  it("chips the deaths in its window, from the overview", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const deaths = within(screen.getByTestId("mechanic-deaths")).getAllByRole("link");
    expect(deaths.map((d) => d.textContent)).toEqual(["Stage One · death 3 · Fay", "death 5 · Hal"]);
    expect(deaths.every((d) => !d.hasAttribute("data-in-cluster"))).toBe(true);
  });

  it("lays out in two columns from 720 px of its own width, one below", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const left = screen.getByTestId("mechanic-left");
    const right = screen.getByTestId("mechanic-right");
    const grid = left.parentElement!;
    expect(grid).toBe(right.parentElement);
    expect(grid.parentElement!.classList.contains("@container")).toBe(true);
    expect(grid.className).toContain("grid-cols-1");
    expect(grid.className).toContain("@[720px]:grid-cols-2");
    expect(within(left).getByTestId("mechanic-rule")).toBeTruthy();
    expect(within(left).getByRole("list", { name: "Failures by player" })).toBeTruthy();
    expect(within(right).getByRole("region", { name: "Clusters" })).toBeTruthy();
    expect(within(right).getByTestId("mechanic-deaths")).toBeTruthy();
  });

  it("heads each table's columns, the clusters' by whether anyone is blamed", () => {
    const heads = (name: string) =>
      within(screen.getByRole("region", { name })).getAllByRole("columnheader").map((h) => h.textContent);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(heads("Clusters")).toEqual(["#", "Time", "Hits", "Fail", "Charged to", "At the hit"]);
    expect(heads("Failures outside clusters")).toEqual(["#", "Time", "Charged to", "On"]);
    cleanup();
    const cluster_rows = MECH.cluster_rows.map((c) => ({ ...c, blamed: null, blame_state: null, failed_players: ["Ana", "Bob"] }));
    renderIn(<MechanicView record={{ ...MECH, cluster_rows }} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(heads("Clusters")).toEqual(["#", "Time", "Hits", "Fail", "Failed"]);
    expect(within(screen.getByRole("region", { name: "Clusters" })).getAllByRole("row")[1]!.textContent).toContain("Ana, Bob");
  });

  it("highlights no cluster without ?c=", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(document.querySelector("tr[aria-current]")).toBeNull();
  });
});

describe("MechanicView failures outside clusters", () => {
  afterEach(() => window.history.replaceState(null, "", "/r/A/p/1"));

  it("lists each with its time opening its own log row, who it is charged to and whom it landed on", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const table = screen.getByRole("region", { name: "Failures outside clusters" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.getAttribute("data-failure"))).toEqual(["1", "2"]);
    const chip = within(rows[1]!).getByRole("link", { name: "3:00.0: open evidence ev:A:1:event:2100" });
    expect(decodeURIComponent(chip.getAttribute("href")!)).toContain("ref=ev:A:1:event:2100");
    expect(rows[1]!.textContent).toContain("—");
    expect(rows[0]!.textContent).toContain("Cy");
  });

  it("is left out when every failure is a hit", () => {
    renderIn(<MechanicView record={{ ...MECH, failure_rows: [] }} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(screen.queryByTestId("mechanic-failures")).toBeNull();
  });

  it("opened at a failure, highlights its row", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&f=2`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const row = document.querySelector('tr[data-failure="2"]')!;
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(document.querySelector('tr[data-cluster][aria-current]')).toBeNull();
    expect(screen.getByText("Failures outside clusters · opened at failure 2")).toBeTruthy();
  });
});

describe("MechanicView strip", () => {
  afterEach(() => window.history.replaceState(null, "", "/r/A/p/1"));

  it("draws the phases, a tick per cluster and a diamond per failure outside clusters, each named", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const strip = screen.getByRole("group", { name: "Where on the pull" });
    expect(Array.from(strip.querySelectorAll("[data-strip-phase]")).map((p) => p.getAttribute("data-strip-phase"))).toEqual([
      "p1",
      "p2",
    ]);
    const ticks = within(strip).getAllByRole("button");
    expect(ticks.map((t) => t.getAttribute("aria-label"))).toEqual([
      "Cluster 1, 1:12.4, 1 failure",
      "Cluster 2, 4:02.1, 1 failure",
      "Failure 1 outside clusters, 2:00.3, charged to Cy",
      "Failure 2 outside clusters, 3:00.0, on Dee",
    ]);
    expect(ticks[3]!.style.left).toBe("60%");
    expect(ticks.every((t) => t.getAttribute("aria-pressed") === "false")).toBe(true);
  });

  it("focuses a tick's row when pressed, and outlines the focused one", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    fireEvent.click(screen.getByRole("button", { name: /^Failure 2 outside clusters/ }));
    let params = new URLSearchParams(window.location.search);
    expect([params.get("ref"), params.get("c"), params.get("f")]).toEqual([MECH.ref, null, "2"]);
    const diamond = screen.getByRole("button", { name: /^Failure 2 outside clusters/ });
    expect(diamond.getAttribute("aria-pressed")).toBe("true");
    expect(diamond.className).toContain("outline-acc");
    expect(document.querySelector('tr[data-failure="2"]')!.getAttribute("aria-current")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: /^Cluster 1,/ }));
    params = new URLSearchParams(window.location.search);
    expect([params.get("c"), params.get("f")]).toEqual(["1", null]);
    expect(document.querySelector('tr[data-cluster="1"]')!.getAttribute("aria-current")).toBe("true");
  });

  it("is one tab stop, at the focused tick, and the arrow keys walk the ticks in time order", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&f=1`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const ticks = within(screen.getByRole("group", { name: "Where on the pull" })).getAllByRole("button");
    expect(ticks.filter((t) => t.tabIndex === 0).map((t) => t.dataset.tick)).toEqual(["f1"]);
    const walk = (key: string) => {
      fireEvent.keyDown(document.activeElement!, { key });
      return (document.activeElement as HTMLElement).dataset.tick;
    };
    ticks.find((t) => t.dataset.tick === "f1")!.focus();
    expect([walk("ArrowRight"), walk("ArrowRight"), walk("ArrowRight"), walk("ArrowLeft"), walk("Home"), walk("End")]).toEqual(
      ["f2", "c2", "c2", "f2", "c1", "c2"],
    );
  });

  it("puts the first tick in time in the tab order when none is focused", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const ticks = within(screen.getByRole("group", { name: "Where on the pull" })).getAllByRole("button");
    expect(ticks.filter((t) => t.tabIndex === 0).map((t) => t.dataset.tick)).toEqual(["c1"]);
  });
});

describe("MechanicView opened at a cluster", () => {
  const scrolled = vi.fn();
  beforeEach(() => {
    scrolled.mockClear();
    Element.prototype.scrollIntoView = scrolled;
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&c=2`);
  });
  afterEach(() => {
    window.history.replaceState(null, "", "/r/A/p/1");
    // jsdom has no scrollIntoView; take the stub away again.
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  });

  it("highlights that cluster's row and scrolls it into view", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const row = document.querySelector('tr[data-cluster="2"]')!;
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(row.className).toContain("bg-acct");
    expect(row.querySelector("td")!.className).toContain("shadow-[inset_3px_0_0_var(--acc)]");
    expect(document.querySelector('tr[data-cluster="1"]')!.hasAttribute("aria-current")).toBe(false);
    expect(screen.getByText("Clusters · opened at cluster 2")).toBeTruthy();
    expect(scrolled).toHaveBeenCalledTimes(1);
    expect(scrolled.mock.contexts[0]).toBe(row);
  });

  it("outlines the deaths inside the cluster's window", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const deaths = within(screen.getByTestId("mechanic-deaths")).getAllByRole("link");
    const inside = deaths.filter((d) => d.getAttribute("data-in-cluster") === "true");
    expect(inside.map((d) => d.textContent)).toEqual(["death 5 · Hal · in cluster 2"]);
    expect(inside[0]!.className).toContain("outline-acc");
    expect(deaths[0]!.className).not.toContain("outline-acc");
  });

  it("scrolls to a failure's row, and on to a cluster's when the strip moves there", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&f=2`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(scrolled.mock.contexts).toEqual([document.querySelector('tr[data-failure="2"]')]);
    fireEvent.click(within(screen.getByRole("group", { name: "Where on the pull" })).getByRole("button", { name: /^Cluster 1,/ }));
    const row = document.querySelector('tr[data-cluster="1"]')!;
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(scrolled.mock.contexts[1]).toBe(row);
    expect(document.querySelector('tr[data-failure="2"]')!.hasAttribute("aria-current")).toBe(false);
  });

  it("ignores a c that names none of its clusters", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&c=9`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(document.querySelector("tr[aria-current]")).toBeNull();
    expect(scrolled).not.toHaveBeenCalled();
  });
});

describe("DeathView", () => {
  const DEATH: RecordOf<"death"> = {
    ref: "ev:A:1:death:3",
    actor_id: 7,
    name: "Fay",
    t_ms: 75_600,
    after_cutoff: false,
    phase_id: "p1",
    killing_ability_id: 1301009,
    killing_ability_name: "Unchecked Rage",
    killer_name: "Boss",
    overkill: null,
    time_to_die_ms: null,
    window_ms: 10_000,
    window_damage: 1,
    window_self_damage: 0,
    window_healing: null,
    active_defensives: [],
    mechanic_ids: [],
    top_hits: [],
  };

  it("keeps the killing blow a Wowhead link and puts its mechanic's chip beside it", () => {
    renderIn(<DeathView record={DEATH} evidenceRef={DEATH.ref} code="A" fight={1} names={names} />);
    const spell = screen.getByRole("link", { name: "Unchecked Rage" });
    expect(spell.getAttribute("href")).toBe("https://www.wowhead.com/spell=1301009");
    const chip = screen.getByRole("link", { name: /^Unchecked Rage: open evidence ev:A:1:mech:rage$/ });
    expect(chip.parentElement).toBe(spell.closest("span")!.parentElement);
    // The spell link has no KhadBot tooltip; the chip does.
    act(() => chip.focus());
    const tip = document.querySelector("[data-mechanic-tip=rage]");
    expect(tip?.textContent).toContain("The boss hits the raid when nobody is in melee.");
    expect(spell.getAttribute("aria-describedby") ?? "").not.toContain(tip?.closest("[id]")?.id ?? "-");
  });
});

describe("DeathView personals", () => {
  const DEATH: RecordOf<"death"> = {
    ref: "ev:A:1:death:6",
    actor_id: 10,
    name: "Wilmer",
    t_ms: 482_058,
    after_cutoff: false,
    phase_id: null,
    killing_ability_id: null,
    killing_ability_name: null,
    overkill: null,
    time_to_die_ms: null,
    window_ms: 10_000,
    window_damage: 1,
    window_self_damage: 0,
    window_healing: null,
    active_defensives: [],
    mechanic_ids: [],
    top_hits: [],
  };

  it("lists the personals ready at the death and how the player knows each", () => {
    const record = { ...DEATH, personals_ready: [{ spell_id: 264735, spell_name: "Survival of the Fittest", known_by: "cast" as const }] };
    renderIn(<DeathView record={record} evidenceRef={record.ref} code="A" fight={1} names={names} />);
    const section = screen.getByRole("region", { name: "Personals ready, not used" });
    expect(section.textContent).toContain("Survival of the Fittest");
    expect(section.textContent).toContain("cast this pull");
  });

  it("lists short cooldowns apart from the other personals", () => {
    const record = { ...DEATH, short_personals_ready: [{ spell_id: 1966, spell_name: "Feint", known_by: "baseline" as const }] };
    renderIn(<DeathView record={record} evidenceRef={record.ref} code="A" fight={1} names={names} />);
    expect(screen.getByRole("region", { name: "Short cooldowns ready, not used" }).textContent).toContain("Feint");
    expect(screen.queryByRole("region", { name: "Personals ready, not used" })).toBeNull();
  });

  it("leaves the section out when nothing was ready", () => {
    renderIn(<DeathView record={DEATH} evidenceRef={DEATH.ref} code="A" fight={1} names={names} />);
    expect(screen.queryByRole("region", { name: "Personals ready, not used" })).toBeNull();
  });
});

describe("WindowView availability", () => {
  const WINDOW: RecordOf<"win"> = {
    ref: "ev:A:1:win:rots:2",
    window_id: "rots",
    occurrence: 2,
    t_ms: 284_542,
    end_ms: 304_574,
    defensive_cooldowns_active: [],
    covered: false,
    expected_defensive_cooldowns: 1,
    ready_unused: [
      { player: "Hugedonut", spell_id: 196718, spell_name: "Darkness", known_by: "talent" },
      { player: "Novic", spell_id: 47788, spell_name: "Guardian Spirit", known_by: "cast" },
    ],
    spent_before: [
      { player: "Talyssah", spell_id: 357170, spell_name: "Time Dilation", cast_ref: "ev:A:1:cd:357170:2", before_ms: 59_594, certainty: "exact" },
      { player: "Kindrella", spell_id: 64843, spell_name: "Divine Hymn", cast_ref: "ev:A:1:cd:64843:3", before_ms: 79_358, certainty: "prompt" },
    ],
  };

  it("lists ready, spent and to-check cooldowns in their own sections", () => {
    renderIn(<WindowView record={WINDOW} evidenceRef={WINDOW.ref} code="A" fight={1} names={names} />);
    const ready = screen.getByRole("region", { name: "Ready and not used" });
    expect(within(ready).getByText("Hugedonut")).toBeTruthy();
    expect(ready.textContent).toContain("talent");
    expect(ready.querySelector("[data-ready-mark]")).not.toBeNull();

    const spent = screen.getByRole("region", { name: "On cooldown from a cast before" });
    expect(spent.textContent).toContain("Time Dilation");
    expect(spent.textContent).toContain("59.6 s before");
    expect(within(spent).getByRole("link", { name: /^cast 3:44\.9: open evidence ev:A:1:cd:357170:2$/ })).toBeTruthy();
    expect(spent.textContent).not.toContain("Divine Hymn");

    const ask = screen.getByRole("region", { name: "To check" });
    expect(ask.textContent).toContain("Was Kindrella's Divine Hymn back for it? Cast 79.4 s before.");
    expect(ask.querySelector("[data-ask-mark]")).not.toBeNull();
  });

  it("never draws a prompt in the failure colours", () => {
    renderIn(<WindowView record={WINDOW} evidenceRef={WINDOW.ref} code="A" fight={1} names={names} />);
    const ask = screen.getByRole("region", { name: "To check" });
    expect(ask.innerHTML).not.toMatch(/text-bad|bg-bad|bg-badt/);
  });

  it("leaves out the lists that are empty", () => {
    renderIn(<WindowView record={{ ...WINDOW, ready_unused: [], spent_before: [] }} evidenceRef={WINDOW.ref} code="A" fight={1} names={names} />);
    for (const name of ["Ready and not used", "On cooldown from a cast before", "To check"]) {
      expect(screen.queryByRole("region", { name })).toBeNull();
    }
  });

  it("lists the window's other occurrences with their active raid cooldowns", () => {
    const spellNames = buildNames(ENCOUNTER, undefined, { 357170: "Time Dilation", 196718: "Darkness" });
    renderIn(<WindowView record={WINDOW} evidenceRef={WINDOW.ref} code="A" fight={1} names={spellNames} />);
    const others = screen.getByRole("region", { name: "Other occurrences" });
    const rows = Array.from(others.querySelectorAll(".grid"), (r) => r.textContent ?? "");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toContain("1 · 2:15.5");
    expect(rows[0]).toContain("Time Dilation, Darkness");
    expect(rows[0]).toContain("Covered");
    expect(rows[1]).toContain("3 · 9:33.7");
    expect(rows[1]).toContain("None");
    expect(rows[1]).toContain("1 ready");
    expect(rows[1]).toContain("Missed");
    expect(others.textContent).not.toContain("4:44.5");
    expect(others.textContent).not.toContain("Spell 64843");
  });
});

describe("BurnView", () => {
  const BURN: RecordOf<"burn"> = {
    ref: "ev:A:1:burn:venomous_heart:2",
    burn_id: "venomous_heart",
    occurrence: 2,
    start_ms: 284_542,
    end_ms: 304_574,
    stakes: "critical",
    offensives_used: [
      { player: "Dastard", spell_id: 114050, spell_name: "Ascendance", cast_ref: "ev:A:1:cd:114050:2", t_ms: 285_402 },
      { player: "Moombly", spell_id: 265187, spell_name: "Summon Demonic Tyrant", cast_ref: "ev:A:1:cd:265187:2", t_ms: 272_547 },
    ],
    held: [{ player: "Dean", spell_id: 191427, spell_name: "Metamorphosis", known_by: "baseline" }],
    spent_before: [
      { player: "Dastard", spell_id: 2825, spell_name: "Bloodlust", cast_ref: "ev:A:1:cd:2825:1", before_ms: 161_947, certainty: "exact" },
      { player: "Kouw", spell_id: 31884, spell_name: "Avenging Wrath", cast_ref: "ev:A:1:cd:31884:2", before_ms: 40_030, certainty: "prompt" },
    ],
  };
  const burnNames = buildNames({ ...ENCOUNTER, burn_windows: { venomous_heart: "Venomous Heart" } }, undefined);

  it("titles the occurrence and tags its span and how many were held", () => {
    renderIn(<BurnView record={BURN} evidenceRef={BURN.ref} code="A" fight={1} names={burnNames} />);
    expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("Venomous Heart · 2");
    expect(document.body.textContent).toContain("4:44.5 – 5:04.5");
    expect(document.body.textContent).toContain("1 held");
    expect(document.body.textContent).toContain("Critical window");
    expect(document.body.textContent).toContain("Missing this window wipes the raid");
  });

  it("lists offensives held through an optimal window as questions", () => {
    const optimal = { ...BURN, stakes: "optimal" as const };
    renderIn(<BurnView record={optimal} evidenceRef={BURN.ref} code="A" fight={1} names={burnNames} />);
    expect(document.body.textContent).toContain("Optimal window");
    expect(document.body.textContent).toContain("1 to check");
    expect(screen.queryByRole("region", { name: "Held" })).toBeNull();
    const ask = screen.getByRole("region", { name: "To check: held" });
    expect(ask.textContent).toContain("Metamorphosis");
    expect(ask.querySelector("[data-ask-mark]")).not.toBeNull();
    expect(ask.innerHTML).not.toMatch(/text-bad|bg-bad|text-warn/);
  });

  it("lists held, spent, to-check and used offensives, used in cast order from the start", () => {
    renderIn(<BurnView record={BURN} evidenceRef={BURN.ref} code="A" fight={1} names={burnNames} />);
    expect(screen.getByRole("region", { name: "Held" }).textContent).toContain("Metamorphosis");
    expect(screen.getByRole("region", { name: "On cooldown from a cast before" }).textContent).toContain("Bloodlust");
    const ask = screen.getByRole("region", { name: "To check" });
    expect(ask.textContent).toContain("Was Kouw's Avenging Wrath back when the window opened? Cast 40.0 s before.");
    const used = screen.getByRole("region", { name: "Used" });
    expect(used.textContent!.indexOf("−12.0 s")).toBeLessThan(used.textContent!.indexOf("+0.9 s"));
  });

  it("its times open their moment with the record, and are plain text in another pull's record", () => {
    const { unmount } = renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    // A cluster's time is a chip for its first hit, not a moment.
    expect(document.querySelector("[data-time-link]")).toBeNull();
    unmount();
    window.history.replaceState(null, "", "/r/A/p/1");
    const view = <BurnView record={BURN} evidenceRef={BURN.ref} code="A" fight={1} names={names} />;
    const here = renderIn(view);
    fireEvent.click(document.querySelector("[data-time-link]")!);
    const params = new URLSearchParams(window.location.search);
    expect([params.get("ref"), params.get("t")]).toEqual([BURN.ref, String(BURN.start_ms)]);
    expect(currentEntry()).toMatchObject({ view: "replay", ref: BURN.ref, tMs: BURN.start_ms });
    here.unmount();
    resetOpenRequestForTests();
    renderIn(<FrameContext.Provider value={{ ofThisPull: false }}>{view}</FrameContext.Provider>);
    expect(document.querySelector("[data-time-link]")).toBeNull();
    window.history.replaceState(null, "", "/r/A/p/1");
  });

  it("names a burn window the encounter file doesn't by its ID", () => {
    renderIn(<BurnView record={BURN} evidenceRef={BURN.ref} code="A" fight={1} names={names} />);
    expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("Venomous heart · 2");
  });
});

describe("fromStart", () => {
  it("times a cast from the window's start", () => {
    expect(fromStart(272_547, 284_542)).toBe("−12.0 s");
    expect(fromStart(285_402, 284_542)).toBe("+0.9 s");
  });
});

describe("EventView", () => {
  const DISPEL: RecordOf<"event"> = {
    ref: "ev:A:1:event:512",
    seq: 512,
    t_ms: 61_250,
    type: "dispel",
    source: "Hal",
    target: "Ann",
    ability: "Purify",
    ability_id: 527,
    extra_ability_id: 1302000,
  };

  it("names the aura a dispel removed from the report's abilities, with its ID", () => {
    renderIn(<EventView record={DISPEL} evidenceRef={DISPEL.ref} code="A" fight={1} names={names} />);
    const row = screen.getByText("Dispelled").nextElementSibling as HTMLElement;
    const link = within(row).getByRole("link");
    expect(link.getAttribute("href")).toBe("https://www.wowhead.com/spell=1302000");
    expect(link.textContent).toBe("Venom");
    expect(row.textContent).toContain("1302000");
  });

  it("names an interrupted cast by ID when the report has no name, and draws no row without an extra ability", () => {
    const interrupt = { ...DISPEL, type: "interrupt", extra_ability_id: 1309999 };
    renderIn(<EventView record={interrupt} evidenceRef={interrupt.ref} code="A" fight={1} names={names} />);
    expect(within(screen.getByText("Interrupted").nextElementSibling as HTMLElement).getByRole("link").textContent).toBe("Spell 1309999");
    cleanup();
    renderIn(<EventView record={{ ...DISPEL, extra_ability_id: undefined }} evidenceRef={DISPEL.ref} code="A" fight={1} names={names} />);
    expect(screen.queryByText("Dispelled")).toBeNull();
  });
});
