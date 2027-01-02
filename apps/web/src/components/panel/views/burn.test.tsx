// apps/web/src/components/panel/views/burn.test.tsx
//
// A burn window, its cooldown lists and its times.

import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";

import { FrameContext } from "../frame";
import { currentEntry, resetOpenRequestForTests } from "../open-request";
import type { RecordOf } from "../parts";
import { BurnView, fromStart } from "./burn";
import { MechanicView } from "./mechanic";
import { ENCOUNTER, MECH, names, renderIn } from "./test-setup";

vi.mock("next/navigation", async () => (await import("./test-setup")).navigationMock);
vi.mock("@/lib/queries", async () => (await import("./test-setup")).queriesMock);
vi.mock("@/components/pull/queries", async () => (await import("./test-setup")).pullQueriesMock);

afterEach(cleanup);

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
