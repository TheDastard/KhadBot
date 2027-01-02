// apps/web/src/components/panel/views/event.test.tsx
//
// An event row.

import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { RecordOf } from "../parts";
import { EventView } from "./event";
import { names, renderIn } from "./test-setup";

vi.mock("next/navigation", async () => (await import("./test-setup")).navigationMock);
vi.mock("@/lib/queries", async () => (await import("./test-setup")).queriesMock);
vi.mock("@/components/pull/queries", async () => (await import("./test-setup")).pullQueriesMock);

afterEach(cleanup);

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
