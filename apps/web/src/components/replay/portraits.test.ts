import { describe, expect, it } from "vitest";

import { portraitUrls } from "./portraits";

describe("portraitUrls", () => {
  const units = [
    { key: "1", kind: "player" as const, gameId: 7 },
    { key: "2:1", kind: "npc" as const, gameId: 7 },
    { key: "2:2", kind: "npc" as const, gameId: 7 },
    { key: "3", kind: "npc" as const, gameId: 8 },
    { key: "4", kind: "npc" as const, gameId: null },
  ];

  it("gives every unit of an NPC with a portrait its URL, and nobody else one", () => {
    expect([...portraitUrls(units, { "7": "/a.webp" })]).toEqual([
      ["2:1", "/a.webp"],
      ["2:2", "/a.webp"],
    ]);
  });

  it("gives nothing before the listing is read", () => {
    expect(portraitUrls(units, undefined).size).toBe(0);
  });
});
