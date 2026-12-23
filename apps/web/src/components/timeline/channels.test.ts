import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  CHANNELS_STORAGE_KEY,
  DEFAULT_ORDER,
  DEFAULT_SETTINGS,
  LABEL_COL_MAX,
  LABEL_COL_MIN,
  SELECTABLE_CHANNELS,
  moveChannel,
  moveChannelTo,
  parseSettings,
  pickPreset,
  presetSettings,
  resetChannels,
  resetChannelStoreForTests,
  serializeSettings,
  setDamageSourcesOpen,
  setLabelWidth,
  setMechanicsOpen,
  toggleChannel,
  visibleChannels,
  type ChannelSettings,
} from "./channels";
import { useTimelineLayout } from "./use-timeline-layout";

describe("presets", () => {
  it("defaults to Mechanics, open, with its channels first", () => {
    expect(DEFAULT_SETTINGS.preset).toBe("mechanics");
    expect(DEFAULT_SETTINGS.mechanicsOpen).toBe(true);
    expect(DEFAULT_SETTINGS.damageSourcesOpen).toBe(false);
    expect(visibleChannels(DEFAULT_SETTINGS)).toEqual(["mechanics", "deaths", "taken-vs-healing", "dispels"]);
    expect(DEFAULT_SETTINGS.order).toHaveLength(DEFAULT_ORDER.length);
  });

  it("puts back each preset's rows, order and mechanics fold", () => {
    const survival = pickPreset(DEFAULT_SETTINGS, "survival");
    expect(survival.preset).toBe("survival");
    expect(visibleChannels(survival)).toEqual([
      "damage-windows",
      "raid-defensives",
      "externals",
      "deaths",
      "taken-vs-healing",
      "dispels",
      "mechanics",
    ]);
    expect(survival.mechanicsOpen).toBe(false);

    const damage = pickPreset(survival, "damage");
    expect(visibleChannels(damage)).toEqual(["burn-windows", "raid-buffs", "offensives", "deaths"]);
    // The rest follow in the default order, off.
    expect(damage.order.slice(4)).toEqual(DEFAULT_ORDER.filter((id) => !damage.enabled.includes(id)));

    const everything = pickPreset(damage, "everything");
    expect(visibleChannels(everything)).toEqual(SELECTABLE_CHANNELS);
    expect(everything.enabled).toContain("utility");
    expect(everything.enabled).not.toContain("damage-done");

    const back = pickPreset(toggleChannel(everything, "utility"), "mechanics");
    expect(back).toEqual(DEFAULT_SETTINGS);
  });

  it("keeps the damage-sources fold across presets", () => {
    const open = setDamageSourcesOpen(DEFAULT_SETTINGS, true);
    expect(pickPreset(open, "damage").damageSourcesOpen).toBe(true);
  });

  it("Custom keeps the current mix", () => {
    const custom = pickPreset(pickPreset(DEFAULT_SETTINGS, "damage"), "custom");
    expect(custom.preset).toBe("custom");
    expect(visibleChannels(custom)).toEqual(visibleChannels(presetSettings("damage")));
  });
});

describe("changes", () => {
  it("toggling a channel switches to Custom", () => {
    const on = toggleChannel(DEFAULT_SETTINGS, "utility");
    expect(on.preset).toBe("custom");
    expect(on.enabled).toContain("utility");
    const off = toggleChannel(on, "deaths");
    expect(off.enabled).not.toContain("deaths");
  });

  it("never turns on the locked channel", () => {
    expect(toggleChannel(DEFAULT_SETTINGS, "damage-done")).toBe(DEFAULT_SETTINGS);
  });

  it("moving a channel switches to Custom; at an end nothing changes", () => {
    const moved = moveChannel(DEFAULT_SETTINGS, "deaths", -1);
    expect(moved.preset).toBe("custom");
    expect(moved.order.slice(0, 2)).toEqual(["deaths", "mechanics"]);
    expect(moveChannel(DEFAULT_SETTINGS, "mechanics", -1)).toBe(DEFAULT_SETTINGS);
    expect(moveChannel(DEFAULT_SETTINGS, "damage-done", 1)).toBe(DEFAULT_SETTINGS);
  });

  it("moves a channel to an index, clamped", () => {
    const moved = moveChannelTo(DEFAULT_SETTINGS, "utility", 0);
    expect(moved.order[0]).toBe("utility");
    expect(moveChannelTo(DEFAULT_SETTINGS, "mechanics", 99).order.at(-1)).toBe("mechanics");
    expect(moveChannelTo(DEFAULT_SETTINGS, "mechanics", 0)).toBe(DEFAULT_SETTINGS);
  });

  it("folds keep the preset", () => {
    const folded = setMechanicsOpen(DEFAULT_SETTINGS, false);
    expect(folded.preset).toBe("mechanics");
    expect(folded.mechanicsOpen).toBe(false);
  });

  it("reset gives Mechanics", () => {
    expect(resetChannels()).toEqual(DEFAULT_SETTINGS);
  });
});

describe("label column width", () => {
  it("starts at the narrowest and stays within the limits, whole", () => {
    expect(DEFAULT_SETTINGS.labelWidth).toBe(LABEL_COL_MIN);
    expect(setLabelWidth(DEFAULT_SETTINGS, 212.6).labelWidth).toBe(213);
    expect(setLabelWidth(DEFAULT_SETTINGS, 40).labelWidth).toBe(LABEL_COL_MIN);
    expect(setLabelWidth(DEFAULT_SETTINGS, 9_999).labelWidth).toBe(LABEL_COL_MAX);
    expect(setLabelWidth(DEFAULT_SETTINGS, LABEL_COL_MIN)).toBe(DEFAULT_SETTINGS);
  });

  it("is a layout choice: the preset stays, and picking a preset or resetting keeps it", () => {
    const wide = setLabelWidth(DEFAULT_SETTINGS, 240);
    expect(wide.preset).toBe("mechanics");
    expect(pickPreset(wide, "survival").labelWidth).toBe(240);
    expect(resetChannels(240)).toEqual({ ...DEFAULT_SETTINGS, labelWidth: 240 });
  });

  it("is saved, and settings saved before it existed read as the narrowest", () => {
    const wide = setLabelWidth(toggleChannel(DEFAULT_SETTINGS, "utility"), 260);
    expect(parseSettings(serializeSettings(wide)).labelWidth).toBe(260);
    const before = JSON.parse(serializeSettings(DEFAULT_SETTINGS));
    delete before.labelWidth;
    expect(parseSettings(JSON.stringify(before))).toEqual(DEFAULT_SETTINGS);
    expect(parseSettings(JSON.stringify({ ...before, labelWidth: "wide" })).labelWidth).toBe(LABEL_COL_MIN);
    expect(parseSettings(JSON.stringify({ ...before, labelWidth: 5_000 })).labelWidth).toBe(LABEL_COL_MAX);
  });
});

describe("storage format", () => {
  const custom: ChannelSettings = {
    ...moveChannel(toggleChannel(DEFAULT_SETTINGS, "utility"), "utility", -1),
    mechanicsOpen: false,
    damageSourcesOpen: true,
  };

  it("round-trips", () => {
    expect(parseSettings(serializeSettings(custom))).toEqual(custom);
    const folded = setMechanicsOpen(pickPreset(DEFAULT_SETTINGS, "survival"), true);
    expect(parseSettings(serializeSettings(folded))).toEqual(folded);
  });

  it.each([null, "", "not json", "[]", "42", "null", '{"v":2,"preset":"custom"}', '{"v":1,"preset":"nope"}'])(
    "falls back to the default on %j",
    (raw) => {
      expect(parseSettings(raw)).toEqual(DEFAULT_SETTINGS);
    },
  );

  it("drops unknown ids and duplicates, and never enables the locked channel", () => {
    const raw = JSON.stringify({
      v: 1,
      preset: "custom",
      enabled: ["deaths", "gone", "deaths", "damage-done", 7],
      order: ["deaths", "gone", ...DEFAULT_ORDER],
      mechanicsOpen: "yes",
    });
    const settings = parseSettings(raw);
    expect(settings.enabled).toEqual(["deaths"]);
    expect(settings.order).toEqual(["deaths", ...DEFAULT_ORDER.filter((id) => id !== "deaths")]);
    expect(settings.mechanicsOpen).toBe(DEFAULT_SETTINGS.mechanicsOpen);
    expect(settings.damageSourcesOpen).toBe(false);
  });

  it("adds a channel missing from a custom order at its default place, off", () => {
    // Saved before Dispels existed, with Deaths moved to the bottom.
    const order = [...DEFAULT_ORDER.filter((id) => id !== "dispels" && id !== "deaths"), "deaths"];
    const raw = JSON.stringify({ v: 1, preset: "custom", enabled: ["deaths"], order, mechanicsOpen: true });
    const settings = parseSettings(raw);
    expect(settings.order.indexOf("dispels")).toBe(settings.order.indexOf("taken-vs-healing") + 1);
    expect(settings.order.at(-1)).toBe("deaths");
    expect(settings.enabled).toEqual(["deaths"]);
  });

  it("puts a missing first channel at the top", () => {
    const raw = JSON.stringify({ v: 1, preset: "custom", enabled: [], order: DEFAULT_ORDER.slice(1) });
    expect(parseSettings(raw).order).toEqual(DEFAULT_ORDER);
  });

  it("rebuilds a named preset from its definition, so a channel it enables joins it", () => {
    const raw = JSON.stringify({
      v: 1,
      preset: "mechanics",
      enabled: ["mechanics", "deaths"],
      order: ["mechanics", "deaths"],
      mechanicsOpen: false,
      damageSourcesOpen: true,
    });
    expect(parseSettings(raw)).toEqual({ ...DEFAULT_SETTINGS, mechanicsOpen: false, damageSourcesOpen: true });
  });
});

describe("the saved layout", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetChannelStoreForTests();
  });
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("starts on the default and saves every change under one key", () => {
    const { result } = renderHook(() => useTimelineLayout());
    expect(result.current.settings).toEqual(DEFAULT_SETTINGS);
    act(() => result.current.actions.toggle("utility"));
    expect(result.current.settings.preset).toBe("custom");
    const saved = JSON.parse(window.localStorage.getItem(CHANNELS_STORAGE_KEY) ?? "{}");
    expect(saved).toMatchObject({ v: 1, preset: "custom", mechanicsOpen: true, damageSourcesOpen: false });
    expect(saved.enabled).toContain("utility");
    expect(Object.keys(saved).sort()).toEqual([
      "damageSourcesOpen",
      "enabled",
      "labelWidth",
      "mechanicsOpen",
      "order",
      "preset",
      "v",
    ]);
  });

  it("reads what an earlier page saved, and every caller shares it", () => {
    window.localStorage.setItem(CHANNELS_STORAGE_KEY, serializeSettings(presetSettings("damage")));
    const a = renderHook(() => useTimelineLayout());
    const b = renderHook(() => useTimelineLayout());
    expect(a.result.current.settings.preset).toBe("damage");
    act(() => a.result.current.actions.reset());
    expect(b.result.current.settings).toEqual(DEFAULT_SETTINGS);
  });

  it("keeps working in memory when storage refuses", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    const { result } = renderHook(() => useTimelineLayout());
    act(() => result.current.actions.pickPreset("survival"));
    expect(result.current.settings.preset).toBe("survival");
    act(() => result.current.actions.setDamageSourcesOpen(true));
    expect(result.current.settings.damageSourcesOpen).toBe(true);
  });
});
