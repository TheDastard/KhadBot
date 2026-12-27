import { describe, expect, it } from "vitest";

import {
  debuffAbbr,
  debuffKey,
  debuffsAt,
  endingOf,
  formatLeft,
  frameDebuffs,
  isEncounterDebuff,
  refreshedAt,
  stacksAt,
  timeLeft,
  type DebuffInterval,
} from "./debuffs";

const interval = (ability: number, start: number, end: number, stacks: Array<[number, number]> = [], mechanic = "curse"): DebuffInterval => ({
  ability_id: ability,
  mechanic_id: mechanic,
  start_ms: start,
  end_ms: end,
  stacks: (stacks.length ? stacks : ([[start, 1]] as Array<[number, number]>)).map(([t_ms, n]) => ({ t_ms, n })),
});

describe("debuffsAt", () => {
  const curse = interval(900601, 14_000, 30_000);
  it("is open from its start up to, not including, its end", () => {
    expect(debuffsAt([curse], 13_999)).toEqual([]);
    expect(debuffsAt([curse], 14_000)).toMatchObject([{ abilityId: 900601, mechanicId: "curse", stacks: 1, leftMs: 16_000 }]);
    expect(debuffsAt([curse], 29_999)).toHaveLength(1);
    expect(debuffsAt([curse], 30_000)).toEqual([]); // ended
  });

  it("counts stacks at the playhead", () => {
    const venom = interval(5, 1000, 9000, [[1000, 1], [3000, 2], [6000, 3]], "venom");
    expect(debuffsAt([venom], 2999)[0]!.stacks).toBe(1);
    expect(debuffsAt([venom], 3000)[0]!.stacks).toBe(2);
    expect(debuffsAt([venom], 8000)[0]!.stacks).toBe(3);
    expect(stacksAt([], 5)).toBe(1);
    expect(stacksAt([{ t_ms: 10, n: 4 }], 5)).toBe(4); // before the first change: the apply's count
  });

  it("gives a dead player none", () => {
    expect(debuffsAt([curse], 20_000, { dead: true })).toEqual([]);
  });

  it("lists the newest first", () => {
    const list = [interval(1, 0, 50_000, [], "a"), interval(2, 5000, 50_000, [], "b"), interval(3, 2000, 50_000, [], "c")];
    expect(debuffsAt(list, 10_000).map((d) => d.abilityId)).toEqual([2, 3, 1]);
  });

  it("shows only encounter abilities", () => {
    const mechanicOf = (id: number) => (id === 900601 ? "curse" : null);
    const own = interval(12345, 14_000, 30_000, [], "curse"); // an ability the names lookup puts in no mechanic
    const noMechanic = interval(900601, 14_000, 30_000, [], "");
    expect(debuffsAt([curse, own, noMechanic], 20_000, { mechanicOfAbility: mechanicOf }).map((d) => d.abilityId)).toEqual([900601]);
    // Without the lookup the route's own filter stands, but an interval with no mechanic is never shown.
    expect(debuffsAt([curse, own, noMechanic], 20_000).map((d) => d.abilityId).sort()).toEqual([12345, 900601]);
    expect(isEncounterDebuff(noMechanic, null)).toBe(false);
  });
});

describe("the normal length", () => {
  const debuff = { startMs: 1000, refreshedMs: null };

  it("counts down from the application, rests at zero, then shows no number", () => {
    expect(timeLeft(debuff, 1000, 6000)).toBe(6000);
    expect(timeLeft(debuff, 4500, 6000)).toBe(2500);
    expect(timeLeft(debuff, 7400, 6000)).toBe(0);
    expect(timeLeft(debuff, 7501, 6000)).toBeNull();
    expect(timeLeft(debuff, 2000, null)).toBeNull();
  });

  it("shows no number once reapplied, and doesn't know of it before", () => {
    const stacked = interval(5, 1000, 9000, [[1000, 1], [3000, 2]]);
    expect(refreshedAt(stacked)).toBe(3000);
    expect(refreshedAt(interval(5, 1000, 9000, [[1000, 1], [1000, 3], [4000, 2]]))).toBeNull();
    expect(debuffsAt([stacked], 2999)[0]).toMatchObject({ refreshedMs: null });
    expect(timeLeft(debuffsAt([stacked], 2999)[0]!, 2999, 6000)).toBe(4001);
    expect(timeLeft(debuffsAt([stacked], 3000)[0]!, 3000, 6000)).toBeNull();
    expect(formatLeft(null)).toBeNull();
  });

  it("tells an ended debuff's length against the normal one", () => {
    expect(endingOf(interval(5, 1000, 3000), 6000)).toBe("early");
    expect(endingOf(interval(5, 1000, 6600), 6000)).toBe("ran_out");
    expect(endingOf(interval(5, 1000, 12_000), 6000)).toBe("ran_out");
    expect(endingOf(interval(5, 1000, 9000, [[1000, 1], [3000, 2]]), 6000)).toBe("ran_out");
    expect(endingOf(interval(5, 1000, 7000, [[1000, 1], [3000, 2]]), 6000)).toBeNull();
    expect(endingOf(interval(5, 1000, 3000), null)).toBeNull();
  });
});

describe("frameDebuffs", () => {
  it("keeps the newest three and counts the rest", () => {
    const list = [1, 2, 3, 4, 5].map((i) => interval(i, i * 1000, 60_000, [], `m${i}`));
    const { shown, more } = frameDebuffs(debuffsAt(list, 10_000));
    expect(shown.map((d) => d.abilityId)).toEqual([5, 4, 3]);
    expect(more).toBe(2);
    expect(frameDebuffs(debuffsAt(list.slice(0, 2), 10_000)).more).toBe(0);
  });
});

describe("debuffKey", () => {
  it("keys a mechanic with several abilities once, by the ability it first appeared as", () => {
    const data = { debuffs: [{ actor_id: 1, intervals: [interval(21, 3000, 4000, [], "wrath"), interval(20, 1000, 2000, [], "wrath")] }] };
    expect(debuffKey(data)).toEqual([{ abilityId: 20, mechanicId: "wrath", firstMs: 1000 }]);
  });

  it("names each encounter debuff once, in the order they first appear", () => {
    const data = {
      debuffs: [
        { actor_id: 1, intervals: [interval(7, 5000, 6000, [], "b"), interval(9, 9000, 9500, [], "c")] },
        { actor_id: 2, intervals: [interval(8, 1000, 2000, [], "a"), interval(7, 4000, 4500, [], "b")] },
      ],
    };
    expect(debuffKey(data).map((k) => [k.mechanicId, k.firstMs])).toEqual([["a", 1000], ["b", 4000], ["c", 9000]]);
    expect(debuffKey(data, (id) => (id === 9 ? null : "x")).map((k) => k.abilityId)).toEqual([8, 7]);
  });
});

describe("words", () => {
  it("abbreviates and formats the time left", () => {
    expect(debuffAbbr("Caustic Waves")).toBe("CW");
    expect(debuffAbbr("Curse")).toBe("Cu");
    expect(debuffAbbr("")).toBe("?");
    expect(formatLeft(12_440)).toBe("12.4 s left");
    expect(formatLeft(75_000)).toBe("1:15 left");
  });
});
