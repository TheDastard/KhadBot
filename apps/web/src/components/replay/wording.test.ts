import { describe, expect, it } from "vitest";

import { acted, feedLine, nextStack, PLACE_NOT_KNOWN, received, say, seconds, times } from "./wording";

describe("the replay's words", () => {
  it("read 'What: detail', with times in s", () => {
    expect(say("Screams", seconds(3680))).toBe("Screams: 3.7 s");
    expect(say("Screams")).toBe("Screams");
    expect(seconds(-200)).toBe("0.0 s");
    expect(times(4, "Launch")).toBe("4× Launch");
    expect(times(1, "Launch")).toBe("Launch");
  });
  it("name an act for who did it and for who it happened to", () => {
    expect([acted("grip", "Rescue"), received("grip", "Rescue")]).toEqual(["Grip: Rescue", "Gripped: Rescue"]);
    expect([acted("kick"), received("kick"), acted("dispel"), received("dispel")]).toEqual(["Kick", "Kicked", "Dispel", "Dispelled"]);
  });
  it("say what the next stack does", () => {
    expect([nextStack("kills"), nextStack("bursts")]).toEqual(["Next stack kills", "Next stack bursts"]);
  });
  it("list a feed line's details, without the ones that are missing", () => {
    expect(feedLine("Priest 2", "Leap of Faith", "Death Knight 3")).toBe("Priest 2: Leap of Faith, Death Knight 3");
    expect(feedLine("Shaman 1", "Wind Rush Totem", null, PLACE_NOT_KNOWN)).toBe("Shaman 1: Wind Rush Totem, place not known");
  });
});
