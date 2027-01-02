import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { resetOpenRequestForTests } from "@/components/panel/open-request";

import type { Moment } from "./marks";
import { cardFacts, MomentCard } from "./moment-card";
import type { Selection } from "../selection";

vi.mock("next/navigation", () => ({
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

const place = { x: 1, y: 2, uimap_id: 1, sample_age_ms: 0 };
const REF = "ev:A:1:mech:prey";

const failure: Moment = { id: "m:1", kind: "failure", tMs: 10_200, title: "Circling Prey", sub: "Rhosyn · 2.4 yd", ref: REF, cluster: 1, mechanicId: "prey" };
const judged = {
  ref: REF,
  cluster: 1,
  kind: "cluster",
  tMs: 10_200,
  label: "Circling Prey",
  spots: [{ place, role: "failed", label: "Gisla" }],
  geometry: { hits: [], blamed: null, line: null, distanceYd: 2.4, labelAt: place },
  involved: ["Gisla", "Rhosyn"],
} as Selection;
const summary = (id: string) => (id === "prey" ? "One failure per cluster, charged to the nearest carrier" : null);

beforeEach(() => window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(REF)}&c=1&t=10200`));
afterEach(() => {
  cleanup();
  resetOpenRequestForTests();
});

describe("cardFacts", () => {
  it("a failure judged by position says the distance the rule measured", () => {
    expect(cardFacts(failure, judged, summary)).toMatchObject({
      kind: "Failure",
      title: "Circling Prey",
      tMs: 10_200,
      body: "Rhosyn · 2.4 yd",
      check: "Measured by the rule: 2.4 yd",
      where: "Shown on the floor at 0:10.2",
    });
  });

  it("another failure gives its rule in words; a finding its confidence; a death says it was recorded", () => {
    expect(cardFacts(failure, { ...judged, geometry: null }, summary).check).toBe(
      "One failure per cluster, charged to the nearest carrier",
    );
    const finding: Moment = { id: "n:1", kind: "finding", tMs: 10_200, title: "Prey is missed", sub: "Finding", ref: REF, confidence: "high" };
    expect(cardFacts(finding, judged, summary)).toMatchObject({ kind: "Finding", check: "Reviewed finding · high confidence", body: null });
    const death: Moment = { id: "d:1", kind: "death", tMs: 5_000, title: "Quill", sub: "Died", ref: "ev:A:1:death:1" };
    expect(cardFacts(death, null, summary).check).toBe("Recorded death");
  });

  it("a moment without a place says so; a ref with no moment still has a card", () => {
    expect(cardFacts(failure, { ...judged, spots: [], geometry: null }, summary).where).toBe(
      "No place on the floor: its record has no position",
    );
    const cd = { ...judged, kind: "cooldown", label: "Rallying Cry", geometry: null, spots: [], involved: ["Brannoc"] } as Selection;
    expect(cardFacts(null, cd, summary)).toMatchObject({ kind: "Cooldown", title: "Rallying Cry", body: "Brannoc", check: "Recorded in the log" });
  });
});

describe("MomentCard", () => {
  it("shows the ref chip and opens the evidence from the keyboard", () => {
    render(<MomentCard evidenceRef={REF} cluster={1} moment={failure} selection={judged} failureSummary={summary} />);
    const card = screen.getByRole("region", { name: "Selected moment: Circling Prey" });
    expect(card.querySelector(`a[data-ref="${REF}"]`)).not.toBeNull();
    const open = screen.getByRole("button", { name: "Open evidence" });
    act(() => {
      open.focus();
      open.click();
    });
    const params = new URLSearchParams(window.location.search);
    expect(params.get("ref")).toBe(REF);
    expect(params.get("c")).toBe("1");
    expect(params.get("t")).toBe("10200");
  });
});
