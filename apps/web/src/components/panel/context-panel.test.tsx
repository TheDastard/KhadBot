import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { replaceFocus } from "@/lib/focus";

import { ContextPanel, EMPTY_TRAIL, nextTrail } from "./context-panel";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/components/pull/use-pull-context", () => ({ usePullContext: () => ({ names: undefined }) }));
// Every ref fails to load, so the window shows its error view, which makes no other requests.
vi.mock("@/components/pull/queries", () => ({
  useEvidence: (ref: string | null) =>
    ref
      ? { isPending: false, isError: true, error: new Error("nope"), refetch: vi.fn() }
      : { isPending: true, isError: false },
}));

const REF = "ev:A:1:death:2";
const OTHER = "ev:A:1:death:3";
const THIRD = "ev:A:1:event:7";

function Page() {
  return (
    <>
      <button type="button" data-ref={REF} onClick={() => replaceFocus({ ref: REF })}>
        chip
      </button>
      <ContextPanel code="A" fight={1} />
    </>
  );
}

const currentRef = () => new URLSearchParams(window.location.search).get("ref");
const dialog = () => screen.queryByTestId("context-panel");

function openFromChip() {
  const chip = screen.getByText("chip");
  act(() => {
    chip.focus();
    chip.click();
  });
  return chip;
}

beforeEach(() => window.history.replaceState(null, "", "/r/A/p/1"));
afterEach(cleanup);

describe("nextTrail", () => {
  it("adds refs, steps to neighbours, drops what was ahead and resets on close", () => {
    let t = nextTrail(EMPTY_TRAIL, "a");
    t = nextTrail(t, "b");
    t = nextTrail(t, "c");
    expect(t).toEqual({ entries: ["a", "b", "c"], index: 2 });
    expect(nextTrail(t, "c")).toBe(t);
    t = nextTrail(t, "b");
    expect(t).toEqual({ entries: ["a", "b", "c"], index: 1 });
    t = nextTrail(t, "d");
    expect(t).toEqual({ entries: ["a", "b", "d"], index: 2 });
    expect(nextTrail(t, null)).toBe(EMPTY_TRAIL);
  });
});

describe("ContextPanel", () => {
  it("is closed while nothing is selected and opens as a modal dialog on a ref", () => {
    render(<Page />);
    expect(dialog()).toBeNull();
    openFromChip();
    const win = screen.getByRole("dialog");
    expect(win.dataset.testid).toBe("context-panel");
    expect(win.querySelector('[data-panel-kind="error"]')).not.toBeNull();
    expect(screen.getByRole("dialog", { name: "Death 2" })).toBe(win);
    // One close button: the title bar's.
    expect(screen.getAllByRole("button", { name: /close/i })).toHaveLength(1);
  });

  it("Escape clears the ref and returns focus to what opened it", async () => {
    render(<Page />);
    const chip = openFromChip();
    act(() => {
      fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    });
    expect(currentRef()).toBeNull();
    expect(dialog()).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(chip));
  });

  it("a click on the dimmed page closes it", async () => {
    render(<Page />);
    openFromChip();
    const overlay = document.querySelector<HTMLElement>('[data-slot="dialog-overlay"]')!;
    // Radix starts listening for outside presses a tick after opening, and closes on the click that follows.
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
    act(() => {
      fireEvent.pointerDown(overlay, { button: 0 });
      fireEvent.click(overlay);
    });
    expect(currentRef()).toBeNull();
  });

  it("Close returns focus to a chip for the ref when the page opened with it", async () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(REF)}`);
    render(<Page />);
    act(() => screen.getByRole("button", { name: "Close" }).click());
    expect(currentRef()).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByText("chip")));
  });

  it("after the page remounts (another pull's ref), returns focus to the new element for the ref", async () => {
    const first = render(<Page />);
    openFromChip();
    // A chip for another pull navigates: the route shows its skeleton, then mounts a new page with the ref set.
    first.unmount();
    render(<Page />);
    const chip = screen.getByText("chip");
    act(() => {
      fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    });
    await waitFor(() => expect(document.activeElement).toBe(chip));
  });

  it("Back and Forward walk the refs opened in the window, without browser history", () => {
    render(<Page />);
    openFromChip();
    const back = screen.getByRole("button", { name: "Back" });
    const forward = screen.getByRole("button", { name: "Forward" });
    expect(back).toHaveProperty("disabled", true);
    expect(forward).toHaveProperty("disabled", true);
    const length = window.history.length;
    // Chips inside the window replace its content.
    act(() => replaceFocus({ ref: OTHER }));
    act(() => replaceFocus({ ref: THIRD }));
    expect(screen.getByRole("dialog", { name: "Event 7" })).toBeTruthy();
    act(() => back.click());
    expect(currentRef()).toBe(OTHER);
    act(() => back.click());
    expect(currentRef()).toBe(REF);
    expect(back).toHaveProperty("disabled", true);
    act(() => forward.click());
    expect(currentRef()).toBe(OTHER);
    act(() => forward.click());
    expect(currentRef()).toBe(THIRD);
    expect(forward).toHaveProperty("disabled", true);
    expect(window.history.length).toBe(length);
  });

  it("starts a new list each time it opens", () => {
    render(<Page />);
    openFromChip();
    act(() => replaceFocus({ ref: OTHER }));
    act(() => screen.getByRole("button", { name: "Close" }).click());
    openFromChip();
    expect(screen.getByRole("button", { name: "Back" })).toHaveProperty("disabled", true);
  });
});
