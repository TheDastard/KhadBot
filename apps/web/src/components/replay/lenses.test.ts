import { afterEach, describe, expect, it } from "vitest";

import { DEFAULT_LENS, DIMMED_ALPHA, LENSES, lensAlpha, lensKeeps } from "./lenses";
import { LENS_STORAGE_KEY, parseLens, resetLensStoreForTests } from "./lens-setting";
import type { Selection } from "./selection";
import type { Unit } from "./tracks";

const unit = (key: string, name: string) => ({ key, name, kind: "player" }) as Unit;
const players = [unit("1", "Ann"), unit("2", "Bo"), unit("3", "Cy")];
const selection = { tMs: 10_000, involved: ["Bo", "Boss"] } as Selection;

afterEach(() => {
  window.localStorage.removeItem(LENS_STORAGE_KEY);
  resetLensStoreForTests();
});

describe("lenses", () => {
  it("are Everyone, This moment and Followed, in that order", () => {
    expect(LENSES.map((l) => l.label)).toEqual(["Everyone", "This moment", "Followed"]);
    expect(DEFAULT_LENS).toBe("everyone");
  });

  it("Everyone dims nobody", () => {
    expect(lensKeeps("everyone", { players, selection, followKey: "1", ms: 10_000 })).toBeNull();
  });

  it("This moment keeps the players the selection involves while its spots show", () => {
    const keeps = lensKeeps("moment", { players, selection, followKey: null, ms: 10_500 });
    expect([...keeps!]).toEqual(["2"]);
    expect(lensAlpha(keeps, "2")).toBe(1);
    expect(lensAlpha(keeps, "1")).toBe(DIMMED_ALPHA);
    expect(lensKeeps("moment", { players, selection, followKey: null, ms: 60_000 })).toBeNull();
    expect(lensKeeps("moment", { players, selection: null, followKey: null, ms: 0 })).toBeNull();
  });

  it("Followed keeps the followed player, and dims nobody without one", () => {
    expect([...lensKeeps("followed", { players, selection, followKey: "3", ms: 0 })!]).toEqual(["3"]);
    expect(lensKeeps("followed", { players, selection, followKey: null, ms: 0 })).toBeNull();
    expect(lensAlpha(null, "1")).toBe(1);
  });

  it("a saved lens reads back; anything else is Everyone", () => {
    expect(parseLens("followed")).toBe("followed");
    expect(parseLens("moment")).toBe("moment");
    expect(parseLens("nope")).toBe("everyone");
    expect(parseLens(null)).toBe("everyone");
  });
});
