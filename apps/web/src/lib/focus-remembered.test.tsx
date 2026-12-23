import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FOCUS_STORAGE_KEY, parseRemembered, rememberedFollow, useFocusActions, useRememberedFocus } from "@/lib/focus";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));

const at = (url: string) => window.history.replaceState(null, "", url);
const follow = () => new URLSearchParams(window.location.search).get("follow");
const pick = (id: number | null) => {
  const { result } = renderHook(() => useFocusActions());
  act(() => result.current.setFollow(id));
};
const open = (url: string, code: string) => {
  cleanup();
  at(url);
  renderHook(() => useRememberedFocus(code));
};

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  at("/");
});

describe("the remembered focus player", () => {
  it("comes back on another pull of its report, and on no other report", () => {
    at("/r/A/p/1");
    pick(7);
    open("/r/A/p/2/deaths", "A");
    expect(follow()).toBe("7");
    open("/r/B/p/1", "B");
    expect(follow()).toBeNull();
  });

  it("gives way to a link's own follow, which it does not remember", () => {
    at("/r/A/p/1");
    pick(7);
    open("/r/A/p/1?follow=9", "A");
    expect(follow()).toBe("9");
    expect(rememberedFollow("A")).toBe(7);
  });

  it("is forgotten when the reader picks nobody", () => {
    at("/r/A/p/1");
    pick(7);
    pick(null);
    expect(rememberedFollow("A")).toBeNull();
    open("/r/A/p/2", "A");
    expect(follow()).toBeNull();
  });

  it("reads anything unreadable as nothing", () => {
    for (const raw of [null, "x", "{}", '[["A","7"],["A",0]]']) expect(parseRemembered(raw), String(raw)).toEqual([]);
    window.localStorage.setItem(FOCUS_STORAGE_KEY, "nope");
    expect(rememberedFollow("A")).toBeNull();
  });
});
