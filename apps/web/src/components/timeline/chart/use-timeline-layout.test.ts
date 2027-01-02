import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { replaceFocus } from "@/lib/focus";

import {
  CHANNELS_STORAGE_KEY,
  presetSettings,
  resetChannelStoreForTests,
  serializeSettings,
  type ChannelActions,
  type ChannelSettings,
} from "../channels";
import { useTimelineLayout } from "./use-timeline-layout";

const OWN: ChannelSettings = {
  ...presetSettings("damage", true, 220),
  preset: "custom",
  enabled: ["deaths", "burn-windows"],
};
const RAW = serializeSettings(OWN);

const stored = () => window.localStorage.getItem(CHANNELS_STORAGE_KEY);
const search = () => window.location.search;

function open(query: string, own: ChannelSettings = OWN) {
  window.history.replaceState(null, "", `/r/A/p/1/replay${query}`);
  window.localStorage.setItem(CHANNELS_STORAGE_KEY, serializeSettings(own));
  resetChannelStoreForTests();
  const write = vi.spyOn(Storage.prototype, "setItem");
  return { write, view: renderHook(() => useTimelineLayout()).result };
}

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

/** Everything the controls can do. */
const ACTIONS: { [K in keyof ChannelActions]: (a: ChannelActions) => void } = {
  pickPreset: (a) => a.pickPreset("everything"),
  toggle: (a) => a.toggle("utility"),
  move: (a) => a.move("deaths", -1),
  moveTo: (a) => a.moveTo("deaths", 0),
  reset: (a) => a.reset(),
  setMechanicsOpen: (a) => a.setMechanicsOpen(true),
  setDamageSourcesOpen: (a) => a.setDamageSourcesOpen(false),
  setLabelWidth: (a) => a.setLabelWidth(300),
};

describe("a visit", () => {
  it("shows the link's preset in the reader's label width, and says where they came from", () => {
    const { view, write } = open("?preset=survival&from=throughput&t=1000-2000");
    expect(view.current.settings).toEqual(presetSettings("survival", true, 220));
    expect(view.current.visit).toMatchObject({ preset: "survival", from: "throughput", changed: false });
    expect(write).not.toHaveBeenCalled();
  });

  it.each(Object.keys(ACTIONS) as Array<keyof ChannelActions>)("%s changes what is drawn and saves nothing", (name) => {
    const { view, write } = open("?preset=survival");
    const before = view.current.settings;
    act(() => ACTIONS[name](view.current.actions));
    expect(view.current.settings).not.toEqual(before);
    expect(view.current.visit).not.toBeNull();
    expect(write).not.toHaveBeenCalled();
    expect(stored()).toBe(RAW);
    act(() => view.current.visit!.leave());
    expect(view.current.settings).toEqual(OWN);
    expect(write).not.toHaveBeenCalled();
  });

  it("says the reader changed it, until they change it back", () => {
    const { view } = open("?preset=survival");
    act(() => view.current.actions.toggle("utility"));
    expect(view.current.visit!.changed).toBe(true);
    act(() => view.current.actions.toggle("utility"));
    expect(view.current.visit!.changed).toBe(false);
    act(() => view.current.actions.pickPreset("custom"));
    expect(view.current.visit!.changed).toBe(false);
    expect(view.current.settings.preset).toBe("custom");
  });

  it("two changes in one go both count", () => {
    const { view } = open("?preset=survival");
    act(() => {
      view.current.actions.toggle("utility");
      view.current.actions.toggle("deaths");
    });
    expect(view.current.settings.enabled).toContain("utility");
    expect(view.current.settings.enabled).not.toContain("deaths");
  });

  it("the address follows another preset, and changes to the one before are gone", () => {
    const { view } = open("?preset=survival&from=deaths");
    act(() => view.current.actions.toggle("utility"));
    act(() => view.current.actions.pickPreset("everything"));
    expect(search()).toBe("?preset=everything&from=deaths");
    expect(view.current.visit).toMatchObject({ preset: "everything", from: "deaths", changed: false });
    act(() => view.current.actions.pickPreset("survival"));
    expect(view.current.settings.enabled).not.toContain("utility");
  });

  it("Keep this layout saves what is drawn and ends the visit", () => {
    const { view, write } = open("?preset=survival&from=deaths&t=1000-2000");
    act(() => view.current.actions.toggle("utility"));
    const kept = view.current.settings;
    act(() => view.current.visit!.keep());
    expect(write).toHaveBeenCalledOnce();
    expect(stored()).toBe(serializeSettings(kept));
    expect(view.current.visit).toBeNull();
    expect(view.current.settings).toEqual(kept);
    expect(search()).toBe("?t=1000-2000");
  });

  it("ends when the preset leaves the address, and a preset opened again starts fresh", () => {
    const { view } = open("?preset=survival");
    act(() => view.current.visit!.leave());
    expect(search()).toBe("");
    expect(view.current.settings).toEqual(OWN);
    act(() => view.current.actions.setMechanicsOpen(true));
    expect(JSON.parse(stored()!).mechanicsOpen).toBe(true);
  });
});

describe("no visit", () => {
  it.each(["", "?preset=custom", "?preset=nothing", "?from=deaths"])("on the reader's own layout for %j", (query) => {
    const { view } = open(query);
    expect(view.current.visit).toBeNull();
    expect(view.current.settings).toEqual(OWN);
  });

  it("when the link's preset is the reader's own: changes are saved, and end the link's preset", () => {
    const { view } = open("?preset=survival&t=5", presetSettings("survival"));
    expect(view.current.visit).toBeNull();
    act(() => view.current.actions.setLabelWidth(200));
    expect(search()).toBe("?preset=survival&t=5");
    act(() => view.current.actions.toggle("utility"));
    expect(search()).toBe("?t=5");
    expect(view.current.visit).toBeNull();
    expect(JSON.parse(stored()!).enabled).toContain("utility");
  });

  it("after picking the reader's own preset by name", () => {
    const { view, write } = open("?preset=survival&from=deaths", presetSettings("damage"));
    act(() => view.current.actions.pickPreset("damage"));
    expect(view.current.visit).toBeNull();
    expect(search()).toBe("");
    expect(write).not.toHaveBeenCalled();
  });
});

it("a change of the focus leaves the visit alone", () => {
  const { view } = open("?preset=survival");
  act(() => view.current.actions.toggle("utility"));
  act(() => replaceFocus({ ref: "r", t: { startMs: 1, endMs: 900 } }));
  expect(view.current.visit).toMatchObject({ preset: "survival", changed: true });
});
