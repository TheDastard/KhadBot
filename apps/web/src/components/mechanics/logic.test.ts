import { describe, expect, it } from "vitest";

import type { BossMechanicsData } from "@/components/summary/queries";

import { afterWipe, failuresAt, lastPulls, markOf, pullMarkLabel, restGroups, timeLabel, underLimits } from "./logic";
import type { MechanicTime, PullMechanic, Reading } from "./queries";

const who = (actor_id: number | null, failures: number, reason: Reading["reason"] = null, late = 0) =>
  ({ actor_id, failures, failures_after_wipe: late, reason, hit: true, measured: null, dist_yd: null }) as Reading;

const time = (n: number, players: Reading[], over: Partial<MechanicTime> = {}) =>
  ({
    n,
    ref: `ev:A:1:event:${n}`,
    t_ms: n * 1000,
    outcome: "failed",
    after_wipe: false,
    measured: null,
    started: null,
    players,
    ...over,
  }) as MechanicTime;

const mechanic = (mechanic_id: string, occurrences: MechanicTime[], over: Partial<PullMechanic> = {}) =>
  ({ mechanic_id, name: mechanic_id, group: "listed", charges: true, occurrences, ...over }) as PullMechanic;

describe("one time a mechanic came up", () => {
  it("counts the failures before the wipe was decided, and all of them for a time after it", () => {
    expect(failuresAt(time(1, [who(1, 2, null, 1), who(2, 1)]))).toBe(3);
    expect(failuresAt(time(1, [who(1, 0, null, 2)], { after_wipe: true }))).toBe(2);
  });

  it("is named by its number, time, outcome and failures", () => {
    const m = { charges: true };
    expect(timeLabel(time(2, [who(1, 1), who(2, 1)]), m)).toBe("2nd time, 0:02.0: failed, 2 failures");
    expect(timeLabel(time(1, [], { outcome: "clean" }), m)).toBe("1st time, 0:01.0: clean");
    expect(timeLabel(time(3, [], { outcome: "unresolved", after_wipe: true }), m)).toBe(
      "3rd time, 0:03.0: not settled when the pull ended, after the pull was decided",
    );
    expect(timeLabel(time(1, [who(null, 2)], { started: 24, measured: 2 }), { charges: false })).toBe(
      "1st time, 0:01.0: failed, 2 of 24 casts finished",
    );
    // The box shows the one that finished before the wipe, so the label says that one first.
    expect(timeLabel(time(1, [who(null, 1, null, 1)], { started: 24, measured: 2 }), { charges: false })).toBe(
      "1st time, 0:01.0: failed, 1 of 24 casts finished, 1 more after the pull was decided",
    );
  });
});

describe("what the list leaves out", () => {
  const wave = mechanic("wave", [
    time(1, [who(1, 1, "killed"), who(2, 1)]),
    time(2, [who(2, 2), who(3, 0, null, 1)]),
  ]);
  const venom = mechanic("venom", [time(1, [who(null, 1)])], { group: "under" });

  it("has every failure without a reason, those of a listed mechanic too, by player and time", () => {
    const left = underLimits([venom, wave]);
    expect(left.map((m) => [m.mechanic.mechanic_id, m.failures])).toEqual([
      ["wave", 3],
      ["venom", 1],
    ]);
    expect(left[0]!.by).toEqual([
      {
        actorId: 2,
        failures: 3,
        times: [
          { tMs: 1000, ref: "ev:A:1:event:1", n: 1, failures: 1 },
          { tMs: 2000, ref: "ev:A:1:event:2", n: 2, failures: 2 },
        ],
      },
    ]);
    expect(left[1]!.by[0]!.actorId).toBeNull();
  });

  it("keeps what came after the wipe apart", () => {
    expect(afterWipe([venom, wave]).map((m) => [m.mechanic.mechanic_id, m.failures, m.by[0]!.actorId])).toEqual([["wave", 1, 3]]);
  });

  it("groups every mechanic with no row, and never calls a failures-only one clean", () => {
    const groups = restGroups([
      wave,
      venom,
      mechanic("fangs", [], { group: "clean" }),
      mechanic("bile", [], { group: "none_logged" }),
      mechanic("burst", [], { group: "absent" }),
      mechanic("vapor", [], { group: "no_rule" }),
      mechanic("surge", [time(1, [], { outcome: "clean", after_wipe: true })], { group: "absent" }),
    ]);
    expect(groups.map((g) => [g.id, g.mechanics.map((m) => m.mechanic_id)])).toEqual([
      ["under", ["venom"]],
      ["clean", ["fangs"]],
      ["none_logged", ["bile"]],
      ["late", ["surge"]],
      ["absent", ["burst"]],
      ["no_rule", ["vapor"]],
    ]);
    expect(groups.find((g) => g.id === "none_logged")!.title).toBe("No failure logged");
  });
});

describe("the pulls before", () => {
  const at = (fight: number, outcome: string, failures = 0, over = {}) => ({
    fight,
    outcome,
    failures,
    after_wipe: false,
    players: failures ? [{ actor_id: 1, failures, failures_after_wipe: 0 }] : [],
    ...over,
  });
  const night = {
    pulls: [1, 2, 3, 4, 5, 6, 7].map((fight) => ({
      fight,
      label: `P${fight}`,
      state: fight === 2 ? "pending" : fight === 3 ? "stale" : "ready",
    })),
    mechanics: [
      {
        mechanic_id: "fangs",
        basis: "all",
        occurrences: [
          at(1, "clean"),
          at(2, "clean"),
          at(4, "failed", 3, { players: [{ actor_id: 1, failures: 3, failures_after_wipe: 1 }] }),
          at(5, "failed", 2, { after_wipe: true }),
          at(6, "unresolved"),
          at(7, "clean"),
        ],
      },
      { mechanic_id: "bile", basis: "failures_only", occurrences: [] },
    ],
  } as unknown as BossMechanicsData;

  it("marks each by what happened before it was decided", () => {
    expect([1, 4, 5, 6, 7].map((f) => markOf(night, "fangs", f))).toEqual([
      { mark: "clean", failures: 0 },
      { mark: "failed", failures: 2 },
      { mark: "none", failures: 0 },
      { mark: "unresolved", failures: 0 },
      { mark: "clean", failures: 0 },
    ]);
  });

  it.each([2, 3])("has no mark for pull %i, which isn't worked out, whatever it holds", (fight) => {
    expect(markOf(night, "fangs", fight).mark).toBeNull();
    expect(pullMarkLabel({ fight, label: "P2", mark: null, failures: 0 })).toBe("P2: not ready");
  });

  it("is blank, never clean, where the log shows only failures", () => {
    expect(markOf(night, "bile", 1).mark).toBe("blank");
    expect(pullMarkLabel({ fight: 1, label: "P1", mark: "blank", failures: 0 })).toBe("P1: no failure logged");
  });

  it("shows this pull and four before it", () => {
    expect(lastPulls(night, "fangs", 6).map((p) => p.fight)).toEqual([2, 3, 4, 5, 6]);
    expect(lastPulls(night, "fangs", 1).map((p) => p.fight)).toEqual([1]);
  });
});
