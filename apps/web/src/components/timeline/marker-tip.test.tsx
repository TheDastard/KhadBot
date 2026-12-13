import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";

import { MarkerTip, castSpan, deathsInCluster } from "./marker-tip";
import { buildTimeline, type MechanicMark } from "./markers";
import type { PullTimelineData } from "./queries";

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
    { mechanic_id: "m", name: "Mech", cluster: 1, t_ms: 10_000, end_ms: 11_000, hits: 3, failures: 0, ref: MECH },
    { mechanic_id: "m", name: "Mech", cluster: 2, t_ms: 30_000, end_ms: 31_000, hits: 5, failures: 2, ref: MECH },
  ],
  cooldowns: [],
  windows: [],
  burns: [],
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
