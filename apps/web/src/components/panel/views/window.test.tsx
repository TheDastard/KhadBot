// apps/web/src/components/panel/views/window.test.tsx
//
// A damage window's coverage and cooldown lists.

import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";

import type { RecordOf } from "../parts";
import { WindowView } from "./window";
import { ENCOUNTER, names, renderIn } from "./test-setup";

vi.mock("next/navigation", async () => (await import("./test-setup")).navigationMock);
vi.mock("@/lib/queries", async () => (await import("./test-setup")).queriesMock);
vi.mock("@/components/pull/queries", async () => (await import("./test-setup")).pullQueriesMock);

afterEach(cleanup);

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
