import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { TooltipProvider } from "@/components/ui/tooltip";

import { buildTimeline } from "../marker-build";
import { MARKER_MOTION, yOf } from "../motion";
import type { PullTimelineData } from "../queries";
import { presetSettings } from "../channels";
import TimelineChart from "./timeline-chart";
import { saveChannels, R, data, setup, markers } from "./timeline-chart-fixtures.testing";

const spellIcons = vi.hoisted(() => ({ data: undefined as { icons: Record<string, string> } | undefined }));
vi.mock("@/lib/queries", () => ({ usePlayers: () => ({ data: undefined }), useSpellIcons: () => spellIcons }));
vi.mock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));
// A mechanic marker's tooltip asks for the mechanic's evidence; here it never arrives.
vi.mock("@/components/pull/queries", () => ({ useEvidence: () => ({ data: undefined }) }));

afterEach(cleanup);
beforeEach(() => saveChannels(presetSettings("everything")));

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

  it("drops a click once the URL moves on, so closing the detail window clears the selection", () => {
    const chart = (selectedRef: string | null) => (
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(data)}
          durationMs={data.duration_ms}
          cutoffMs={null}
          phases={[]}
          selectedRef={selectedRef}
          zoom={null}
          onSelect={vi.fn()}
          onZoom={vi.fn()}
          onZoomAround={vi.fn()}
        />
      </TooltipProvider>
    );
    const { rerender } = render(chart(null));
    const death2 = () => screen.getByRole("button", { name: /^Death 2/ });
    fireEvent.click(death2());
    expect(death2().getAttribute("aria-pressed")).toBe("true");
    rerender(chart(`${R}:death:2`)); // the URL catches up
    rerender(chart(null)); // the detail window closes and clears the ref
    expect(death2().getAttribute("aria-pressed")).toBe("false");
  });

  it("selects a mechanic marker with its cluster number, other markers with the ref alone", () => {
    const twoClusters: PullTimelineData = {
      ...data,
      mechanics: [
        ...data.mechanics,
        { mechanic_id: "m", name: "Mech", cluster: 2, t_ms: 60_000, end_ms: 61_000, hits: 1, failures: 1, failed_players: [], blame_state: null, ref: `${R}:mech:m` },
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
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:mech:m`, { c: 2 });
    const first = screen.getByRole("button", { name: /^Mech, 0:30\.0/ });
    fireEvent.click(first);
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:mech:m`, { c: 1 });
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

describe("TimelineChart motion", () => {
  /** The transition properties a motion-safe class list names. */
  const transitioned = (className: string) =>
    className
      .split(/\s+/)
      .filter((c) => c.startsWith("motion-safe:transition"))
      .join(" ");

  it("sets the shared timing on the chart's root, from the reader's first press, key or wheel in it", () => {
    setup();
    const root = screen.getByTestId("timeline-chart");
    // The first render (and what lands right after it) doesn't move.
    expect(root.style.getPropertyValue("--tl-motion-duration")).toBe("0ms");
    expect(root.style.getPropertyValue("--tl-motion-easing")).toBe("cubic-bezier(0.2, 0, 0, 1)");
    expect(root.hasAttribute("data-settled")).toBe(false);
    fireEvent.pointerDown(screen.getByRole("button", { name: "Mechanics" }));
    expect(root.style.getPropertyValue("--tl-motion-duration")).toBe("200ms");
    expect(root.hasAttribute("data-settled")).toBe(true);
    // A render after it keeps the timing.
    fireEvent.click(screen.getByRole("button", { name: "Survival" }));
    expect(root.style.getPropertyValue("--tl-motion-duration")).toBe("200ms");
  });

  it("starts the motion on a key or a wheel too", () => {
    setup();
    const root = screen.getByTestId("timeline-chart");
    fireEvent.wheel(screen.getByTestId("timeline-viewport"), { deltaY: 10 });
    expect(root.hasAttribute("data-settled")).toBe(true);
    cleanup();
    const { group } = setup();
    fireEvent.keyDown(group, { key: "ArrowRight" });
    expect(screen.getByTestId("timeline-chart").hasAttribute("data-settled")).toBe(true);
  });

  it("moves markers by transform only, so the zoom's x stays instant", () => {
    const { group } = setup();
    const ms = Array.from(group.querySelectorAll<HTMLElement>("[data-marker]"));
    expect(ms.length).toBeGreaterThan(0);
    for (const m of ms) {
      // A mechanic tick or badge sits on its (inner) row, which moves for it; it never moves by itself.
      if (m.dataset.lane === "mechanic") {
        expect(transitioned(m.className)).toBe("");
        continue;
      }
      expect(m.className).toContain(MARKER_MOTION);
      expect(transitioned(m.className)).toBe("motion-safe:transition-transform");
      expect(m.style.transform).toMatch(/^translateY\(/);
    }
  });

  it("grows the track's height with the rows, never its width, and the axis rides its foot", () => {
    const rect = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue({ left: 0, top: 0, width: 1000, height: 300, right: 1000, bottom: 300 } as DOMRect);
    try {
      setup();
      const track = screen.getByTestId("timeline-viewport").firstElementChild as HTMLElement;
      expect(transitioned(track.className)).toBe("motion-safe:transition-[height]");
      fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
      expect(track.style.width).toBe("125%");
      expect(transitioned(track.className)).not.toMatch(/width|all/);
      const axis = document.querySelector<HTMLElement>("[data-chart-axis]")!;
      const body = document.querySelector<HTMLElement>("[data-chart-body]")!;
      expect(axis.getAttribute("style")).toContain(`translateY(${parseFloat(body.style.height)}px)`);
      expect(transitioned(axis.className)).toBe("motion-safe:transition-[transform,height]");
      expect(transitioned(body.className)).toBe("motion-safe:transition-[height]");
    } finally {
      rect.mockRestore();
    }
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
    saveChannels({ ...presetSettings("everything"), mechanicsOpen: true });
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
        { t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
        { t_ms: 20_100, name: "Bbb", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
        { t_ms: 20_200, name: "Ccc", after_cutoff: true, ref: `${R}:death:3`, personals_ready: [] },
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
    const tops = deaths.map((b) => yOf(b));
    expect(new Set(tops).size).toBe(3);
    // Rows don't overlap: each is at least the previous one's height further down.
    expect(tops[1]! - tops[0]!).toBeGreaterThanOrEqual(parseFloat(deaths[0]!.style.height));
  });

  it("folds the wipe's deaths into one marker that opens and folds again", () => {
    const wiped: PullTimelineData = {
      ...data,
      deaths: [
        { t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
        { t_ms: 50_000, name: "Bbb", after_cutoff: true, ref: `${R}:death:2`, personals_ready: [] },
        { t_ms: 50_100, name: "Ccc", after_cutoff: true, ref: `${R}:death:3`, personals_ready: [] },
      ],
    };
    const chart = (selectedRef: string | null) => (
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(wiped)}
          durationMs={wiped.duration_ms}
          cutoffMs={50_000}
          phases={[]}
          selectedRef={selectedRef}
          zoom={null}
          onSelect={vi.fn()}
          onZoom={vi.fn()}
          onZoomAround={vi.fn()}
        />
      </TooltipProvider>
    );
    const { rerender } = render(chart(null));
    const deathNames = () => screen.getAllByRole("button", { name: /^Death \d/ }).map((b) => b.getAttribute("aria-label"));
    expect(deathNames()).toHaveLength(1);
    const wipe = screen.getByRole("button", { name: /^Wipe: 2 deaths after the cutoff, 0:50\.0 to 0:50\.1/ });
    expect(wipe.getAttribute("aria-expanded")).toBe("false");
    expect(wipe.textContent).toBe("Wipe · 2 deaths");

    fireEvent.click(wipe);
    expect(deathNames()).toHaveLength(3);
    const fold = screen.getByRole("button", { name: /Fold them into one marker$/ });
    expect(fold.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(fold);
    expect(deathNames()).toHaveLength(1);

    // Selecting one of its deaths opens it, with no fold button until that death is let go.
    rerender(chart(`${R}:death:3`));
    expect(deathNames()).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /^Wipe:/ })).toBeNull();
    rerender(chart(null));
    expect(deathNames()).toHaveLength(1);
  });

  it("keeps the single tall bar when no deaths crowd", () => {
    setup();
    const deaths = screen.getAllByRole("button", { name: /^Death \d/ });
    expect(deaths.map((b) => b.dataset.row)).toEqual(["0", "0"]);
    expect(deaths.map((b) => b.style.height)).toEqual(["34px", "34px"]);
  });
});

describe("TimelineChart cooldown lanes", () => {
  type Cast = PullTimelineData["cooldowns"][number];
  const c = (over: Partial<Cast> & Pick<Cast, "t_ms" | "spell_id" | "spell" | "ref">): Cast => ({
    caster: "C",
    category: "defensive",
    target: "raid",
    role: null,
    end_ms: null,
    recipient: null,
    ...over,
  });
  const lanes: PullTimelineData = {
    ...data,
    deaths: [{ t_ms: 54_000, name: "Tank", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] }],
    windows: [
      { t_ms: 50_000, end_ms: 50_000, window_id: "w", name: "Pulse", occurrence: 1, covered: true, defensive_cooldowns_active: [97462], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:w:1` },
    ],
    cooldowns: [
      c({ t_ms: 2_000, spell_id: 2825, spell: "Bloodlust", caster: "Sham", category: "offensive", end_ms: 42_000, ref: `${R}:cd:2825:1` }),
      c({ t_ms: 45_000, spell_id: 97462, spell: "Rallying Cry", caster: "War", end_ms: 55_000, ref: `${R}:cd:97462:1` }),
      c({ t_ms: 70_000, spell_id: 62618, spell: "Power Word: Barrier", caster: "Pri", ref: `${R}:cd:62618:1` }),
      c({ t_ms: 52_000, spell_id: 102342, spell: "Ironbark", caster: "Dru", target: "external", recipient: "Tank", end_ms: 64_000, ref: `${R}:cd:102342:1` }),
      c({ t_ms: 10_000, spell_id: 1719, spell: "Recklessness", caster: "War", category: "offensive", target: "personal", end_ms: 22_000, ref: `${R}:cd:1719:1` }),
      c({ t_ms: 40_000, spell_id: 871, spell: "Shield Wall", caster: "Tank", target: "personal", end_ms: 48_000, ref: `${R}:cd:871:1` }),
      c({ t_ms: 30_000, spell_id: 29166, spell: "Innervate", caster: "Dru", category: "utility", target: "external", role: "mana", recipient: "Pri", ref: `${R}:cd:29166:1` }),
    ],
  };

  function draw(selectedRef: string | null = null) {
    const onSelect = vi.fn();
    const view = render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(lanes)}
          durationMs={lanes.duration_ms}
          cutoffMs={null}
          phases={[]}
          selectedRef={selectedRef}
          zoom={null}
          onSelect={onSelect}
          onZoom={vi.fn()}
          onZoomAround={vi.fn()}
        />
      </TooltipProvider>,
    );
    return { ...view, onSelect, group: screen.getByRole("group", { name: "Timeline markers" }) };
  }
  const cast = (name: RegExp) => screen.queryByRole("button", { name });

  it("draws raid defensives with a tail to the end of the effect and the caster after it", () => {
    draw();
    const rally = cast(/^Rallying Cry, War/)!;
    expect(rally.dataset.group).toBe("raid");
    expect(rally.querySelector("[data-tail]")).not.toBeNull();
    expect(rally.style.width).toBe("max(20px, 10%)");
    expect(rally.querySelector("[data-text]")?.getAttribute("data-text")).toBe("War");
    // No known end: an icon with no tail.
    const barrier = cast(/^Power Word: Barrier/)!;
    expect(barrier.querySelector("[data-tail]")).toBeNull();
    expect(barrier.style.width).toBe("20px");
  });

  it("labels an external with its caster and recipient", () => {
    draw();
    const ironbark = cast(/^Ironbark, Dru on Tank/)!;
    expect(ironbark.dataset.group).toBe("external");
    expect(ironbark.querySelector("[data-text]")?.getAttribute("data-text")).toBe("Dru → Tank");
  });

  it("draws Bloodlust as a labelled band, still a marker", () => {
    const { container } = draw();
    const lust = cast(/^Bloodlust, Sham/)!;
    expect(lust.dataset.group).toBe("band");
    expect(lust.dataset.text).toBe("Bloodlust");
    expect(screen.getByText("Raid buffs & Power Infusion")).toBeTruthy();
    // The SVG's shading waits for a measured width, which jsdom doesn't give.
    expect(container.querySelectorAll("[data-band]").length).toBeLessThanOrEqual(1);
  });

  it("offers the offensives toggle only while the Offensives channel is drawn", () => {
    saveChannels(presetSettings("survival"));
    draw();
    expect(screen.queryByRole("button", { name: "Offensives per player" })).toBeNull();
    expect(screen.getByRole("button", { name: "Every player's personals" })).toBeTruthy();
  });

  it("shades every row alike, so a row leaving changes no other row's shade", () => {
    const { container } = draw();
    const backgrounds = [...container.querySelectorAll<HTMLElement>("[aria-hidden] > .border-b")];
    expect(backgrounds.length).toBeGreaterThan(3);
    expect(backgrounds.every((b) => b.classList.contains("bg-s1") && !b.classList.contains("bg-s2"))).toBe(true);
  });

  it("folds offensives into the density strip until the toggle shows one row per caster", () => {
    draw();
    expect(cast(/^Recklessness/)).toBeNull();
    expect(screen.getByRole("img", { name: /^Offensive cooldowns active at once: at most 1/ })).toBeTruthy();
    const toggle = screen.getByRole("button", { name: "Offensives per player" });
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    expect(cast(/^Recklessness, War/)).not.toBeNull();
    expect(screen.queryByTestId("offensive-strip")).toBeNull();
    expect(document.querySelector("[data-offensive-row=War]")).not.toBeNull();
  });

  it("shows a dead player's personals when the death is selected, and everyone's with the toggle", () => {
    const { unmount } = draw();
    expect(cast(/^Shield Wall/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Every player's personals" }));
    expect(cast(/^Shield Wall, Tank/)).not.toBeNull();
    unmount();
    draw(`${R}:death:1`);
    expect(cast(/^Shield Wall, Tank/)).not.toBeNull();
    expect(document.querySelector("[data-personal-label=Tank]")).not.toBeNull();
  });

  it("dims the markers a selection doesn't link to", () => {
    const { group } = draw(`${R}:win:w:1`);
    expect(group.hasAttribute("data-linking")).toBe(true);
    expect(cast(/^Rallying Cry/)!.hasAttribute("data-linked")).toBe(true);
    expect(screen.getByRole("button", { name: /^Death 1/ }).hasAttribute("data-linked")).toBe(true);
    expect(cast(/^Power Word: Barrier/)!.hasAttribute("data-linked")).toBe(false);
    expect(cast(/^Ironbark/)!.hasAttribute("data-linked")).toBe(false);
  });

  it("dims nothing without a selection, or while nothing the selection links to is drawn", () => {
    const { group } = draw();
    expect(group.hasAttribute("data-linking")).toBe(false);
    cleanup();
    expect(draw(`${R}:cd:1719:1`).group.hasAttribute("data-linking")).toBe(false); // folded in the density strip
    fireEvent.click(screen.getByRole("button", { name: "Offensives per player" }));
    expect(screen.getByRole("group", { name: "Timeline markers" }).hasAttribute("data-linking")).toBe(true);
  });

  it("lists the casts it doesn't draw under the markers", () => {
    draw();
    const details = screen.getByText(/^Markers as a list/).closest("details")!;
    act(() => {
      details.open = true;
      details.dispatchEvent(new Event("toggle"));
    });
    const hidden = Array.from(screen.getByTestId("hidden-casts").querySelectorAll("li")).map((li) => li.textContent);
    expect(hidden).toHaveLength(2);
    expect(hidden.join(" ")).toContain("Recklessness, War");
    // Utility casts have a channel of their own now: drawn, not listed.
    expect(hidden.join(" ")).not.toContain("Innervate");
    expect(screen.getByRole("button", { name: /^Innervate, Dru on Pri/ }).dataset.group).toBe("utility");
    expect(hidden.join(" ")).toContain("Shield Wall, Tank");
  });
});

describe("TimelineChart availability", () => {
  const withLists: PullTimelineData = {
    ...data,
    deaths: [
      { t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [{ spell_id: 642, spell_name: "Divine Shield", known_by: "talent" }] },
      { t_ms: 50_000, name: "Bbb", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
    ],
    windows: [
      {
        t_ms: 40_000,
        end_ms: 40_000,
        window_id: "rots",
        name: "Rage of the Shackled",
        occurrence: 1,
        covered: false,
        defensive_cooldowns_active: [],
        defensive_cooldowns_late: [],
        ready_unused: [{ player: "Aaa", spell_id: 196718, spell_name: "Darkness", known_by: "talent" }],
        spent_before: [{ player: "Bbb", spell_id: 64843, spell_name: "Divine Hymn", cast_ref: `${R}:cd:64843:1`, before_ms: 9_000, certainty: "prompt" }],
        ref: `${R}:win:rots:1`,
      },
    ],
    burns: [
      { burn_id: "heart", name: "Venomous Heart", occurrence: 1, start_ms: 40_000, end_ms: 60_000, stakes: "critical", ref: `${R}:burn:heart:1`, offensives_used: [], held: [{ player: "Aaa", spell_id: 191427, spell_name: "Metamorphosis", known_by: "baseline" }], spent_before: [] },
      { burn_id: "heart", name: "Venomous Heart", occurrence: 2, start_ms: 80_000, end_ms: 90_000, stakes: "critical", ref: `${R}:burn:heart:2`, offensives_used: [], held: [], spent_before: [] },
      { burn_id: "surge", name: "Surge", occurrence: 1, start_ms: 100_000, end_ms: 110_000, stakes: "optimal", ref: `${R}:burn:surge:1`, offensives_used: [], held: [{ player: "Aaa", spell_id: 191427, spell_name: "Metamorphosis", known_by: "baseline" }], spent_before: [] },
    ],
  };

  function draw() {
    const onSelect = vi.fn();
    const view = render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(withLists)}
          durationMs={withLists.duration_ms}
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
    return { ...view, onSelect };
  }

  it("draws a labelled button per burn occurrence, saying how many were held", () => {
    const { onSelect } = draw();
    expect(screen.getByText("Burn windows")).toBeTruthy();
    const first = screen.getByRole("button", { name: "Venomous Heart 1, 0:40.0 to 1:00.0, critical, 1 held" });
    expect(first.getAttribute("data-label-text")).toBe("Venomous Heart 1 · 1 held");
    expect(first.className).toContain("text-warn");
    const second = screen.getByRole("button", { name: /^Venomous Heart 2/ });
    expect(second.getAttribute("data-label-text")).toBe("2 · none held");
    expect(second.className).toContain("text-ok");
    fireEvent.click(first);
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:burn:heart:1`);
  });

  it("shows holds through an optimal burn window as questions, muted and uncounted", () => {
    draw();
    const optimal = screen.getByRole("button", { name: "Surge 1, 1:40.0 to 1:50.0, optimal, 1 to check" });
    expect(optimal.getAttribute("data-label-text")).toBe("Surge 1 · 1 to check");
    expect(optimal.getAttribute("data-held")).toBe("0");
    expect(optimal.getAttribute("data-stakes")).toBe("optimal");
    expect(optimal.className).toContain("text-mut");
    expect(optimal.className).not.toMatch(/text-warn|text-bad/);
  });

  it("counts a window's ready cooldowns on its button, not its questions", () => {
    draw();
    const win = screen.getByRole("button", { name: /^Rage of the Shackled 1/ });
    expect(win.querySelector("[data-ready]")?.getAttribute("data-text")).toBe("· 1 ready");
  });

  it("caps a death whose player had a personal ready", () => {
    draw();
    expect(screen.getByRole("button", { name: /^Death 1/ }).querySelector("[data-cap]")).not.toBeNull();
    expect(screen.getByRole("button", { name: /^Death 2/ }).querySelector("[data-cap]")).toBeNull();
  });

  it("explains the burn row in the legend", () => {
    draw();
    expect(screen.getByText(/Burn window: offensives ready the whole window/)).toBeTruthy();
  });

  it("leaves the burn row and its legend out of a pull without burn windows", () => {
    render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(data)}
          durationMs={data.duration_ms}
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
    expect(screen.queryByText("Burn windows")).toBeNull();
    expect(screen.queryByText(/Burn window: offensives/)).toBeNull();
  });
});
