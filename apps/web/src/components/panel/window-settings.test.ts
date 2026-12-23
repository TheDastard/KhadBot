import { describe, expect, it } from "vitest";

import type { RefKind } from "@/lib/refs";

import { CHIP_OPENS, formFor } from "./window-settings";

const KINDS: RefKind[] = ["death", "mech", "win", "burn", "cd", "event", "pull", "plan"];

describe("what a chip opens", () => {
  it("is the modal until the setting changes", () => expect(CHIP_OPENS).toBe("modal"));

  it.each([
    ["modal", false, []],
    ["modal", true, []],
    ["window", false, KINDS],
    ["window", true, KINDS],
    ["length", false, ["cd", "event", "pull", "plan"]],
    ["length", true, KINDS],
  ] as const)("%s (from a marker: %s) uses the movable window for %j", (setting, marker, movable) => {
    expect(KINDS.filter((k) => formFor(setting, k, marker) === "inspector")).toEqual(movable);
  });
});
