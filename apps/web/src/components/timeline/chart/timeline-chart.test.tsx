import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { TooltipProvider } from "@/components/ui/tooltip";

import { buildTimeline } from "../marker-build";
import { ENTER_FADE, MARKER_MOTION, MOTION_MS, ROW_MOTION, STRIP_MOTION, yOf } from "../motion";
import type { PullTimelineData } from "../queries";
import {
  CHANNELS_STORAGE_KEY,
  presetSettings,
  resetChannelStoreForTests,
  serializeSettings,
  type ChannelSettings,
} from "../channels";
import TimelineChart from "./timeline-chart";

const spellIcons = vi.hoisted(() => ({ data: undefined as { icons: Record<string, string> } | undefined }));
vi.mock("@/lib/queries", () => ({ usePlayers: () => ({ data: undefined }), useSpellIcons: () => spellIcons }));
vi.mock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));
// A mechanic marker's tooltip asks for the mechanic's evidence; here it never arrives.
vi.mock("@/components/pull/queries", () => ({ useEvidence: () => ({ data: undefined }) }));

afterEach(cleanup);

/** The channels a test draws, saved as the reader's settings; most tests draw every channel. */
function saveChannels(settings: ChannelSettings) {
  window.localStorage.setItem(CHANNELS_STORAGE_KEY, serializeSettings(settings));
  resetChannelStoreForTests();
}
beforeEach(() => saveChannels(presetSettings("everything")));

const R = "ev:T:1";
const data: PullTimelineData = {
  pull_key: "T:1",
  ref: `${R}:pull`,
  duration_ms: 100_000,
  cutoff_ms: null,
  phases: [],
  deaths: [
    { t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
    { t_ms: 50_000, name: "Bbb", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
  ],
  mechanics: [
    { mechanic_id: "m", name: "Mech", cluster: 1, t_ms: 30_000, end_ms: 31_000, hits: 1, failures: 1, failed_players: [], blame_state: null, ref: `${R}:mech:m` },
  ],
  cooldowns: [{ t_ms: 40_000, spell_id: 1, spell: "Spell", caster: "C", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:1:1` }],
  windows: [],
  burns: [],
  failures: [],
  dispels: [],
  damage_taken_per_s: [],
  tank_holds: [], taunts: [], healing_per_s: [],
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

const markers = () => screen.getAllByRole("button", { pressed: false }).filter((b) => b.dataset.marker);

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

describe("TimelineChart axis zoom", () => {
  const viewport = () => screen.getByTestId("timeline-viewport");
  const zoomOf = () => Number(viewport().dataset.zoom);
  const wheel = (deltaY: number, init: WheelEventInit = {}) => {
    const event = new WheelEvent("wheel", { deltaY, bubbles: true, cancelable: true, ...init });
    act(() => {
      viewport().dispatchEvent(event);
    });
    return event;
  };

  it("zooms in one step per wheel notch and out again, never past the whole pull", () => {
    setup();
    expect(zoomOf()).toBe(1);
    const up = wheel(-100);
    expect(up.defaultPrevented).toBe(true);
    expect(zoomOf()).toBeCloseTo(1.25, 6);
    wheel(-100);
    expect(zoomOf()).toBeCloseTo(1.5625, 6);
    wheel(100);
    wheel(100);
    expect(zoomOf()).toBe(1);
    // At the whole pull, wheeling down scrolls the page.
    expect(wheel(100).defaultPrevented).toBe(false);
    expect(zoomOf()).toBe(1);
  });

  it("adds up a trackpad's small deltas, and leaves shift + wheel to scroll sideways", () => {
    setup();
    wheel(-40);
    expect(zoomOf()).toBe(1);
    wheel(-60);
    expect(zoomOf()).toBeCloseTo(1.25, 6);
    expect(wheel(-100, { shiftKey: true }).defaultPrevented).toBe(false);
    expect(zoomOf()).toBeCloseTo(1.25, 6);
  });

  it("zooms the chart on a pinch (Ctrl + wheel), never the page, a step per 22 px", () => {
    setup();
    // Pinching out at the whole pull still belongs to the chart: the page doesn't zoom.
    expect(wheel(5, { ctrlKey: true }).defaultPrevented).toBe(true);
    expect(zoomOf()).toBe(1);
    // The 5 px out is kept: five 6 px pinches in make 25 px, one step.
    for (let i = 0; i < 5; i++) wheel(-6, { ctrlKey: true });
    expect(zoomOf()).toBeCloseTo(1.25, 6);
    // Ctrl + a mouse notch is one step, not four.
    wheel(-100, { ctrlKey: true });
    expect(zoomOf()).toBeCloseTo(1.5625, 6);
  });

  it("follows Safari's pinch gesture from the zoom it started at", () => {
    setup();
    const gesture = (type: string, scale: number) => {
      const event = Object.assign(new Event(type, { bubbles: true, cancelable: true }), { scale, clientX: 0 });
      act(() => {
        viewport().dispatchEvent(event);
      });
      return event;
    };
    expect(gesture("gesturestart", 1).defaultPrevented).toBe(true);
    expect(gesture("gesturechange", 1.6).defaultPrevented).toBe(true);
    expect(zoomOf()).toBeCloseTo(1.5625, 6);
    gesture("gesturechange", 0.5);
    expect(zoomOf()).toBe(1);
  });

  it("stops at 10 s across the track", () => {
    setup(); // a 100 s pull: 10 times at most
    for (let i = 0; i < 20; i++) wheel(-100);
    expect(zoomOf()).toBe(10);
    expect((screen.getByRole("button", { name: "Zoom in" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("zooms with the buttons and with + - 0", () => {
    const { group } = setup();
    expect((screen.getByRole("button", { name: "Zoom out" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(zoomOf()).toBeCloseTo(1.25, 6);
    fireEvent.keyDown(group, { key: "+" });
    expect(zoomOf()).toBeCloseTo(1.5625, 6);
    fireEvent.keyDown(group, { key: "-" });
    expect(zoomOf()).toBeCloseTo(1.25, 6);
    fireEvent.keyDown(group, { key: "0" });
    expect(zoomOf()).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    fireEvent.click(screen.getByRole("button", { name: "Whole pull" }));
    expect(zoomOf()).toBe(1);
  });
});

describe("TimelineChart channels", () => {
  type Cast = PullTimelineData["cooldowns"][number];
  const raidCast = (i: number): Cast => ({
    t_ms: 40_000 + i * 10,
    spell_id: 100 + i,
    spell: `Wall ${i}`,
    caster: "C",
    category: "defensive",
    target: "raid",
    role: null,
    end_ms: null,
    recipient: null,
    ref: `${R}:cd:${100 + i}:1`,
  });
  const spans: PullTimelineData = {
    ...data,
    windows: [
      { t_ms: 10_000, end_ms: 10_000, window_id: "w", name: "Pulse", occurrence: 1, covered: false, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:w:1` },
      { t_ms: 60_000, end_ms: 90_000, window_id: "w", name: "Pulse", occurrence: 2, covered: true, defensive_cooldowns_active: [], defensive_cooldowns_late: [], ready_unused: [], spent_before: [], ref: `${R}:win:w:2` },
    ],
    cooldowns: Array.from({ length: 6 }, (_, i) => raidCast(i)),
  };

  function draw(pull: PullTimelineData = spans) {
    return render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(pull)}
          durationMs={pull.duration_ms}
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
  }
  const labelOrder = () =>
    Array.from(document.querySelectorAll<HTMLElement>("[data-label-channel]")).map((el) => el.dataset.labelChannel);
  const rowOrder = () =>
    Array.from(document.querySelectorAll<HTMLElement>("[data-row-channel]")).map((el) => el.dataset.rowChannel);

  it("opens on the Mechanics preset: mechanics and deaths, no casts", () => {
    saveChannels(presetSettings("mechanics"));
    draw();
    expect(screen.getByRole("button", { name: "Mechanics" }).getAttribute("aria-pressed")).toBe("true");
    expect(labelOrder()).toEqual(["mechanics", "deaths"]);
    expect(document.querySelector("[data-lane=cooldown]")).toBeNull();
    // Picking a preset draws its rows.
    fireEvent.click(screen.getByRole("button", { name: "Survival" }));
    expect(labelOrder()).toEqual(["damage-windows", "raid-defensives", "deaths", "mechanics"]);
    expect(rowOrder()).toEqual(labelOrder());
    // Rows animate their height and place (a translateY), and only when the reader allows motion.
    const row = document.querySelector<HTMLElement>("[data-row-channel=deaths]")!;
    expect(row.className).toContain(ROW_MOTION);
    expect(row.style.transform).toMatch(/^translateY\(\d+px\)$/);
  });

  it("keeps a row that was turned off a moment while it collapses, hidden and inert, then drops it", () => {
    vi.useFakeTimers();
    try {
      saveChannels(presetSettings("survival"));
      draw();
      fireEvent.click(screen.getByRole("button", { name: "Mechanics" }));
      expect(labelOrder()).toEqual(["mechanics", "deaths"]);
      const leaving = document.querySelectorAll<HTMLElement>("[data-leaving-channel]");
      expect(leaving.length).toBeGreaterThan(0);
      for (const el of leaving) {
        expect(el.getAttribute("aria-hidden")).toBe("true");
        expect(el.hasAttribute("inert")).toBe(true);
        expect(el.style.height).toBe("0px");
        expect(el.className).toContain("opacity-0");
      }
      act(() => vi.advanceTimersByTime(250));
      expect(document.querySelectorAll("[data-leaving-channel]")).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it("drops a row at once under reduced motion", () => {
    const original = window.matchMedia;
    window.matchMedia = ((query: string) => ({ matches: query.includes("reduce"), media: query })) as typeof window.matchMedia;
    try {
      saveChannels(presetSettings("survival"));
      draw();
      fireEvent.click(screen.getByRole("button", { name: "Mechanics" }));
      expect(document.querySelectorAll("[data-leaving-channel]")).toHaveLength(0);
    } finally {
      window.matchMedia = original;
    }
  });

  it("draws the rows in the settings' order, and steps through markers in time order across them", () => {
    saveChannels({ ...presetSettings("everything"), preset: "custom", enabled: ["deaths", "mechanics"], order: ["deaths", "mechanics", ...presetSettings("everything").order.filter((id) => id !== "deaths" && id !== "mechanics")] });
    draw(data);
    expect(labelOrder()).toEqual(["deaths", "mechanics"]);
    const first = screen.getAllByRole("button").find((b) => b.dataset.marker && b.tabIndex === 0)!;
    act(() => first.focus());
    const seen = [first.getAttribute("aria-label")!.split(",")[0]];
    for (let i = 0; i < 2; i++) {
      fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
      seen.push(document.activeElement!.getAttribute("aria-label")!.split(",")[0]);
    }
    expect(seen).toEqual(["Death 1", "Mech", "Death 2"]);
  });

  it("leaves out a channel the pull has nothing for, and the menu says so without turning it off", () => {
    draw(data);
    expect(labelOrder()).not.toContain("burn-windows");
    expect(labelOrder()).not.toContain("dispels");
    fireEvent.click(screen.getByRole("button", { name: /^Channels/ }));
    const item = document.querySelector("li[data-channel='burn-windows']")!;
    expect(item.textContent).toContain("Not in this pull");
    expect(document.querySelector("li[data-channel='mechanics']")!.textContent).toContain("1 failure · 1 mechanic");
    expect((item.querySelector("input[type=checkbox]") as HTMLInputElement).checked).toBe(true);
  });

  it("draws a window as a span from its first hit to its last, a one-hit window as a hairline", () => {
    draw();
    const one = screen.getByRole("button", { name: /^Pulse 1,/ });
    expect(one.style.width).toBe("max(2px, 0%)");
    expect(one.dataset.labelSide).toBe("after");
    expect(one.dataset.labelText).toBe("✗ Pulse 1");
    const two = screen.getByRole("button", { name: /^Pulse 2,/ });
    expect(two.style.width).toBe("max(2px, 30%)");
    expect(two.dataset.labelSide).toBe("inside");
    expect(two.dataset.labelText).toBe("✓ 2");
  });

  it("caps a cast lane at four rows and says how many more there are", () => {
    draw();
    const drawn = Array.from(document.querySelectorAll<HTMLElement>("[data-group=raid]"));
    expect(drawn).toHaveLength(4);
    expect(new Set(drawn.map((b) => b.dataset.row))).toEqual(new Set(["0", "1", "2", "3"]));
    const label = document.querySelector("[data-label-channel=raid-defensives]")!;
    expect(label.textContent).toContain("+2 more · zoom in");
    const details = screen.getByText(/^Markers as a list/).closest("details")!;
    act(() => {
      details.open = true;
      details.dispatchEvent(new Event("toggle"));
    });
    const hidden = Array.from(screen.getByTestId("hidden-casts").querySelectorAll("li")).map((li) => li.textContent);
    expect(hidden.join(" ")).toContain("Wall 4");
    expect(hidden.join(" ")).toContain("Wall 5");
  });

  it("shades a window over its exact span, across every drawn row", () => {
    const rect = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue({ width: 1000, height: 0, top: 0, left: 0, right: 1000, bottom: 0, x: 0, y: 0, toJSON: () => ({}) });
    try {
      draw();
      const band = document.querySelector<SVGRectElement>(`[data-window-band="${R}:win:w:2"]`)!;
      expect(band.getAttribute("x")).toBe("600");
      expect(band.getAttribute("width")).toBe("300");
      // From under the phases to the axis: every row.
      expect(band.getAttribute("y")).toBe("30");
      const hairline = document.querySelector<SVGRectElement>(`[data-window-band="${R}:win:w:1"]`)!;
      expect(hairline.getAttribute("width")).toBe("1");
    } finally {
      rect.mockRestore();
    }
  });
});

describe("TimelineChart damage taken vs healing, and dispels", () => {
  const taken = Array.from({ length: 100 }, (_, i) => (i >= 40 && i < 50 ? 2_000_000 : 100_000));
  const healing = Array.from({ length: 100 }, () => 500_000);
  const pull: PullTimelineData = {
    ...data,
    damage_taken_per_s: taken,
    healing_per_s: healing,
    dispels: [
      { event_ref: `${R}:event:101`, t_ms: 25_000, applied_ms: 22_000, aura_id: 9, aura: "Venom", player: "Aaa", dispeller: "Bbb", spell_id: 4987, spell: "Cleanse" },
      { event_ref: `${R}:event:102`, t_ms: 60_000, applied_ms: null, aura_id: 9, aura: "Venom", player: "Ccc", dispeller: "Bbb", spell_id: 4987, spell: "Cleanse" },
    ],
  };

  function draw(shown: PullTimelineData = pull) {
    const onSelect = vi.fn();
    render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(shown)}
          durationMs={shown.duration_ms}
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
    return { onSelect };
  }

  it("draws both rows under the Survival preset", () => {
    saveChannels(presetSettings("survival"));
    draw();
    const labels = Array.from(document.querySelectorAll<HTMLElement>("[data-label-channel]")).map(
      (el) => el.dataset.labelChannel,
    );
    expect(labels).toEqual(["raid-defensives", "deaths", "taken-vs-healing", "dispels", "mechanics"]);
  });

  it("draws the two lines and the deficit, sums the row up and reads out the peak", () => {
    draw();
    const plot = screen.getByRole("img", { name: /^Damage taken vs healing/ });
    expect(plot.getAttribute("aria-label")).toBe(
      "Damage taken vs healing per second, 5 s average: damage taken peaks at 2M/s at 0:42; above healing for 12 seconds",
    );
    const svg = plot.querySelector("svg")!;
    expect(svg.getAttribute("aria-hidden")).toBe("true");
    expect(svg.getAttribute("preserveAspectRatio")).toBe("none");
    expect(svg.getAttribute("viewBox")).toBe("0 0 100 64");
    expect(plot.querySelectorAll("polyline")).toHaveLength(2);
    expect(plot.querySelector("polyline")!.getAttribute("vector-effect")).toBe("non-scaling-stroke");
    expect(plot.querySelectorAll("[data-deficit]")).toHaveLength(1);
    expect(plot.querySelector("[data-series-top]")!.textContent).toBe("2M/s");
    const label = document.querySelector<HTMLElement>("[data-label-channel=taken-vs-healing]")!;
    const readout = label.querySelector<HTMLElement>("[data-readout]")!;
    expect(readout.dataset.readout).toBe("42");
    expect(readout.className).toContain("text-bad");
    expect(readout.textContent).toContain("Peak, 0:42: 2M/s taken, 500k/s healed");
    expect(readout.textContent).toContain("▼2M ▲500k");
  });

  it("draws each dispel's icon with a tail back to the application, none without one", () => {
    draw();
    const [first, second] = Array.from(document.querySelectorAll<HTMLElement>("[data-lane=dispel]"));
    expect(first!.style.left).toBe("22%");
    expect(first!.style.width).toBe("calc(3% + 20px)");
    expect(first!.querySelector("[data-tail]")).not.toBeNull();
    expect(first!.dataset.art).toBe("fallback");
    expect(second!.style.left).toBe("60%");
    expect(second!.querySelector("[data-tail]")).toBeNull();
    expect(second!.getAttribute("aria-pressed")).toBe("false");
  });

  it("draws the dispel spell's icon from the listing, and its initials again when it fails to load", () => {
    spellIcons.data = { icons: { "4987": "/v1/art/files/135949.png?v=cd" } };
    draw();
    const first = document.querySelector<HTMLElement>("[data-lane=dispel]")!;
    const img = first.querySelector("img")!;
    expect(img.getAttribute("src")).toBe("http://localhost:8000/v1/art/files/135949.png?v=cd");
    expect(first.dataset.art).toBe("image");
    act(() => {
      fireEvent.error(img);
    });
    expect(first.dataset.art).toBe("fallback");
    expect(first.querySelector("img")).toBeNull();
    spellIcons.data = undefined;
  });

  it("says how many dispels the channel's four rows can't hold", () => {
    draw({ ...pull, dispels: Array.from({ length: 6 }, (_, i) => ({ ...pull.dispels[0]!, event_ref: `${R}:event:${200 + i}` })) });
    expect(document.querySelectorAll("[data-lane=dispel]")).toHaveLength(4);
    const label = document.querySelector("[data-label-channel=dispels]")!;
    expect(label.textContent).toBe("Dispels+2 more · zoom in");
    expect(label.querySelector("[data-more]")!.getAttribute("data-more")).toBe("2");
  });

  it("names a dispel in its tooltip, reaches it with the keys, and selects its event ref on click", () => {
    const { onSelect } = draw();
    const d = screen.getByRole("button", { name: /^Dispel, Venom on Aaa/ });
    fireEvent.pointerEnter(d);
    expect(screen.getByRole("tooltip").textContent).toContain("Venom on Aaa for 3.0 s, removed by Bbb (Cleanse) · 0:25");
    fireEvent.click(d);
    expect(onSelect).toHaveBeenCalledWith(`${R}:event:101`);
    expect(d.getAttribute("aria-pressed")).toBe("true");
    const death1 = screen.getByRole("button", { name: /^Death 1/ });
    act(() => death1.focus());
    fireEvent.keyDown(death1, { key: "ArrowRight" });
    expect(document.activeElement).toBe(d);
  });
});

describe("TimelineChart Mechanics channel", () => {
  const pull: PullTimelineData = {
    ...data,
    mechanics: [
      { mechanic_id: "m", name: "Mech", cluster: 1, t_ms: 30_000, end_ms: 31_000, hits: 3, failures: 2, failed_players: ["Aaa", "Bbb"], blame_state: null, ref: `${R}:mech:m` },
      { mechanic_id: "m", name: "Mech", cluster: 2, t_ms: 45_000, end_ms: 46_000, hits: 2, failures: 0, failed_players: [], blame_state: null, ref: `${R}:mech:m` },
      { mechanic_id: "q", name: "Quiet", cluster: 1, t_ms: 35_000, end_ms: 36_000, hits: 2, failures: 0, failed_players: [], blame_state: null, ref: `${R}:mech:q` },
      { mechanic_id: "s", name: "Pulse", cluster: 1, t_ms: 10_000, end_ms: 12_000, hits: 9, failures: 0, failed_players: [], blame_state: null, ref: `${R}:mech:s` },
    ],
    failures: [{ t_ms: 60_000, mechanic_id: "m", player: null, target: "Ccc", ref: `${R}:mech:m`, failure: 1, event_ref: `${R}:event:60` }],
  };
  const facts = (id: string): MechanicFacts => ({
    id,
    name: { m: "Mech", q: "Quiet", s: "Pulse" }[id] ?? id,
    description: null,
    failureSummary: null,
    abilityIds: [],
    iconAbilityId: null,
    kind: id === "s" ? "unavoidable" : "avoidable",
    severity: null,
  });
  function draw(onSelect = vi.fn()) {
    render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(pull)}
          durationMs={pull.duration_ms}
          cutoffMs={null}
          phases={[]}
          selectedRef={null}
          zoom={null}
          onSelect={onSelect}
          onZoom={vi.fn()}
          onZoomAround={vi.fn()}
          mechanics={facts}
        />
      </TooltipProvider>,
    );
    return onSelect;
  }
  const mechButtons = () => Array.from(document.querySelectorAll<HTMLElement>("[data-lane=mechanic]"));
  const row = () => document.querySelector<HTMLElement>("[data-row-channel=mechanics]")!;

  it("folds to one strip: a tick per failure, the total, and a toggle that opens each mechanic", () => {
    const onSelect = draw();
    const label = document.querySelector("[data-label-channel=mechanics]")!;
    expect(label.textContent).toContain("Mechanics");
    expect(label.textContent).toContain("3 failures");
    expect(row().style.height).toBe("34px");
    // The failing cluster and the failure outside clusters; the clean clusters are activity, not markers.
    expect(mechButtons().map((b) => b.dataset.tickHeight)).toEqual(["5", "5"]);
    fireEvent.click(mechButtons()[0]!);
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:mech:m`, { c: 1 });
    const toggle = screen.getByTestId("mechanics-toggle");
    expect(toggle.textContent).toBe("Show each mechanic");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    expect(screen.getByTestId("mechanics-toggle").getAttribute("aria-expanded")).toBe("true");
    expect(JSON.parse(window.localStorage.getItem(CHANNELS_STORAGE_KEY)!).mechanicsOpen).toBe(true);
  });

  it("opens to a row per failing mechanic with badges, the clean line and folded damage sources", () => {
    saveChannels({ ...presetSettings("everything"), mechanicsOpen: true });
    const onSelect = draw();
    // Each failure is still one marker: the badges now, the strip's ticks only drawn.
    const badges = mechButtons();
    expect(badges.map((b) => b.dataset.badge)).toEqual(["2", "1"]);
    expect(document.querySelectorAll("[data-strip-tick]")).toHaveLength(2);
    expect(badges[1]!.getAttribute("aria-label")).toBe("Mech, 1:00.0, 1 failure on Ccc");
    // A failure outside clusters selects its mechanic at that failure.
    fireEvent.click(badges[1]!);
    expect(onSelect).toHaveBeenLastCalledWith(`${R}:mech:m`, { f: 1 });
    const label = document.querySelector("[data-label-channel=mechanics]")!;
    const mech = label.querySelector("[data-lane-label=m]")!;
    // The name has its line; the second is its failures: the badge (named for screen readers), then who failed most.
    const count = mech.querySelector<HTMLElement>("[data-failure-count]")!;
    expect([count.textContent, count.getAttribute("role"), count.getAttribute("aria-label")]).toEqual(["3", "img", "3 failures"]);
    expect(mech.querySelector("[data-sub]")!.textContent).toBe("Aaa 1, Bbb 1");
    expect(label.querySelector("[data-clean-count]")!.textContent).toBe("1 with no failures");
    expect(document.querySelector("[data-clean-line]")!.textContent).toBe("Quiet");
    const sources = screen.getByTestId("damage-sources-toggle");
    expect(sources.textContent).toBe("Show 1 damage source");
    expect(document.querySelector("[data-source-row]")).toBeNull();
    fireEvent.click(sources);
    expect(document.querySelector("[data-source-row=s]")).not.toBeNull();
    expect(screen.getByTestId("damage-sources-toggle").textContent).toBe("Hide damage sources");
  });

  it("opens and closes with the shared motion: the row grows, its inner rows slide and fade in", () => {
    saveChannels(presetSettings("survival"));
    draw();
    const row = () => document.querySelector<HTMLElement>("[data-row-channel=mechanics]")!;
    const label = () => document.querySelector<HTMLElement>("[data-label-channel=mechanics]")!;
    const folded = row().style.height;
    expect(row().className).toContain(ROW_MOTION);
    expect(label().className).toContain(ROW_MOTION);
    fireEvent.click(screen.getByTestId("mechanics-toggle"));
    expect(row().style.height).not.toBe(folded);
    expect(label().style.height).toBe(row().style.height);
    fireEvent.click(screen.getByTestId("damage-sources-toggle"));
    const inner = [
      document.querySelector<HTMLElement>("[data-source-row=s]")!,
      document.querySelector<HTMLElement>("[data-clean-line]")!,
      mechButtons()[0]!.parentElement!,
    ];
    for (const el of inner) {
      expect(el.className).toContain(ROW_MOTION);
      expect(el.className).toContain(ENTER_FADE);
      expect(el.style.transform).toMatch(/^translateY\(/);
    }
    fireEvent.click(screen.getByTestId("mechanics-toggle"));
    expect(row().style.height).toBe(folded);
  });

  it("names the failed players in a badge's tooltip", () => {
    saveChannels({ ...presetSettings("everything"), mechanicsOpen: true });
    draw();
    act(() => mechButtons()[0]!.focus());
    const tip = document.getElementById("timeline-marker-tip")!;
    expect(tip.textContent).toContain("Failed: Aaa, Bbb");
    act(() => mechButtons()[1]!.focus());
    expect(document.getElementById("timeline-marker-tip")!.textContent).toContain("Failure on Ccc");
  });
});

describe("TimelineChart pointer: crosshair, pan, brush and the whole-pull strip", () => {
  // A 100 s pull with a series; the viewport is 1000 px wide at the page's left edge, so 100 ms a pixel at zoom 1.
  const pull: PullTimelineData = {
    ...data,
    phases: [{ id: "p1", name: "Stage One", start_ms: 0, end_ms: 100_000 }],
    damage_taken_per_s: Array.from({ length: 100 }, (_, i) => (i >= 40 && i < 50 ? 2_000_000 : 100_000)),
    healing_per_s: Array.from({ length: 100 }, () => 500_000),
  };

  function draw() {
    const onSelect = vi.fn();
    const onZoom = vi.fn();
    render(
      <TooltipProvider>
        <TimelineChart
          code="T"
          model={buildTimeline(pull)}
          durationMs={pull.duration_ms}
          cutoffMs={null}
          phases={pull.phases}
          selectedRef={null}
          zoom={null}
          onSelect={onSelect}
          onZoom={onZoom}
          onZoomAround={vi.fn()}
        />
      </TooltipProvider>,
    );
    const vp = screen.getByTestId("timeline-viewport");
    let scroll = 0;
    Object.defineProperty(vp, "clientWidth", { configurable: true, value: 1000 });
    Object.defineProperty(vp, "scrollLeft", {
      configurable: true,
      get: () => scroll,
      // A real track can't scroll past its ends.
      set: (v: number) => {
        scroll = Math.max(0, Math.min(1000 * Number(vp.dataset.zoom) - 1000, v));
      },
    });
    return { onSelect, onZoom, vp };
  }

  const crosshair = () => screen.getByTestId("crosshair");
  const readout = () =>
    document.querySelector<HTMLElement>("[data-label-channel=taken-vs-healing] [data-readout]")!;
  /** A press, a move and a release at (x, y), in client px. */
  const drag = (el: Element, from: [number, number], to: [number, number], init: PointerEventInit = {}) => {
    const base = { pointerId: 1, button: 0, pointerType: "mouse", ...init };
    fireEvent.pointerDown(el, { ...base, clientX: from[0], clientY: from[1] });
    fireEvent.pointerMove(el, { ...base, clientX: to[0], clientY: to[1] });
    fireEvent.pointerUp(el, { ...base, clientX: to[0], clientY: to[1] });
  };
  const zoomIn = (steps: number) => {
    for (let i = 0; i < steps; i++) fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
  };

  it("follows the pointer with the crosshair and the series readout, and hides when it leaves", () => {
    const { vp } = draw();
    expect(crosshair().hidden).toBe(true);
    expect(readout().textContent).toContain("Peak");
    fireEvent.pointerMove(vp, { pointerType: "mouse", clientX: 125, clientY: 100 });
    expect(crosshair().hidden).toBe(false);
    expect(crosshair().dataset.ms).toBe("12500");
    expect(crosshair().style.left).toBe("12.5%");
    expect(crosshair().textContent).toBe("0:12");
    expect(readout().dataset.readout).toBe("12");
    expect(readout().textContent).not.toContain("Peak");
    fireEvent.pointerLeave(vp, { pointerType: "mouse" });
    expect(crosshair().hidden).toBe(true);
    expect(readout().dataset.readout).toBe("42");
  });

  it("reads the time under the pointer at the zoom and scroll", () => {
    const { vp } = draw();
    zoomIn(4); // 1.25^4 = 2.44140625
    act(() => {
      vp.scrollLeft = 500;
      fireEvent.scroll(vp);
    });
    fireEvent.pointerMove(vp, { pointerType: "mouse", clientX: 250, clientY: 100 });
    expect(Number(crosshair().dataset.ms)).toBe(Math.round((750 / (1000 * 2.44140625)) * 100_000));
  });

  it("moves the crosshair to a marker given keyboard focus", () => {
    draw();
    act(() => screen.getByRole("button", { name: /^Death 2/ }).focus());
    expect(crosshair().hidden).toBe(false);
    expect(crosshair().dataset.ms).toBe("50000");
    expect(readout().dataset.readout).toBe("50");
  });

  it("pans the zoomed track by dragging it, and the drag selects nothing", () => {
    const { vp, onSelect, onZoom } = draw();
    zoomIn(4);
    act(() => {
      vp.scrollLeft = 400;
    });
    const death = screen.getByRole("button", { name: /^Death 2/ });
    drag(death, [500, 100], [300, 104]);
    fireEvent.click(death);
    expect(vp.scrollLeft).toBe(600);
    expect(onSelect).not.toHaveBeenCalled();
    expect(onZoom).not.toHaveBeenCalled();
    expect(document.getSelection()?.toString() ?? "").toBe("");
    // A click without movement still selects.
    drag(death, [500, 100], [501, 100]);
    fireEvent.click(death);
    expect(onSelect).toHaveBeenCalledWith(`${R}:death:2`);
  });

  it("does nothing on a drag at the whole pull", () => {
    const { vp, onSelect } = draw();
    const death = screen.getByRole("button", { name: /^Death 2/ });
    drag(death, [500, 100], [300, 100]);
    fireEvent.click(death);
    expect(vp.scrollLeft).toBe(0);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("brushes a window with Shift held, or on the phases band, never on a plain drag over the rows", () => {
    const { vp, onZoom } = draw();
    drag(vp, [100, 100], [300, 100]);
    expect(onZoom).not.toHaveBeenCalled();
    drag(vp, [100, 100], [300, 100], { shiftKey: true });
    expect(onZoom).toHaveBeenLastCalledWith({ startMs: 10_000, endMs: 30_000 });
    // On the phases band (the top 30 px), 30 s at most from the earlier edge, dragged either way.
    drag(vp, [900, 10], [200, 10]);
    expect(onZoom).toHaveBeenLastCalledWith({ startMs: 20_000, endMs: 50_000 });
    expect(screen.getByTestId("brush-box").hidden).toBe(true);
  });

  it("shows the whole-pull strip only while zoomed, its box following the scroll and moving it", () => {
    const { vp } = draw();
    const strip = screen.getByTestId("whole-pull-strip");
    expect(strip.hasAttribute("data-shown")).toBe(false);
    expect(strip.hasAttribute("inert")).toBe(true);
    expect(strip.className).toContain(STRIP_MOTION);
    zoomIn(4); // around the middle
    act(() => {
      vp.scrollLeft = 0;
      fireEvent.scroll(vp);
    });
    expect(strip.hasAttribute("data-shown")).toBe(true);
    expect(strip.hasAttribute("inert")).toBe(false);
    expect(strip.querySelector("[data-strip-phase=p1]")!.textContent).toBe("Stage One");
    expect(strip.querySelectorAll("[data-strip-failure]")).toHaveLength(1);
    const box = screen.getByRole("slider", { name: /^Visible:/ });
    expect(box.getAttribute("aria-label")).toBe("Visible: 0:00 to 0:40 of 1:40");
    expect(box.style.left).toBe("0%");

    // The track scrolls: the box follows.
    act(() => {
      vp.scrollLeft = 1000;
      fireEvent.scroll(vp);
    });
    expect(box.getAttribute("aria-label")).toBe("Visible: 0:40 to 1:21 of 1:40");

    // The keys move the view, and the track with it.
    fireEvent.keyDown(box, { key: "Home" });
    expect(vp.scrollLeft).toBe(0);
    expect(box.getAttribute("aria-label")).toBe("Visible: 0:00 to 0:40 of 1:40");
    fireEvent.keyDown(box, { key: "End" });
    expect(vp.scrollLeft).toBeCloseTo(1441.40625, 4);

    // A press outside the box jumps there, centred; dragging the box carries the view.
    const track = strip.querySelector<HTMLElement>("[data-strip-track]")!;
    track.getBoundingClientRect = () => ({ left: 0, width: 1000, top: 0, height: 34 }) as DOMRect;
    fireEvent.pointerDown(track, { pointerId: 2, button: 0, clientX: 300 });
    fireEvent.pointerUp(track, { pointerId: 2, button: 0, clientX: 300 });
    const span = 100_000 / 2.44140625;
    expect(vp.scrollLeft).toBeCloseTo(((30_000 - span / 2) / 100_000) * 2441.40625, 4);
    const before = vp.scrollLeft;
    fireEvent.pointerDown(track, { pointerId: 3, button: 0, clientX: 300 });
    fireEvent.pointerMove(track, { pointerId: 3, button: 0, clientX: 400 });
    fireEvent.pointerUp(track, { pointerId: 3, button: 0, clientX: 400 });
    expect(vp.scrollLeft).toBeCloseTo(before + 0.1 * 2441.40625, 4);

    fireEvent.click(screen.getByRole("button", { name: "Whole pull" }));
    expect(strip.hasAttribute("data-shown")).toBe(false);
  });

  describe("bringing the opened strip into view", () => {
    const scrolled = vi.fn();
    let originalMatch: typeof window.matchMedia;
    beforeEach(() => {
      vi.useFakeTimers();
      scrolled.mockReset();
      originalMatch = window.matchMedia;
    });
    afterEach(() => {
      vi.useRealTimers();
      window.matchMedia = originalMatch;
    });
    /** The strip, placed at `top` in the window (client px), with its scrollIntoView recorded. */
    const place = (top: number) => {
      const strip = screen.getByTestId("whole-pull-strip");
      strip.getBoundingClientRect = () => ({ top, bottom: top + 46, left: 0, width: 1000, height: 46 }) as DOMRect;
      strip.scrollIntoView = scrolled;
      return strip;
    };

    it("scrolls by the least distance, once the strip has opened, when Zoom in opens it off-screen", () => {
      draw();
      place(window.innerHeight - 10);
      zoomIn(1);
      expect(scrolled).not.toHaveBeenCalled(); // still opening
      act(() => vi.advanceTimersByTime(MOTION_MS));
      expect(scrolled).toHaveBeenCalledExactlyOnceWith({ block: "nearest", behavior: "smooth" });
      // Already open: a further zoom scrolls nothing.
      zoomIn(1);
      act(() => vi.advanceTimersByTime(MOTION_MS));
      expect(scrolled).toHaveBeenCalledTimes(1);
    });

    it("leaves the page alone when the strip opens in view, or when a key opens it", () => {
      const { vp } = draw();
      place(100);
      zoomIn(1);
      act(() => vi.advanceTimersByTime(MOTION_MS));
      fireEvent.click(screen.getByRole("button", { name: "Whole pull" }));
      place(-200);
      fireEvent.keyDown(screen.getByRole("group", { name: "Timeline markers" }), { key: "+" });
      act(() => vi.advanceTimersByTime(MOTION_MS));
      expect(vp.dataset.zoom).not.toBe("1");
      expect(scrolled).not.toHaveBeenCalled();
    });

    it("jumps at once under reduced motion", () => {
      window.matchMedia = ((query: string) => ({ matches: query.includes("reduce"), media: query })) as typeof window.matchMedia;
      draw();
      place(-200);
      zoomIn(1);
      act(() => vi.advanceTimersByTime(0));
      expect(scrolled).toHaveBeenCalledExactlyOnceWith({ block: "nearest", behavior: "auto" });
    });
  });
});

describe("TimelineChart label column", () => {
  const handle = () => screen.getByRole("separator", { name: "Label column width" });
  const columnVar = () =>
    screen.getByTestId("timeline-chart").querySelector<HTMLElement>(".overflow-x-auto")!.style.getPropertyValue("--label-col");
  const saved = () => JSON.parse(window.localStorage.getItem(CHANNELS_STORAGE_KEY)!).labelWidth;

  it("starts at the saved width, which the chart and the whole-pull strip both read", () => {
    saveChannels({ ...presetSettings("everything"), labelWidth: 220 });
    setup();
    expect(columnVar()).toBe("220px");
    expect(handle().getAttribute("aria-valuenow")).toBe("220");
  });

  it("follows a drag at once and saves the width on release", () => {
    setup();
    expect(columnVar()).toBe("150px");
    fireEvent.pointerDown(handle(), { button: 0, clientX: 300, pointerId: 1 });
    fireEvent.pointerMove(handle(), { clientX: 360, pointerId: 1 });
    expect(columnVar()).toBe("210px");
    expect(saved()).toBe(150);
    fireEvent.pointerUp(handle(), { clientX: 370, pointerId: 1 });
    expect(columnVar()).toBe("220px");
    expect(saved()).toBe(220);
    fireEvent.keyDown(handle(), { key: "Home" });
    expect([columnVar(), saved()]).toEqual(["150px", 150]);
  });
});
