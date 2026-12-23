import { describe, expect, it } from "vitest";

import { causeWords, endedLine, isReset, type Cause } from "./cause";

const cause = (over: Partial<Cause> = {}): Cause => ({ short: "Malignance", basis: "cause", sure: true, cause: "mechanic", ...over });
const wipe = (over: object = {}) => ({
  outcome: "wipe" as const,
  duration_ms: 120_000,
  cause: { ...cause(), sources: [] },
  cause_state: "ready" as const,
  ...over,
});

describe("causeWords", () => {
  it("says the story's short cause", () => {
    expect(causeWords(cause())).toBe("Malignance");
    expect(causeWords(cause({ short: "Tank died", cause: "tanks" }))).toBe("Tank died");
  });

  it("keeps an unsure cause unsure, and an event in lower case after it", () => {
    expect(causeWords(cause({ sure: false }))).toBe("Probably Malignance");
    expect(causeWords(cause({ sure: false, short: "Tank died", cause: "tanks" }))).toBe("Probably tank died");
  });

  it("never says probably without a cause", () => {
    expect(causeWords(cause({ short: "No clear cause", basis: "facts", sure: false, cause: null }))).toBe("No clear cause");
    expect(causeWords(cause({ short: "Reset", basis: "short", sure: false, cause: null }))).toBe("Reset");
  });
});

it("reads a reset from the served basis alone", () => {
  expect(isReset(cause({ short: "Ended early", basis: "short" }))).toBe(true);
  expect(isReset(cause({ short: "Ended early", basis: "facts" }))).toBe(false);
});

describe("endedLine", () => {
  it("is the cause of a wipe and the length of a kill", () => {
    expect(endedLine(wipe())).toEqual({ text: "Malignance", state: "known" });
    expect(endedLine(wipe({ outcome: "kill", duration_ms: 391_000 })).text).toBe("Killed in 6:31");
  });

  it("tells a pull not worked out, or worked out under old rules, from one with no clear cause", () => {
    const none = endedLine(wipe({ cause: { ...cause({ short: "No clear cause", basis: "facts", sure: false }), sources: [] } }));
    const pending = endedLine(wipe({ cause: null, cause_state: "pending" }));
    const stale = endedLine(wipe({ cause: null, cause_state: "stale" }));
    expect(none).toEqual({ text: "No clear cause", state: "known" });
    expect([pending.state, stale.state]).toEqual(["pending", "stale"]);
    expect(new Set([none.text, pending.text, stale.text]).size).toBe(3);
    expect(pending.why && stale.why).toBeTruthy();
  });
});
