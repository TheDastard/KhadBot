// apps/web/src/components/panel/views/death.test.tsx
//
// The death moment.

import { act, cleanup, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RecordOf } from "../parts";
import { DeathView } from "./death";
import { names, renderIn } from "./test-setup";

vi.mock("next/navigation", async () => (await import("./test-setup")).navigationMock);
vi.mock("@/lib/queries", async () => (await import("./test-setup")).queriesMock);
vi.mock("@/components/pull/queries", async () => (await import("./test-setup")).pullQueriesMock);

afterEach(cleanup);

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
