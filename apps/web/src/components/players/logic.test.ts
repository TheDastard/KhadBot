import { describe, expect, it } from "vitest";

import { death } from "@/components/deaths/fixtures";
import type { DamageTakenData } from "@/components/throughput/queries";

import { cast, mechanic, player, pullMechanics, reading, timeline } from "./fixtures";
import {
  columnsOf,
  cooldownsOf,
  failedWords,
  failureTotals,
  foldRows,
  headlineOf,
  listAnswer,
  noOneWords,
  playerFacts,
  playerGroups,
  whoWords,
  workItems,
} from "./logic";

const clock = (ms: number) => `${ms / 1000}s`;
const met = { damage: undefined, windowName: (id: string) => id, burnName: (id: string, name: string | null) => name ?? id };

const PLAYERS = [player(1, "Ann", "tank"), player(2, "Bea", "damage"), player(3, "Cal"), player(4, "Ada")];
const DATA = pullMechanics(
  PLAYERS,
  [
    mechanic(
      "waves",
      "Waves",
      [
        { actor_id: 2, failures: 4, occurrences: 3, chances: 9, stand_out: 2, failed_damage: 500 },
        { actor_id: 3, failures: 1 },
      ],
      [[reading(2, 1, "killed"), reading(3, 1)], [reading(2, 2, "repeat")], [reading(2, 1)], [reading(1, 0, null, 2)]],
    ),
  ],
  { failures: 7, after_wipe: 2 },
);

describe("a player's figures", () => {
  const facts = playerFacts(DATA, [death(2), death(1, { verdict: null })]);
  const [ann, bea, cal, ada] = facts as [(typeof facts)[0], (typeof facts)[0], (typeof facts)[0], (typeof facts)[0]];

  it("counts their failures, those that stand out and, apart, those after the wipe", () => {
    expect([bea.failures, bea.standOut, bea.failedDamage, bea.afterWipe]).toEqual([4, 2, 500, 0]);
    expect([ann.failures, ann.afterWipe, ann.mechanics.length]).toEqual([0, 2, 1]);
    // The pull's own counts, as Mechanics shows them, with those in no player's row said apart.
    expect(failureTotals(DATA, facts)).toEqual({ failures: 7, standOut: 2, under: 5, afterWipe: 2, noOne: 2, noOneStandOut: 0 });
  });

  it("says which of the pull's failures are in no one's row", () => {
    const words = (standOut: number, under: number, noOne: number, noOneStandOut: number) =>
      noOneWords({ failures: standOut + under, standOut, under, afterWipe: 0, noOne, noOneStandOut });
    expect(words(22, 21, 2, 2)).toBe("2 of the 22 that stand out are charged to no one, so they are in no player's row.");
    expect(words(1, 3, 1, 1)).toBe("The one that stands out is charged to no one, so it is in no player's row.");
    expect(words(2, 5, 1, 0)).toBe("1 of the 5 under the limits is charged to no one, so it is in no player's row.");
    expect(words(2, 5, 3, 1)).toBe("3 of the 7 are charged to no one, 1 of them standing out, so they are in no player's row.");
    expect(words(2, 5, 0, 0)).toBe("");
  });

  it("says how often over the chances, never failed hits over chances", () => {
    expect(failedWords(bea.mechanics[0]!)).toBe("3 of 9 times, 4 failures");
    expect(failedWords(cal.mechanics[0]!)).toBe("1 time");
  });

  it("gives what to work on only for what is theirs: a failure that stands out and a death they had a part in", () => {
    expect(workItems(bea, clock).map((i) => i.title)).toEqual(["Their death at 20s was avoidable", "Waves"]);
    expect(workItems(bea, clock)[1]!.line).toBe(
      "Failed 3 of 9 times, 4 failures. It killed someone, or did much of the damage that did. They failed it again and again.",
    );
    expect(workItems(cal, clock)).toEqual([]);
    for (const verdict of ["raid", "check", "none"] as const) {
      expect(workItems(playerFacts(DATA, [death(3, { verdict })])[2]!, clock)).toEqual([]);
    }
  });

  it("opens with their death, else their failures, else that nothing stands out", () => {
    expect(headlineOf(bea).kind).toBe("died");
    expect(headlineOf(cal)).toEqual({ kind: "nothing" });
    expect(headlineOf(ada)).toEqual({ kind: "nothing" });
    expect(headlineOf(ann).kind).toBe("diedLate");
  });
});

describe("the list", () => {
  it("groups by role, leaves unknown roles by name and never calls them healers or damage", () => {
    const groups = playerGroups(playerFacts(DATA, []));
    expect(groups.map((g) => [g.title, g.players.map((p) => p.player.name)])).toEqual([
      ["Tanks", ["Ann"]],
      ["Damage", ["Bea"]],
      // Cal has a failure and Ada none; this group goes by name.
      ["Role not known", ["Ada", "Cal"]],
    ]);
    expect(whoWords(playerFacts(DATA, [])[2]!)).toBe("Mage, role not known");
  });

  it("knows a healer the pull stored no build for by the cooldown they cast", () => {
    const facts = playerFacts(DATA, [], [cast("Cal", "Hymn", 5, 1_000, { caster_role: "healer" })]);
    expect(facts.map((p) => p.role)).toEqual(["tank", "damage", "healer", null]);
  });

  it("drops the columns that have nothing to say", () => {
    expect(columnsOf(DATA, playerFacts(DATA, []))).toEqual({ failures: true, damage: true, death: false });
    const bare = pullMechanics(PLAYERS, [], {}, { has_encounter_file: false });
    expect(columnsOf(bare, playerFacts(bare, [death(1)]))).toEqual({ failures: false, damage: false, death: true });
  });

  it("answers without ranking anyone, and says nothing of deaths it couldn't read", () => {
    const facts = playerFacts(DATA, [death(2)]);
    expect(listAnswer(DATA, facts, true, 90_000)).toBe("1 of 4 players has failures that stand out. 1 player died before the wipe was decided.");
    expect(listAnswer(DATA, playerFacts(DATA, []), false, 90_000)).toBe("1 of 4 players has failures that stand out.");
    const clean = pullMechanics(PLAYERS, []);
    expect(listAnswer(clean, playerFacts(clean, []), true, 90_000)).toBe(
      "Nothing stands out in anyone's failures. Nobody died before the wipe was decided.",
    );
  });

  it("counts the deaths up to the wipe's cutoff, as the header does, a verdict just past it or not", () => {
    const facts = playerFacts(DATA, [death(2), death(3)]); // Both at 20s.
    expect(listAnswer(DATA, facts, true, 10_000)).toContain("Nobody died before the wipe was decided, 2 just after.");
    const collapse = playerFacts(DATA, [death(2, { group: "collapse" }), death(3, { group: "collapse", t_ms: 5_000 })]);
    expect(listAnswer(DATA, collapse, true, 10_000)).toContain("1 player died before the wipe was decided, 1 more in the collapse just after.");
  });

  it("folds a long group after seven, never the focus player and never the unknown one", () => {
    const many = Array.from({ length: 10 }, (_, i) => player(i + 1, `P${i + 1}`, "damage"));
    const data = pullMechanics(many, []);
    const [group] = playerGroups(playerFacts(data, []));
    const [shown, folded] = foldRows(group!, true, group!.players[9]!.player.actor_id);
    expect([shown.length, folded.length]).toEqual([8, 2]);
    expect(foldRows({ ...group!, id: "unknown" }, true, null)[1]).toEqual([]);
    expect(foldRows(group!, false, null)[1]).toEqual([]);
  });
});

describe("what a cast met", () => {
  const damage = {
    casts: [{ ref: "ev:A:2:cd:1:25000", met: [{ text: "2.0 s after Nova #2" }], note: "2.0 s after #2" }, { ref: "ev:A:2:cd:1:50000", met: [], note: "between windows" }],
  } as unknown as DamageTakenData;

  it("takes a raid cooldown's answer from the server", () => {
    const casts = [cast("Cal", "Barrier", 1, 25_000, { target: "raid" }), cast("Cal", "Barrier", 1, 50_000, { target: "raid" })];
    const [barrier] = cooldownsOf("Cal", timeline(casts), { ...met, damage });
    expect([barrier!.used, barrier!.raid]).toEqual([2, true]);
    expect(barrier!.casts.map((c) => c.met)).toEqual(["2.0 s after Nova #2", "between windows"]);
    expect(cooldownsOf("Cal", timeline(casts), met)[0]!.casts.map((c) => c.met)).toEqual([null, null]);
  });

  it("says which window a personal was up for, and an external on whom", () => {
    const casts = [
      cast("Cal", "Cloak", 2, 15_000),
      cast("Cal", "Cloak", 2, 40_000),
      cast("Cal", "Life", 3, 16_000, { target: "external", recipient: "Ann" }),
    ];
    const [cloak, life] = cooldownsOf("Cal", timeline(casts), met);
    expect(cloak!.casts.map((c) => c.met)).toEqual(["up for Nova #2", null]);
    expect(life!.casts[0]!.met).toBe("on Ann, up for Nova #2");
  });

  it("says which burn window an offensive was up for", () => {
    const casts = [cast("Cal", "Power", 4, 5_000, { category: "offensive" }), cast("Cal", "Power", 4, 60_000, { category: "offensive" })];
    const burns = [{ burn_id: "adds", name: "Adds", occurrence: 1, offensives_used: [{ cast_ref: casts[0]!.ref }] }];
    const [power] = cooldownsOf("Cal", timeline(casts, { burns: burns as never }), met);
    expect(power!.casts.map((c) => c.met)).toEqual(["up for Adds #1", "between burn windows"]);
    expect(cooldownsOf("Cal", timeline(casts), met)[0]!.casts[0]!.met).toBeNull();
  });

  it("counts casts after the wipe apart, leaves utility out and reads only this player's", () => {
    const casts = [
      cast("Cal", "Cloak", 2, 100_000),
      cast("Cal", "Kick", 9, 1_000, { category: "utility" }),
      cast("Bea", "Cloak", 2, 2_000),
    ];
    const got = cooldownsOf("Cal", timeline(casts), met);
    expect(got.map((c) => [c.spell, c.used, c.usedAfterWipe])).toEqual([["Cloak", 0, 1]]);
    expect(got[0]!.casts[0]!.met).toBe("after the wipe was decided");
  });
});
