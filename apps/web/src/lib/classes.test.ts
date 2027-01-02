// apps/web/src/lib/classes.test.ts
import { describe, expect, it } from "vitest";

import { classFillClass, classTextClass, classToken, classWords, PLAYER_CLASSES } from "./classes";

describe("classes", () => {
  it("names one token for the DOM and the canvas, for every class", () => {
    expect(PLAYER_CLASSES).toHaveLength(13);
    for (const name of PLAYER_CLASSES) {
      expect(classToken(name)).toBe(`cls-${name.toLowerCase()}`);
      expect(classTextClass(name)).toBe(`text-${classToken(name)}`);
      expect(classFillClass(name)).toBe(`bg-${classToken(name)}`);
    }
  });

  it("gives an unknown or missing class no colour", () => {
    for (const name of [null, undefined, "", "Tinker", "deathknight"]) {
      expect(classTextClass(name)).toBe("");
      expect(classFillClass(name)).toBe("");
    }
  });

  it("writes a class in words", () => {
    expect(classWords("DeathKnight")).toBe("Death Knight");
    expect(classWords("DemonHunter")).toBe("Demon Hunter");
    expect(classWords("Mage")).toBe("Mage");
    expect(classWords("")).toBeNull();
    expect(classWords(null)).toBeNull();
  });
});
