// apps/web/src/lib/stored-setting.test.tsx: the five settings this browser keeps in localStorage, each through its own
// hook: the saved bytes, a storage that refuses or holds rubbish, and a change made in another tab. Module state (the
// in-memory fallback, which never retries a storage that refused once) is fresh in every test.

import { act, renderHook } from "@testing-library/react";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

interface Reader {
  value: unknown;
  /** Write the current value back unchanged. */
  save(): void;
  /** Make the setting's one change. */
  change(): void;
}

interface Case {
  name: string;
  key: string;
  load(): Promise<() => Reader>;
  /** A value as it is saved, other than the default, and what the reader sees for it. */
  saved: string;
  value: unknown;
  fallback: unknown;
  /** What `change` saves over `saved`, and what the reader then sees. */
  changed: string;
  changedValue: unknown;
  /** What `change` saves over the default, and what the reader then sees. */
  fromDefault: string;
  fromDefaultValue: unknown;
  broken: readonly string[];
}

const LAYERS = {
  trails: true, names: false, npcs: true, hits: true, casts: true, judged: true, findings: true, frontals: true,
  bursts: true, shields: false, kicks: true, tanks: false, marked: true, dispels: true, control: true, lethal: true,
  soaks: true, merges: true, drops: false, placed: true, grips: true, followed: true, feed: true,
}; // fmt: skip
const layersRaw = (over: Partial<typeof LAYERS>) => JSON.stringify({ layers: { ...LAYERS, ...over } });

const ORDER = [
  "deaths", "mechanics", "taken-vs-healing", "dispels", "tanks", "damage-windows", "healer-cooldowns",
  "raid-defensives", "externals", "burn-windows", "raid-buffs", "offensives", "utility", "damage-done",
]; // fmt: skip
const DEFAULT_CHANNEL_ORDER = ["mechanics", "deaths", "taken-vs-healing", "dispels", ...ORDER.slice(4)];
const channels = (over: object) => ({
  preset: "custom",
  enabled: ["deaths", "tanks"],
  order: ORDER,
  mechanicsOpen: false,
  damageSourcesOpen: true,
  labelWidth: 200,
  ...over,
});
const channelsRaw = (over: object) => JSON.stringify({ v: 1, ...channels(over) });
const DEFAULT_CHANNELS = channels({
  preset: "mechanics",
  enabled: ["mechanics", "deaths", "taken-vs-healing", "dispels"],
  order: DEFAULT_CHANNEL_ORDER,
  mechanicsOpen: true,
  damageSourcesOpen: false,
  labelWidth: 150,
});

const CASES: readonly Case[] = [
  {
    name: "the rail",
    key: "khadbot-pull-rail",
    load: async () => {
      const { useRailCollapsed } = await import("@/components/pull/rail-state");
      return function useReader() {
        const { collapsed, setCollapsed, toggle } = useRailCollapsed();
        return { value: collapsed, save: () => setCollapsed(collapsed), change: toggle };
      };
    },
    saved: "collapsed",
    value: true,
    fallback: false,
    changed: "open",
    changedValue: false,
    fromDefault: "collapsed",
    fromDefaultValue: true,
    broken: ["", "true", '"collapsed"', "{not json"],
  },
  {
    name: "the layout",
    key: "khadbot.pull-layout.v1",
    load: async () => {
      const { useLayoutPreference } = await import("@/components/replay/layout-state");
      return function useReader() {
        const { preference, setLayout, setWindow } = useLayoutPreference();
        return { value: preference, save: () => setLayout(preference.layout), change: () => setWindow(30_000) };
      };
    },
    saved: '{"layout":"beside","windowMs":120000}',
    value: { layout: "beside", windowMs: 120_000 },
    fallback: { layout: "stacked", windowMs: 60_000 },
    changed: '{"layout":"beside","windowMs":30000}',
    changedValue: { layout: "beside", windowMs: 30_000 },
    fromDefault: '{"layout":"stacked","windowMs":30000}',
    fromDefaultValue: { layout: "stacked", windowMs: 30_000 },
    broken: ["", "{not json", "null", "7", "[]", '{"layout":"sideways","windowMs":1}'],
  },
  {
    name: "the replay's layers",
    key: "khadbot.replay.v1",
    load: async () => {
      const { useReplayLayers } = await import("@/components/replay/settings");
      return function useReader() {
        const { layers, toggle } = useReplayLayers();
        const twice = () => {
          toggle("trails");
          toggle("trails");
        };
        return { value: layers, save: twice, change: () => toggle("names") };
      };
    },
    saved: layersRaw({ trails: false, shields: true }),
    value: { ...LAYERS, trails: false, shields: true },
    fallback: LAYERS,
    changed: layersRaw({ trails: false, shields: true, names: true }),
    changedValue: { ...LAYERS, trails: false, shields: true, names: true },
    fromDefault: layersRaw({ names: true }),
    fromDefaultValue: { ...LAYERS, names: true },
    broken: ["", "{not json", "null", "7", '{"layers":7}', '{"layers":{"trails":"no"}}'],
  },
  {
    name: "the replay's lens",
    key: "khadbot.replay.lens.v1",
    load: async () => {
      const { useReplayLens } = await import("@/components/replay/lens-setting");
      return function useReader() {
        const { lens, setLens } = useReplayLens();
        return { value: lens, save: () => setLens(lens), change: () => setLens("followed") };
      };
    },
    saved: "moment",
    value: "moment",
    fallback: "everyone",
    changed: "followed",
    changedValue: "followed",
    fromDefault: "followed",
    fromDefaultValue: "followed",
    broken: ["", '"moment"', "{not json", "sideways"],
  },
  {
    name: "the timeline's channels",
    key: "khadbot-timeline-channels",
    load: async () => {
      const { useSavedSettings, writeSettings, setLabelWidth } = await import("@/components/timeline/channels");
      return function useReader() {
        const settings = useSavedSettings();
        return {
          value: settings,
          save: () => writeSettings(settings),
          change: () => writeSettings(setLabelWidth(settings, 250)),
        };
      };
    },
    saved: channelsRaw({}),
    value: channels({}),
    fallback: DEFAULT_CHANNELS,
    changed: channelsRaw({ labelWidth: 250 }),
    changedValue: channels({ labelWidth: 250 }),
    fromDefault: JSON.stringify({ v: 1, ...DEFAULT_CHANNELS, labelWidth: 250 }),
    fromDefaultValue: { ...DEFAULT_CHANNELS, labelWidth: 250 },
    broken: ["", "{not json", "null", "7", "[]", '{"v":2,"preset":"custom"}', '{"v":1,"preset":"none"}'],
  },
];

const refuse = (method: "getItem" | "setItem") =>
  vi.spyOn(Storage.prototype, method).mockImplementation(() => {
    throw new DOMException("refused", "SecurityError");
  });

const otherTab = (key: string | null) => act(() => void window.dispatchEvent(new StorageEvent("storage", { key })));

beforeEach(() => {
  window.localStorage.clear();
  vi.resetModules();
});

afterEach(() => vi.restoreAllMocks());

describe.each(CASES)("$name", (c) => {
  it("reads what is saved and writes the same bytes back", async () => {
    window.localStorage.setItem(c.key, c.saved);
    const useReader = await c.load();
    const { result } = renderHook(() => useReader());
    expect(result.current.value).toEqual(c.value);

    const setItem = vi.spyOn(Storage.prototype, "setItem");
    act(() => result.current.save());
    expect(setItem).toHaveBeenLastCalledWith(c.key, c.saved);
    expect(window.localStorage.getItem(c.key)).toBe(c.saved);

    act(() => result.current.change());
    expect(window.localStorage.getItem(c.key)).toBe(c.changed);
    expect(result.current.value).toEqual(c.changedValue);
    expect(window.localStorage.length).toBe(1);
  });

  it("gives the default for nothing saved or a value of the wrong shape", async () => {
    const useReader = await c.load();
    const { result, rerender } = renderHook(() => useReader());
    expect(result.current.value).toEqual(c.fallback);
    for (const raw of c.broken) {
      window.localStorage.setItem(c.key, raw);
      rerender();
      expect(result.current.value, raw).toEqual(c.fallback);
    }
  });

  it("holds a change for the page's life when reading throws, and asks no more", async () => {
    window.localStorage.setItem(c.key, c.saved);
    const getItem = refuse("getItem");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const useReader = await c.load();
    const { result } = renderHook(() => useReader());
    expect(result.current.value).toEqual(c.fallback);

    act(() => result.current.change());
    expect(result.current.value).toEqual(c.fromDefaultValue);
    expect(renderHook(() => useReader()).result.current.value).toEqual(c.fromDefaultValue);
    expect(getItem).toHaveBeenCalledTimes(1);
    expect(setItem).not.toHaveBeenCalled();
  });

  it("holds a change for the page's life when writing throws", async () => {
    window.localStorage.setItem(c.key, c.saved);
    const setItem = refuse("setItem");
    const useReader = await c.load();
    const { result } = renderHook(() => useReader());
    expect(result.current.value).toEqual(c.value);

    act(() => result.current.change());
    expect(result.current.value).toEqual(c.changedValue);
    act(() => result.current.change());
    expect(renderHook(() => useReader()).result.current.value).toEqual(result.current.value);
    expect(setItem).toHaveBeenCalledTimes(1);
  });

  it("follows another tab, on its key or a cleared storage", async () => {
    const useReader = await c.load();
    let renders = 0;
    const { result } = renderHook(() => {
      renders += 1;
      return useReader();
    });

    window.localStorage.setItem(c.key, c.saved);
    await otherTab("some-other-key");
    expect(result.current.value).toEqual(c.fallback);
    await otherTab(c.key);
    expect(result.current.value).toEqual(c.value);

    const settled = renders;
    const value = result.current.value;
    await otherTab(c.key);
    expect(renders).toBe(settled);
    expect(result.current.value).toBe(value);

    window.localStorage.clear();
    await otherTab(null);
    expect(result.current.value).toEqual(c.fallback);
  });

  it("listens for storage from the first reader to the last", async () => {
    const useReader = await c.load();
    const add = vi.spyOn(window, "addEventListener");
    const remove = vi.spyOn(window, "removeEventListener");
    const count = (spy: typeof add | typeof remove) => spy.mock.calls.filter(([type]) => type === "storage").length;

    const first = renderHook(() => useReader());
    const second = renderHook(() => useReader());
    expect(count(add)).toBe(1);
    first.unmount();
    expect(count(remove)).toBe(0);
    second.unmount();
    expect(count(remove)).toBe(1);
  });

  it("renders the default on the server", async () => {
    window.localStorage.setItem(c.key, c.saved);
    const useReader = await c.load();
    let seen: unknown;
    function Probe() {
      seen = useReader().value;
      return null;
    }
    renderToString(createElement(Probe));
    expect(seen).toEqual(c.fallback);
  });
});
