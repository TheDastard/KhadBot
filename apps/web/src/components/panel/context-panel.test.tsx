import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { replaceFocus } from "@/lib/focus";

import { ContextPanel } from "./context-panel";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/components/pull/use-pull-context", () => ({ usePullContext: () => ({ names: undefined }) }));
// Every ref fails to load, so the panel shows its error view, which has a close button and no other requests.
vi.mock("@/components/pull/queries", () => ({
  useEvidence: (ref: string | null) =>
    ref
      ? { isPending: false, isError: true, error: new Error("nope"), refetch: vi.fn() }
      : { isPending: true, isError: false },
}));

const REF = "ev:A:1:death:2";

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

beforeEach(() => window.history.replaceState(null, "", "/r/A/p/1"));
afterEach(cleanup);

describe("ContextPanel", () => {
  it("is hidden below 1200 px while nothing is selected, and floats while a ref is open", () => {
    render(<Page />);
    const panel = screen.getByTestId("context-panel");
    expect(panel.className).toContain("max-[1199.98px]:hidden");
    act(() => screen.getByText("chip").click());
    expect(panel.className).not.toContain("max-[1199.98px]:hidden");
    expect(panel.className).toContain("fixed");
  });

  it("Escape in the panel clears the ref and returns focus to what opened it", () => {
    render(<Page />);
    const chip = screen.getByText("chip");
    act(() => {
      chip.focus();
      chip.click();
    });
    const close = screen.getByRole("button", { name: "Close panel" });
    act(() => close.focus());
    act(() => {
      fireEvent.keyDown(close, { key: "Escape" });
    });
    expect(new URLSearchParams(window.location.search).get("ref")).toBeNull();
    expect(screen.getByText("Nothing selected")).toBeTruthy();
    expect(document.activeElement).toBe(chip);
  });

  it("the close button returns focus to a chip for the ref when the page opened with it", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(REF)}`);
    render(<Page />);
    act(() => screen.getByRole("button", { name: "Close panel" }).click());
    expect(document.activeElement).toBe(screen.getByText("chip"));
  });

  it("after the page remounts (another pull's ref), returns focus to the new element for the ref", () => {
    const first = render(<Page />);
    act(() => {
      screen.getByText("chip").focus();
      screen.getByText("chip").click();
    });
    // A rail row for another pull navigates: the route shows its skeleton, then mounts a new page with the ref set.
    first.unmount();
    render(<Page />);
    const chip = screen.getByText("chip");
    const close = screen.getByRole("button", { name: "Close panel" });
    act(() => close.focus());
    act(() => {
      fireEvent.keyDown(close, { key: "Escape" });
    });
    expect(document.activeElement).toBe(chip);
  });
});
