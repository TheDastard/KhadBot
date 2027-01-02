import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";

import { MarkerTip, castSpan, deathsInCluster, tipIsCard } from "./marker-tip";
import { buildTimeline } from "../marker-build";
import type { MechanicMark } from "../markers";
import type { PullTimelineData } from "../queries";

const evidence = vi.hoisted(() => ({ data: undefined as unknown, refs: [] as Array<string | null> }));
vi.mock("@/components/pull/queries", () => ({
  useEvidence: (ref: string | null) => {
    evidence.refs.push(ref);
    return { data: evidence.data };
  },
}));
// Every player has a class, so a name drawn with PlayerName carries `data-class` and a colour.
vi.mock("@/lib/queries", () => ({
  usePlayers: (code?: string) => ({
    data: code ? { players: ["Alpha", "Bravo", "Kouw"].map((name) => ({ name, class_name: "Priest" })) } : undefined,
  }),
  useSpellIcons: () => ({ data: undefined }),
}));
vi.mock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));

const R = "ev:T:1";
const MECH = `${R}:mech:m`;
const data: PullTimelineData = {
  pull_key: "T:1",
  ref: `${R}:pull`,
  duration_ms: 100_000,
  cutoff_ms: null,
  phases: [],
  deaths: [
    { t_ms: 19_000, name: "Early", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
    { t_ms: 30_500, name: "Kouw", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
    { t_ms: 31_000, name: "Mekerakesh", after_cutoff: false, ref: `${R}:death:3`, personals_ready: [] },
    { t_ms: 31_100, name: "Late", after_cutoff: false, ref: `${R}:death:4`, personals_ready: [] },
  ],
  mechanics: [
    { mechanic_id: "m", name: "Mech", cluster: 1, t_ms: 10_000, end_ms: 11_000, hits: 3, failures: 0, failed_players: [], blame_state: null, ref: MECH },
    { mechanic_id: "m", name: "Mech", cluster: 2, t_ms: 30_000, end_ms: 31_000, hits: 5, failures: 2, failed_players: [], blame_state: null, ref: MECH },
  ],
  cooldowns: [],
  windows: [],
  burns: [],
  failures: [],
  dispels: [],
  damage_taken_per_s: [],
  tank_holds: [], taunts: [], healing_per_s: [],
};

const model = buildTimeline(data);
const second = model.rows[0]!.marks[1]!;
const first = model.rows[0]!.marks[0]!;

const record = {
  kind: "mech",
  ref: MECH,
  record: {
    mechanic_id: "m",
    cluster_rows: [
      { cluster: 1, t_ms: 10_000, end_ms: 11_000, hits: 3, failures: 0, damage: 900, players: 3, phase_id: null, failed_players: [] },
      {
        cluster: 2,
        t_ms: 30_000,
        end_ms: 31_000,
        hits: 5,
        failures: 2,
        damage: 1_234_567,
        players: 5,
        phase_id: null,
        failed_players: ["Alpha", "Bravo"],
      },
    ],
  },
};

const facts: MechanicFacts = {
  id: "m",
  name: "Mech",
  description: "A mechanic the file describes.",
  failureSummary: null,
  abilityIds: [],
  iconAbilityId: null,
  kind: "avoidable",
  severity: "high",
};

function show(m: MechanicMark, withFacts = true) {
  const { container } = render(
    <MarkerTip marker={m} code="T" context={{ mechanic: withFacts ? facts : undefined, deaths: model.deaths }} />,
  );
  return container;
}

beforeEach(() => {
  evidence.data = undefined;
  evidence.refs = [];
});
afterEach(cleanup);

describe("deathsInCluster", () => {
  it("keeps the deaths inside the cluster's window, ends included", () => {
    expect(deathsInCluster(second, model.deaths).map((d) => d.player)).toEqual(["Kouw", "Mekerakesh"]);
    expect(deathsInCluster(first, model.deaths)).toEqual([]);
  });
});

describe("MarkerTip for a mechanic marker", () => {
  it("asks for the mechanic's evidence by its ref", () => {
    show(second);
    expect(evidence.refs).toContain(MECH);
  });

  it("shows the cluster number and the deaths before the evidence arrives", () => {
    const tip = show(second);
    const text = tip.textContent ?? "";
    expect(text).toContain("Cluster 2 of 2");
    expect(text).toContain("Died: Kouw (death 2), Mekerakesh (death 3)");
    expect(text).not.toContain("Early");
    expect(text).not.toContain("Late");
    expect(text).not.toContain("damage taken");
    expect(text).not.toContain("Failed:");
    expect(text).toContain("Click to open");
  });

  it("adds the damage and who failed once the evidence has arrived", () => {
    evidence.data = record;
    const tip = show(second);
    expect(tip.querySelector("[data-cluster-line]")?.textContent).toBe("Cluster 2 of 2 · 1,234,567 damage taken");
    expect(tip.querySelector("[data-failed-line]")?.textContent).toBe("Failed: Alpha, Bravo");
  });

  it("leaves out who failed and who died when no one did", () => {
    evidence.data = record;
    const tip = show(first);
    expect(tip.querySelector("[data-cluster-line]")?.textContent).toBe("Cluster 1 of 2 · 900 damage taken");
    expect(tip.querySelector("[data-failed-line]")).toBeNull();
    expect(tip.querySelector("[data-died-line]")).toBeNull();
  });

  it("adds the same lines to the compact tooltip without facts", () => {
    evidence.data = record;
    const tip = show(second, false);
    const text = tip.textContent ?? "";
    expect(text).toContain("Cluster 2 of 2 · 1,234,567 damage taken");
    expect(text).toContain("Failed: Alpha, Bravo");
    expect(text).toContain("Died: Kouw (death 2), Mekerakesh (death 3)");
  });

  it("says who was charged and where they were at the first hit, in words", () => {
    const tip = show({ ...second, failedPlayers: ["Kouw"], blameState: "beyond_reach" });
    expect(tip.querySelector("[data-failed-line]")?.textContent).toBe("Failed: Kouw");
    expect(tip.querySelector("[data-blame-line]")?.textContent).toBe("At the first hit: Beyond reach");
  });

  it("names the blame state on the compact tooltip too, with no one charged", () => {
    const tip = show({ ...second, blameState: "no_holder" }, false);
    expect(tip.querySelector("[data-blame-line]")?.textContent).toBe("At the first hit: No holder");
  });

  it("leaves out the blame line on a mechanic that doesn't blame per cluster", () => {
    expect(show(second).querySelector("[data-blame-line]")).toBeNull();
  });

  it("holds no links or buttons", () => {
    evidence.data = record;
    for (const withFacts of [true, false]) {
      const tip = show(second, withFacts);
      expect(tip.querySelector("a, button, [role=button], [role=link]")).toBeNull();
      cleanup();
    }
  });
});

describe("player names in marker tooltips", () => {
  // Every class colour falls under 4.5:1 on the ink tooltip (light, on --ink #1b2230: 2.7 to 3.0:1; dark, on
  // --ink #e7e7e4: 1.1 to 2.8:1), so names there keep the tooltip's text colour; the light card keeps class colours.
  const coloured = (tip: Element) => Array.from(tip.querySelectorAll("[data-class]")).map((el) => el.textContent);

  it("keep their class colour on the card", () => {
    evidence.data = record;
    expect(coloured(show(second))).toEqual(["Alpha", "Bravo"]);
  });

  it("stay in the text colour on the compact ink tooltip", () => {
    evidence.data = record;
    const tip = show(second, false);
    expect(tip.textContent).toContain("Failed: Alpha, Bravo");
    expect(coloured(tip)).toEqual([]);
    expect(tip.querySelector('[class*="text-cls-"]')).toBeNull();
  });

  it("stay in the text colour on a death marker's ink tooltip", () => {
    const death = model.deaths.find((d) => d.player === "Kouw")!;
    const { container } = render(<MarkerTip marker={death} code="T" />);
    expect(container.textContent).toContain("Death 2 · Kouw");
    expect(coloured(container)).toEqual([]);
  });
});

describe("MarkerTip for a cast", () => {
  type Cast = PullTimelineData["cooldowns"][number];
  const base: Omit<Cast, "t_ms" | "end_ms" | "ref"> = {
    spell_id: 102342,
    spell: "Ironbark",
    caster: "Alpha",
    category: "defensive",
    target: "external",
    role: null,
    recipient: "Kouw",
  };
  const castModel = buildTimeline({
    ...data,
    cooldowns: [
      { ...base, t_ms: 52_000, end_ms: 64_000, ref: `${R}:cd:102342:1` },
      { ...base, t_ms: 80_000, end_ms: null, recipient: null, ref: `${R}:cd:102342:2` },
    ],
  });
  const [withEnd, noEnd] = castModel.cooldowns;

  it("shows the recipient, when the effect ended and how long it lasted", () => {
    expect(castSpan(withEnd!)).toBe("0:52.0 – 1:04.0 · 12.0 s");
    const { container } = render(<MarkerTip marker={withEnd!} code="T" />);
    expect(container.querySelector("[data-cast-line]")?.textContent).toBe("Alpha → Kouw · use 1 of 2");
    expect(container.querySelector("[data-span-line]")?.textContent).toBe("0:52.0 – 1:04.0 · 12.0 s");
    expect(container.textContent).toContain("External defensive");
  });

  it("says the end is unknown when the payload has none", () => {
    const { container } = render(<MarkerTip marker={noEnd!} code="T" />);
    expect(container.querySelector("[data-cast-line]")?.textContent).toBe("Alpha · use 2 of 2");
    expect(container.querySelector("[data-span-line]")?.textContent).toBe("1:20.0 · end unknown");
  });
});

describe("MarkerTip availability cards", () => {
  const withLists: PullTimelineData = {
    ...data,
    deaths: [
      { t_ms: 20_000, name: "Kouw", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [{ spell_id: 642, spell_name: "Divine Shield", known_by: "talent" }] },
      { t_ms: 25_000, name: "Bravo", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
    ],
    windows: [
      {
        t_ms: 40_000,
        end_ms: 40_000,
        window_id: "rots",
        name: "Rage of the Shackled",
        occurrence: 2,
        covered: false,
        defensive_cooldowns_active: [],
        defensive_cooldowns_late: [],
        ready_unused: [
          { player: "Alpha", spell_id: 196718, spell_name: "Darkness", known_by: "talent" },
          { player: "Bravo", spell_id: 196718, spell_name: "Darkness", known_by: "cast" },
          ...["A", "B", "C", "D"].map((s, i) => ({ player: "Kouw", spell_id: i + 1, spell_name: `Spell ${s}`, known_by: "cast" as const })),
        ],
        spent_before: [
          { player: "Alpha", spell_id: 51052, spell_name: "Anti-Magic Zone", cast_ref: `${R}:cd:51052:1`, before_ms: 79_634, certainty: "exact" },
          { player: "Kouw", spell_id: 64843, spell_name: "Divine Hymn", cast_ref: `${R}:cd:64843:1`, before_ms: 79_358, certainty: "prompt" },
        ],
        ref: `${R}:win:rots:2`,
      },
      { t_ms: 60_000, end_ms: 60_000, window_id: "rots", name: "Rage of the Shackled", occurrence: 3, covered: true, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:rots:3` },
    ],
    burns: [
      {
        burn_id: "heart",
        name: "Venomous Heart",
        occurrence: 2,
        start_ms: 40_000,
        end_ms: 60_000,
        stakes: "critical",
        ref: `${R}:burn:heart:2`,
        offensives_used: [{ player: "Alpha", spell_id: 10060, spell_name: "Power Infusion", cast_ref: `${R}:cd:10060:1`, t_ms: 41_000 }],
        held: [{ player: "Bravo", spell_id: 191427, spell_name: "Metamorphosis", known_by: "baseline" }],
        spent_before: [{ player: "Kouw", spell_id: 31884, spell_name: "Avenging Wrath", cast_ref: `${R}:cd:31884:1`, before_ms: 40_030, certainty: "prompt" }],
      },
    ],
  };
  const m = buildTimeline(withLists);
  const [win, quietWin] = m.windows;
  const [readyDeath, quietDeath] = m.deaths;
  const burn = m.burns[0]!;

  it("are cards only when there is something to list", () => {
    expect(tipIsCard(win!)).toBe(true);
    expect(tipIsCard(quietWin!)).toBe(false);
    expect(tipIsCard(readyDeath!)).toBe(true);
    expect(tipIsCard(quietDeath!)).toBe(false);
    expect(tipIsCard(burn)).toBe(true);
  });

  it("group a window's ready cooldowns by spell, at most four, with class-coloured names", () => {
    const { container } = render(<MarkerTip marker={win!} code="A" context={{ phase: "Stage Two" }} />);
    const ready = container.querySelector("[data-tip-section=ready-unused]")!;
    expect(ready.textContent).toContain("Ready, not used · 6");
    expect(ready.textContent).toContain("Darkness · Alpha, Bravo");
    expect(ready.textContent).toContain("and 1 more");
    expect(ready.querySelector("[data-class=Priest]")).not.toBeNull();
    expect(container.textContent).toContain("0:40.0 · Stage Two");
    expect(container.textContent).toContain("Missed");
  });

  it("ask a window's prompts as questions apart from the spent ones, never in the failure colours", () => {
    const { container } = render(<MarkerTip marker={win!} code="A" />);
    const spent = container.querySelector("[data-tip-section=spent-before]")!;
    expect(spent.textContent).toContain("Anti-Magic Zone · Alpha 79.6 s before");
    expect(spent.textContent).not.toContain("Divine Hymn");
    const ask = container.querySelector("[data-tip-section=to-check]")!;
    expect(ask.textContent).toContain("To check · 1");
    expect(ask.textContent).toContain("Was Divine Hymn back for it? Kouw cast it 79.4 s before");
    expect(ask.querySelector("[data-ask-mark]")).not.toBeNull();
    expect(ask.outerHTML).not.toMatch(/text-bad|bg-bad/);
  });

  it("list a death's personals ready", () => {
    const { container } = render(<MarkerTip marker={readyDeath!} code="A" />);
    expect(container.querySelector("[data-tip-section=personals-ready]")!.textContent).toBe(
      "Personal ready, not usedDivine Shield · talent",
    );
  });

  it("keep the compact tooltip for a death with nothing ready", () => {
    const { container } = render(<MarkerTip marker={quietDeath!} code="A" />);
    expect(container.querySelector("[data-death-tip]")).toBeNull();
    expect(container.textContent).toContain("Death 2 · Bravo");
  });

  it("show a burn window's held, used and to-check offensives", () => {
    const { container } = render(<MarkerTip marker={burn} code="A" context={{ phase: "Stage Two" }} />);
    expect(container.textContent).toContain("0:40.0 – 1:00.0 · 20.0 s · Stage Two");
    expect(container.textContent).toContain("1 offensive cooldown used in it");
    expect(container.querySelector("[data-tip-stakes=critical]")!.textContent).toContain("Critical window");
    expect(container.querySelector("[data-tip-section=held]")!.textContent).toContain("Metamorphosis · Bravo");
    expect(container.querySelector("[data-tip-section=to-check]")!.textContent).toContain(
      "Was Avenging Wrath back when it opened? Kouw cast it 40.0 s before",
    );
  });

  it("ask about offensives held through an optimal burn window, never in the failure colours", () => {
    const optimal = buildTimeline({ ...withLists, burns: [{ ...withLists.burns[0]!, stakes: "optimal" }] }).burns[0]!;
    const { container } = render(<MarkerTip marker={optimal} code="A" />);
    expect(container.querySelector("[data-tip-stakes=optimal]")!.textContent).toContain("Optimal window");
    expect(container.querySelector("[data-tip-section=held]")).toBeNull();
    const ask = container.querySelector("[data-tip-section=held-to-check]")!;
    expect(ask.textContent).toContain("To check: held, ready the whole window · 1");
    expect(ask.querySelector("[data-ask-mark]")).not.toBeNull();
    expect(ask.outerHTML).not.toMatch(/text-bad|bg-bad|text-warn/);
  });
});
