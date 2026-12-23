import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { replaceFocus } from "@/lib/focus";
import { parseRef } from "@/lib/refs";

import { clampPosition, ContextPanel, EMPTY_TRAIL, nextTrail, windowTitle } from "./context-panel";
import { openEvidence, resetOpenRequestForTests, selectQuietly } from "./open-request";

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

// The error view stands in for every view; it carries a zoom action like the death view's.
vi.mock("./views", async (original) => {
  const actual = await original<typeof import("./views")>();
  const { useZoomTimeline } = await import("./frame");
  function ErrorView() {
    const zoom = useZoomTimeline();
    return (
      <div data-panel-kind="error">
        <button type="button" onClick={() => zoom({ startMs: 1000, endMs: 11000 })}>
          Zoom
        </button>
      </div>
    );
  }
  return { ...actual, ErrorView };
});

const REF = "ev:A:1:death:2";
const OTHER = "ev:A:1:death:3";
const THIRD = "ev:A:1:event:7";

function Page() {
  return (
    <>
      <button type="button" data-ref={REF} onClick={() => replaceFocus({ ref: REF })}>
        chip
      </button>
      <button type="button" data-ref={OTHER} onClick={() => replaceFocus({ ref: OTHER })}>
        other chip
      </button>
      <ContextPanel code="A" fight={1} />
    </>
  );
}

const currentRef = () => new URLSearchParams(window.location.search).get("ref");
const dialog = () => screen.queryByTestId("context-panel");
const mode = () => dialog()?.dataset.mode;
const scrim = () => document.querySelector('[data-slot="dialog-overlay"]');
const press = (name: string) => act(() => screen.getByRole("button", { name }).click());
// Radix starts listening for outside presses a tick after its content mounts.
const tick = () => act(() => new Promise((resolve) => setTimeout(resolve, 0)));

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

describe("clampPosition", () => {
  it("keeps the whole title bar inside the viewport", () => {
    const vp = { width: 1024, height: 768 };
    expect(clampPosition({ x: 100, y: 100 }, 448, vp)).toEqual({ x: 100, y: 100 });
    expect(clampPosition({ x: -20, y: -5 }, 448, vp)).toEqual({ x: 0, y: 0 });
    expect(clampPosition({ x: 900, y: 900 }, 448, vp)).toEqual({ x: 576, y: 728 });
    // A window wider than the viewport sits at its left edge.
    expect(clampPosition({ x: 50, y: 10 }, 2000, vp)).toEqual({ x: 0, y: 10 });
  });
});

describe("ContextPanel inspector", () => {
  afterEach(() => vi.restoreAllMocks());

  function popOut() {
    openFromChip();
    press("Pop out");
    expect(mode()).toBe("inspector");
  }

  it("Pop out and Back to dialog switch in place, keeping the ref and the Back list", () => {
    render(<Page />);
    openFromChip();
    act(() => replaceFocus({ ref: OTHER }));
    expect(mode()).toBe("dialog");
    expect(scrim()).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Move window" })).toBeNull();
    press("Pop out");
    expect(mode()).toBe("inspector");
    expect(scrim()).toBeNull();
    expect(currentRef()).toBe(OTHER);
    expect(screen.getByRole("dialog", { name: "Death 3" })).toBe(dialog());
    // Focus moves to the title bar's first control, the grip.
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Move window" }));
    expect(screen.getByRole("button", { name: "Back" })).toHaveProperty("disabled", false);
    press("Back to dialog");
    expect(mode()).toBe("dialog");
    expect(scrim()).not.toBeNull();
    expect(currentRef()).toBe(OTHER);
    expect(dialog()!.contains(document.activeElement)).toBe(true);
    press("Back");
    expect(currentRef()).toBe(REF);
  });

  it("a click on the page opens its ref in the inspector, keeps focus there and never closes it", async () => {
    render(<Page />);
    popOut();
    await tick();
    const other = screen.getByText("other chip");
    act(() => {
      fireEvent.pointerDown(other, { button: 0 });
      other.focus();
      other.click();
    });
    expect(currentRef()).toBe(OTHER);
    expect(mode()).toBe("inspector");
    expect(screen.getByRole("dialog", { name: "Death 3" })).toBe(dialog());
    expect(document.activeElement).toBe(other);
    await tick();
    expect(document.activeElement).toBe(other);
    act(() => {
      fireEvent.pointerDown(document.body, { button: 0 });
      fireEvent.click(document.body);
    });
    expect(currentRef()).toBe(OTHER);
    // Closing returns focus to the page element that last opened a ref.
    press("Close");
    await waitFor(() => expect(document.activeElement).toBe(other));
  });

  it("Escape closes the inspector only while focus is inside it", async () => {
    render(<Page />);
    popOut();
    const chip = screen.getByText("chip");
    act(() => chip.focus());
    act(() => {
      fireEvent.keyDown(chip, { key: "Escape" });
    });
    expect(currentRef()).toBe(REF);
    act(() => screen.getByRole("button", { name: "Move window" }).focus());
    act(() => {
      fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    });
    expect(currentRef()).toBeNull();
    expect(dialog()).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(chip));
  });

  it("arrow keys on the grip move it 16 px, 64 with Shift, clamped to the viewport", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      DOMRect.fromRect({ x: 560, y: 73, width: 448, height: 500 }),
    );
    render(<Page />);
    popOut();
    expect(dialog()!.style.right).toBe("16px");
    expect(dialog()!.style.top).toBe("73px");
    const grip = screen.getByRole("button", { name: "Move window" });
    act(() => {
      fireEvent.keyDown(grip, { key: "ArrowLeft" });
    });
    expect([dialog()!.style.left, dialog()!.style.top]).toEqual(["544px", "73px"]);
    act(() => {
      fireEvent.keyDown(grip, { key: "ArrowUp", shiftKey: true });
      fireEvent.keyDown(grip, { key: "ArrowUp", shiftKey: true });
    });
    expect(dialog()!.style.top).toBe("0px");
    act(() => {
      fireEvent.keyDown(grip, { key: "ArrowRight", shiftKey: true });
    });
    expect(dialog()!.style.left).toBe(`${window.innerWidth - 448}px`);
    act(() => {
      fireEvent.keyDown(grip, { key: "ArrowDown", shiftKey: true });
    });
    expect(dialog()!.style.top).toBe("64px");
    // A narrower viewport pulls it back inside.
    const width = window.innerWidth;
    try {
      window.innerWidth = 800;
      act(() => {
        window.dispatchEvent(new Event("resize"));
      });
      expect(dialog()!.style.left).toBe("352px");
    } finally {
      window.innerWidth = width;
    }
  });

  it("dragging the title bar moves it; dragging from a button does not", () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      DOMRect.fromRect({ x: 560, y: 73, width: 448, height: 500 }),
    );
    render(<Page />);
    popOut();
    const bar = screen.getByRole("button", { name: "Move window" }).parentElement!;
    act(() => {
      fireEvent.pointerDown(screen.getByRole("button", { name: "Close" }), { button: 0, clientX: 990, clientY: 90 });
      fireEvent.pointerMove(bar, { clientX: 500, clientY: 300 });
    });
    expect(dialog()!.style.left).toBe("auto");
    act(() => {
      fireEvent.pointerDown(bar, { button: 0, clientX: 700, clientY: 90 });
      fireEvent.pointerMove(bar, { clientX: 600, clientY: 190 });
      fireEvent.pointerUp(bar, { clientX: 600, clientY: 190 });
      fireEvent.pointerMove(bar, { clientX: 100, clientY: 100 });
    });
    expect([dialog()!.style.left, dialog()!.style.top]).toEqual(["460px", "173px"]);
  });

  it("closing resets the mode and position: the next open is a dialog", () => {
    render(<Page />);
    popOut();
    act(() => {
      fireEvent.keyDown(screen.getByRole("button", { name: "Move window" }), { key: "ArrowLeft" });
    });
    press("Close");
    expect(dialog()).toBeNull();
    openFromChip();
    expect(mode()).toBe("dialog");
    press("Pop out");
    expect(dialog()!.style.right).toBe("16px");
  });

  it("a page opened with ?ref= shows a dialog", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(REF)}`);
    render(<Page />);
    expect(mode()).toBe("dialog");
    expect(window.location.search).not.toContain("mode");
  });

  it("a zoom action from the dialog pops it out; from the inspector it stays", () => {
    render(<Page />);
    openFromChip();
    press("Zoom");
    expect(new URLSearchParams(window.location.search).get("t")).toBe("1000-11000");
    expect(mode()).toBe("inspector");
    expect(currentRef()).toBe(REF);
    press("Zoom");
    expect(mode()).toBe("inspector");
  });
});

describe("across the pull's tabs", () => {
  function Tabs() {
    return (
      <nav data-pull-tabs="">
        <a href="#summary" aria-current="page">
          Summary
        </a>
      </nav>
    );
  }

  it("opens Replay with the record popped out for a zoom from another tab, one entry later", () => {
    window.history.replaceState(null, "", "/r/A/p/1/deaths");
    const push = vi.spyOn(window.history, "pushState");
    render(<Page />);
    openFromChip();
    press("Zoom");
    expect(window.location.pathname).toBe("/r/A/p/1/replay");
    expect(new URLSearchParams(window.location.search).get("t")).toBe("1000-11000");
    expect(currentRef()).toBe(REF);
    expect(mode()).toBe("inspector");
    press("Zoom");
    expect(push).toHaveBeenCalledOnce();
    push.mockRestore();
  });

  it("returns focus to the open tab when the page that opened it is gone", async () => {
    const tree = (page: boolean) => (
      <>
        <Tabs />
        {page ? (
          <button type="button" onClick={() => replaceFocus({ ref: REF })}>
            opener
          </button>
        ) : null}
        <ContextPanel code="A" fight={1} />
      </>
    );
    const { rerender } = render(tree(true));
    const opener = screen.getByText("opener");
    act(() => {
      opener.focus();
      opener.click();
    });
    press("Pop out");
    rerender(tree(false));
    press("Close");
    expect(dialog()).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("link", { name: "Summary" })));
  });
});

describe("quiet selection (open-request.ts)", () => {
  afterEach(() => resetOpenRequestForTests());

  it("stays closed for a ref held before an entry without one, until another ref", () => {
    render(<Page />);
    act(() => selectQuietly(THIRD, null, null));
    act(() => replaceFocus({ ref: null }));
    act(() => replaceFocus({ ref: THIRD }));
    expect(dialog()).toBeNull();
    act(() => replaceFocus({ ref: OTHER }));
    expect(dialog()).not.toBeNull();
  });

  it("selects quietly at a failure outside clusters (`?f`) as at a cluster", () => {
    render(<Page />);
    act(() => selectQuietly(THIRD, null, 3));
    const params = new URLSearchParams(window.location.search);
    expect([params.get("ref"), params.get("c"), params.get("f")]).toEqual([THIRD, null, "3"]);
    expect(dialog()).toBeNull();
  });

  it("keeps the window closed for a ref selected quietly, and opens it as the inspector on request", async () => {
    render(<Page />);
    act(() => selectQuietly(THIRD, 2));
    expect(currentRef()).toBe(THIRD);
    expect(new URLSearchParams(window.location.search).get("c")).toBe("2");
    expect(dialog()).toBeNull();
    act(() => openEvidence(THIRD, 2));
    expect(mode()).toBe("inspector");
    expect(scrim()).toBeNull();
    await tick();
    // Closing clears the ref; the next quiet selection is quiet again.
    press("Close");
    expect(currentRef()).toBeNull();
    act(() => selectQuietly(REF));
    expect(dialog()).toBeNull();
  });

  it("an open window follows a quiet selection instead of closing", () => {
    render(<Page />);
    openFromChip();
    press("Pop out");
    act(() => selectQuietly(OTHER));
    expect(currentRef()).toBe(OTHER);
    expect(screen.getByRole("dialog", { name: "Death 3" })).toBeTruthy();
  });

  it("another ref, or an evidence link to the held one, opens the window as usual", () => {
    render(
      <>
        <Page />
        <a href="#chip" data-ref={REF} onClick={(e) => e.preventDefault()}>
          link chip
        </a>
      </>,
    );
    act(() => selectQuietly(REF));
    expect(dialog()).toBeNull();
    act(() => screen.getByText("link chip").click());
    expect(mode()).toBe("dialog");
    press("Close");
    act(() => selectQuietly(REF));
    expect(dialog()).toBeNull();
    openFromChip();
    expect(dialog()).toBeNull();
    act(() => screen.getByText("other chip").click());
    expect(screen.getByRole("dialog", { name: "Death 3" })).toBeTruthy();
  });
});

describe("windowTitle", () => {
  it("names a burn window's occurrence", () => {
    const names = buildNames(undefined, undefined);
    expect(windowTitle(parseRef("ev:A:1:burn:venomous_heart:2")!, names)).toBe("Burn window · Venomous heart · 2");
  });
});
