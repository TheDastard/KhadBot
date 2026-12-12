import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { TooltipProvider } from "@/components/ui/tooltip";

import { buildTimeline } from "./markers";
import type { PullTimelineData } from "./queries";
import TimelineChart from "./timeline-chart";

const spellIcons = vi.hoisted(() => ({ data: undefined as { icons: Record<string, string> } | undefined }));
vi.mock("@/lib/queries", () => ({ usePlayers: () => ({ data: undefined }), useSpellIcons: () => spellIcons }));
vi.mock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));
// A mechanic marker's tooltip asks for the mechanic's evidence; here it never arrives.
vi.mock("@/components/pull/queries", () => ({ useEvidence: () => ({ data: undefined }) }));

afterEach(cleanup);

const R = "ev:T:1";
const data: PullTimelineData = {
  pull_key: "T:1",
  ref: `${R}:pull`,
  duration_ms: 100_000,
  cutoff_ms: null,
  phases: [],
  deaths: [
    { t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1` },
    { t_ms: 50_000, name: "Bbb", after_cutoff: false, ref: `${R}:death:2` },
  ],
  mechanics: [
    { mechanic_id: "m", name: "Mech", cluster: 1, t_ms: 30_000, end_ms: 31_000, hits: 1, failures: 1, ref: `${R}:mech:m` },
  ],
  cooldowns: [{ t_ms: 40_000, spell_id: 1, spell: "Spell", caster: "C", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:1:1` }],
  windows: [],
};

function setup(selectedRef: string | null = null) {
  const onSelect = vi.fn();
  const onZoomAround = vi.fn();
  render(
    <TooltipProvider>
      <TimelineChart
        code="T"
        model={buildTimeline(data)}
        durationMs={data.duration_ms}
        cutoffMs={null}
        phases={[]}
        selectedRef={selectedRef}
        zoom={null}
        onSelect={onSelect}
        onZoom={vi.fn()}
        onZoomAround={onZoomAround}
      />
    </TooltipProvider>,
  );
  return { onSelect, onZoomAround, group: screen.getByRole("group", { name: "Timeline markers" }) };
}

const markers = () => screen.getAllByRole("button", { pressed: false });

describe("TimelineChart keyboard", () => {
  it("is one tab stop", () => {
    setup();
    const stops = markers().filter((b) => b.tabIndex === 0);
    expect(stops).toHaveLength(1);
    expect(stops[0]!.getAttribute("aria-label")).toMatch(/^Death 1/);
  });

  it("steps through markers in time order across lanes", () => {
    const { group } = setup();
    const first = markers().find((b) => b.tabIndex === 0)!;
    act(() => first.focus());
    const seen: string[] = [first.getAttribute("aria-label")!];
    for (let i = 0; i < 3; i++) {
      fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
      seen.push(document.activeElement!.getAttribute("aria-label")!);
    }
    expect(seen.map((s) => s.split(",")[0])).toEqual(["Death 1", "Mech", "Spell", "Death 2"]);
    fireEvent.keyDown(group, { key: "ArrowLeft" });
    expect(document.activeElement!.getAttribute("aria-label")).toMatch(/^Spell/);
  });

  it("selects on click, clears on Escape and zooms on Z", () => {
    const { onSelect, onZoomAround } = setup();
    const death2 = screen.getByRole("button", { name: /^Death 2/ });
    fireEvent.click(death2);
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:death:2`);
    act(() => death2.focus());
    fireEvent.keyDown(death2, { key: "z" });
    expect(onZoomAround).toHaveBeenCalledWith(50_000);
    fireEvent.keyDown(death2, { key: "Escape" });
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });

  it("selects a mechanic marker with its cluster number, other markers with the ref alone", () => {
    const twoClusters: PullTimelineData = {
      ...data,
      mechanics: [
        ...data.mechanics,
        { mechanic_id: "m", name: "Mech", cluster: 2, t_ms: 60_000, end_ms: 61_000, hits: 1, failures: 0, ref: `${R}:mech:m` },
      ],
    };
    const onSelect = vi.fn();
    render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(twoClusters)}
          durationMs={data.duration_ms}
          cutoffMs={null}
          phases={[]}
          selectedRef={null}
          zoom={null}
          onSelect={onSelect}
          onZoom={vi.fn()}
          onZoomAround={vi.fn()}
        />
      </TooltipProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /^Mech, 1:00\.0/ }));
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:mech:m`, 2);
    const first = screen.getByRole("button", { name: /^Mech, 0:30\.0/ });
    fireEvent.click(first);
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:mech:m`, 1);
    fireEvent.click(screen.getByRole("button", { name: /^Death 1/ }));
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:death:1`);
    expect(onSelect.mock.lastCall).toHaveLength(1);
  });

  it("marks the selection apart from focus", () => {
    setup(`${R}:death:2`);
    expect(screen.getByRole("button", { name: /^Death 2/ }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: /^Death 2/ }).tabIndex).toBe(0);
  });

  it("mirrors the markers in a list in the same order, once it is open", () => {
    setup();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    const details = screen.getByText(/^Markers as a list/).closest("details")!;
    act(() => {
      details.open = true;
      details.dispatchEvent(new Event("toggle"));
    });
    const items = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(items[0]).toContain("Death 1");
    expect(items).toHaveLength(4);
  });
});

describe("TimelineChart mechanic tooltips", () => {
  const facts = (id: string): MechanicFacts => ({
    id,
    name: "Mech",
    description: "A mechanic the file describes.",
    failureSummary: "Every hit is a failure, charged to the player hit.",
    abilityIds: [1301007],
    iconAbilityId: 1301007,
    kind: "avoidable",
    severity: "high",
  });

  function setupWith() {
    render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(data)}
          durationMs={data.duration_ms}
          cutoffMs={null}
          phases={[{ id: "p1", name: "Stage One", start_ms: 0, end_ms: 100_000 }]}
          selectedRef={null}
          zoom={null}
          onSelect={vi.fn()}
          onZoom={vi.fn()}
          onZoomAround={vi.fn()}
          mechanics={facts}
        />
      </TooltipProvider>,
    );
  }

  it("gives the lane label KhadBot's compact tooltip on focus", () => {
    setupWith();
    const label = document.querySelector("[data-lane-label=m]")!;
    const name = label.querySelector<HTMLElement>("[tabindex='0']")!;
    expect(name.textContent).toBe("Mech");
    expect(label.querySelector("[data-icon-ability-id='1301007']")).not.toBeNull();
    act(() => name.focus());
    const tip = document.querySelector("[data-slot=tooltip-content] [data-mechanic-tip=m]");
    expect(tip?.textContent).toContain("Every hit is a failure");
    expect(tip?.querySelector("a")).toBeNull();
  });

  it("shows the mechanic's card on a marker, with the occurrence and no links", () => {
    setupWith();
    const marker = screen.getByRole("button", { name: /^Mech,/ });
    act(() => marker.focus());
    const card = document.getElementById("timeline-marker-tip")!;
    expect(card.className).toContain("bg-s1");
    expect(card.textContent).toContain("A mechanic the file describes.");
    expect(card.textContent).toContain("Severity high");
    expect(card.textContent).toContain("0:30.0 – 0:31.0 · Stage One");
    expect(card.querySelector("a")).toBeNull();
  });

  it("keeps the compact marker tooltip without facts", () => {
    setup();
    const marker = screen.getByRole("button", { name: /^Mech,/ });
    act(() => marker.focus());
    const tip = document.getElementById("timeline-marker-tip")!;
    expect(tip.className).toContain("bg-ink");
    expect(tip.textContent).toContain("1 hit");
  });
});

describe("TimelineChart cooldown icons", () => {
  const cooldown = () => screen.getByRole("button", { name: /^Spell,/ });

  it("shows the spell's initials without an icon", () => {
    spellIcons.data = undefined;
    setup();
    expect(cooldown().dataset.art).toBe("fallback");
    expect(cooldown().dataset.initials).toBe("SP");
    expect(cooldown().querySelector("img")).toBeNull();
  });

  it("draws the spell's icon from the listing on the API's origin, and the initials again when it fails to load", () => {
    spellIcons.data = { icons: { "1": "/v1/art/files/135928.png?v=ab" } };
    setup();
    const img = cooldown().querySelector("img")!;
    expect(img.getAttribute("src")).toBe("http://localhost:8000/v1/art/files/135928.png?v=ab");
    expect(img.getAttribute("alt")).toBe("");
    expect(cooldown().dataset.art).toBe("image");
    act(() => {
      fireEvent.error(img);
    });
    expect(cooldown().dataset.art).toBe("fallback");
    expect(cooldown().querySelector("img")).toBeNull();
    spellIcons.data = undefined;
  });
});

describe("TimelineChart death lane", () => {
  it("stacks crowded deaths into rows so each has its own target", () => {
    const crowded: PullTimelineData = {
      ...data,
      deaths: [
        { t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1` },
        { t_ms: 20_100, name: "Bbb", after_cutoff: false, ref: `${R}:death:2` },
        { t_ms: 20_200, name: "Ccc", after_cutoff: true, ref: `${R}:death:3` },
      ],
    };
    render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(crowded)}
          durationMs={crowded.duration_ms}
          cutoffMs={null}
          phases={[]}
          selectedRef={null}
          zoom={null}
          onSelect={vi.fn()}
          onZoom={vi.fn()}
          onZoomAround={vi.fn()}
        />
      </TooltipProvider>,
    );
    const deaths = screen.getAllByRole("button", { name: /^Death \d/ });
    expect(deaths.map((b) => b.dataset.row)).toEqual(["0", "1", "2"]);
    const tops = deaths.map((b) => parseFloat(b.style.top));
    expect(new Set(tops).size).toBe(3);
    // Rows don't overlap: each is at least the previous one's height further down.
    expect(tops[1]! - tops[0]!).toBeGreaterThanOrEqual(parseFloat(deaths[0]!.style.height));
  });

  it("keeps the single tall bar when no deaths crowd", () => {
    setup();
    const deaths = screen.getAllByRole("button", { name: /^Death \d/ });
    expect(deaths.map((b) => b.dataset.row)).toEqual(["0", "0"]);
    expect(deaths.map((b) => b.style.height)).toEqual(["34px", "34px"]);
  });
});
