import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "@/components/pull/names";
import { openTab } from "@/components/pull/tab-navigation";
import { TimeLink } from "@/components/shared/time-link";
import { replaceFocus } from "@/lib/focus";
import { resetPlayheadForTests } from "@/lib/playhead";
import { parseRef } from "@/lib/refs";

import { ContextPanel, windowTitle } from "./context-panel";
import { openEvidence, openMoment, resetOpenRequestForTests, selectQuietly } from "./open-request";
import { PLACE_STORAGE_KEY } from "./window-settings";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
const names = buildNames(undefined, undefined);
vi.mock("@/components/pull/use-pull-context", () => ({ usePullContext: () => ({ names, group: undefined }) }));
// Every ref fails to load, so Evidence shows its error view, which makes no other requests.
vi.mock("@/components/pull/queries", () => ({
  useEvidence: (ref: string | null) =>
    ref
      ? { isPending: false, isError: true, error: new Error("nope"), refetch: vi.fn() }
      : { isPending: true, isError: false },
}));
// Two deaths have a time; event 7 is in no list and its evidence fails, so it has none.
const timeline = {
  duration_ms: 60_000,
  mechanics: [],
  failures: [],
  deaths: [
    { ref: "ev:A:1:death:2", t_ms: 20_000, name: "Ann", place: null, after_cutoff: false, personals_ready: [] },
    { ref: "ev:A:1:death:3", t_ms: 30_000, name: "Bob", place: null, after_cutoff: false, personals_ready: [] },
  ],
  dispels: [],
  cooldowns: [],
  windows: [],
  burns: [],
  damage_taken_per_s: [],
  tank_holds: [], taunts: [], healing_per_s: [],
};
vi.mock("@/lib/queries", async (original) => ({
  ...(await original<typeof import("@/lib/queries")>()),
  usePullTimeline: () => ({ data: timeline, isPending: false, isError: false }),
  usePlayers: () => ({ data: undefined }),
}));
// Positions never arrive: Replay shows its line and controls over the skeleton floor.
vi.mock("@/components/replay/queries", () => ({
  usePullPositions: () => ({ data: undefined, isError: false }),
  isPositionsUnavailable: () => false,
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
      <button type="button" data-ref={OTHER} onClick={() => replaceFocus({ ref: OTHER })}>
        other chip
      </button>
      <TimeLink tMs={20_000} evidenceRef={REF} />
      <TimeLink tMs={41_000} />
      <input aria-label="field" />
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

beforeEach(() => {
  window.history.replaceState(null, "", "/r/A/p/1");
  window.localStorage.clear();
  resetPlayheadForTests();
});
afterEach(() => {
  cleanup();
  resetOpenRequestForTests();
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

  it("Escape closes the inspector from inside, from the page's body and from a chip or a time, not from a field", async () => {
    render(<Page />);
    popOut();
    const escape = () =>
      act(() => {
        fireEvent.keyDown(document.activeElement!, { key: "Escape" });
      });
    act(() => screen.getByRole("textbox", { name: "field" }).focus());
    escape();
    expect(currentRef()).toBe(REF);
    const time = document.querySelector<HTMLElement>("[data-time-link]")!;
    for (const from of [screen.getByRole("button", { name: "Move window" }), time, document.body]) {
      act(() => (from === document.body ? (document.activeElement as HTMLElement).blur() : from.focus()));
      escape();
      expect(currentRef()).toBeNull();
      expect(dialog()).toBeNull();
      await waitFor(() => expect(document.activeElement).toBe(screen.getByText("chip")));
      popOut();
    }
  });

  const at = () => [dialog()!.style.left, dialog()!.style.top];
  const box = (left: number, top: number, width: number, height: number) => DOMRect.fromRect({ x: left, y: top, width, height });
  /** The page's controls stand at the top left and the window is 448 by 300. */
  const layout = () =>
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return this.dataset.testid === "context-panel" ? box(0, 0, 448, 300) : box(20, 100, 80, 20);
    });

  it("arrow keys on the grip move it 16 px, 64 with Shift, inside the viewport, shortening it near the bottom", () => {
    layout();
    render(<Page />);
    popOut();
    // 1024 x 768: the right edge, below the top bar.
    expect(at()).toEqual(["560px", "73px"]);
    const grip = screen.getByRole("button", { name: "Move window" });
    const press = (key: string, shiftKey = false) =>
      act(() => {
        fireEvent.keyDown(grip, { key, shiftKey });
      });
    press("ArrowLeft");
    expect(at()).toEqual(["544px", "73px"]);
    press("ArrowUp", true);
    press("ArrowUp", true);
    expect(at()).toEqual(["544px", "0px"]);
    press("ArrowRight", true);
    expect(at()).toEqual([`${window.innerWidth - 448}px`, "0px"]);
    for (let i = 0; i < 20; i++) press("ArrowDown", true);
    expect(at()[1]).toBe(`${window.innerHeight - 240}px`);
    expect(dialog()!.style.maxHeight).toBe("240px");
    // A narrower viewport pulls it back inside.
    const width = window.innerWidth;
    try {
      window.innerWidth = 800;
      act(() => {
        window.dispatchEvent(new Event("resize"));
      });
      expect(at()[0]).toBe("352px");
    } finally {
      window.innerWidth = width;
    }
  });

  it("dragging the title bar moves it; dragging from a button does not", () => {
    layout();
    render(<Page />);
    popOut();
    const bar = screen.getByRole("button", { name: "Move window" }).parentElement!;
    act(() => {
      fireEvent.pointerDown(screen.getByRole("button", { name: "Close" }), { button: 0, clientX: 990, clientY: 90 });
      fireEvent.pointerMove(bar, { clientX: 500, clientY: 300 });
    });
    expect(at()).toEqual(["560px", "73px"]);
    act(() => {
      fireEvent.pointerDown(bar, { button: 0, clientX: 700, clientY: 90 });
      fireEvent.pointerMove(bar, { clientX: 600, clientY: 190 });
      fireEvent.pointerUp(bar, { clientX: 600, clientY: 190 });
      fireEvent.pointerMove(bar, { clientX: 100, clientY: 100 });
    });
    expect(at()).toEqual(["460px", "173px"]);
  });

  it("closing resets the form and remembers where the reader put it, not where it had to go", () => {
    layout();
    render(<Page />);
    popOut();
    press("Close");
    expect(window.localStorage.getItem(PLACE_STORAGE_KEY)).toBeNull();
    popOut();
    const grip = screen.getByRole("button", { name: "Move window" });
    act(() => {
      fireEvent.keyDown(grip, { key: "ArrowLeft" });
    });
    act(() => {
      fireEvent.keyUp(grip, { key: "ArrowLeft" });
    });
    press("Close");
    expect(dialog()).toBeNull();
    openFromChip();
    expect(mode()).toBe("dialog");
    press("Pop out");
    expect(at()).toEqual(["544px", "73px"]);
  });

  it("opens clear of the control, and moves for a later press only when it covers it and hasn't been moved", () => {
    let chipAt = box(600, 100, 80, 20);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return this.dataset.testid === "context-panel" ? box(0, 0, 448, 300) : chipAt;
    });
    render(<Page />);
    popOut();
    expect(at()).not.toEqual(["560px", "73px"]);
    const first = at();
    const other = (where: DOMRect) => {
      chipAt = where;
      act(() => {
        const el = screen.getByText(currentRef() === OTHER ? "chip" : "other chip");
        el.focus();
        el.click();
      });
    };
    other(box(20, 20, 80, 20));
    expect(at()).toEqual(first);
    other(box(parseInt(first[0]!), parseInt(first[1]!) + 20, 80, 20));
    expect(at()).not.toEqual(first);
    // Moved by the reader, it stays even over what is pressed.
    act(() => {
      fireEvent.keyDown(screen.getByRole("button", { name: "Move window" }), { key: "ArrowUp" });
    });
    const own = at();
    other(box(parseInt(own[0]!), parseInt(own[1]!) + 20, 80, 20));
    expect(at()).toEqual(own);
  });

  it("a page opened with ?ref= shows a dialog", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(REF)}`);
    render(<Page />);
    expect(mode()).toBe("dialog");
    expect(window.location.search).not.toContain("mode");
  });
});

describe("the two views", () => {
  const time = (text: string) => screen.getByRole("button", { name: `${text}, show on the replay` });
  const tab = (name: string) => screen.queryByRole("tab", { name });
  const view = () => dialog()?.dataset.view;

  it("a time opens its moment on Replay in the movable form, with focus on Pause", async () => {
    render(<Page />);
    act(() => {
      time("0:20.0").focus();
      time("0:20.0").click();
    });
    expect([mode(), view(), currentRef()]).toEqual(["inspector", "replay", REF]);
    expect(new URLSearchParams(window.location.search).get("t")).toBe("20000");
    expect(screen.getByRole("dialog", { name: "Death 2" })).toBe(dialog());
    expect(screen.getByTestId("mini-replay-caption").textContent).toBe("Ann dies.");
    expect(dialog()!.textContent).toContain("loops 0:15.0 to 0:23.0");
    expect(screen.queryByRole("button", { name: "Back to dialog" })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Pause" }));
    press("Close");
    await waitFor(() => expect(document.activeElement).toBe(time("0:20.0")));
  });

  it("the switch keeps the place and its moment, pops a dialog out for Replay, and works with the arrow keys", () => {
    render(<Page />);
    openFromChip();
    expect([mode(), view()]).toEqual(["dialog", "evidence"]);
    act(() => tab("Replay")!.click());
    expect([mode(), view(), currentRef()]).toEqual(["inspector", "replay", REF]);
    expect(document.activeElement).toBe(tab("Replay"));
    expect(screen.getByTestId("window-time").textContent).toBe("0:20.0");
    act(() => {
      fireEvent.keyDown(tab("Replay")!, { key: "ArrowRight" });
    });
    expect(view()).toBe("evidence");
    expect(document.activeElement).toBe(tab("Evidence"));
    expect(screen.getByTestId("window-time").textContent).toBe("0:20.0");
    press("Back to dialog");
    expect(mode()).toBe("dialog");
    expect(screen.getByRole("button", { name: "Back" })).toHaveProperty("disabled", true);
  });

  it("has no Replay for a record without a time or of another pull, and no Evidence for a time without a record", () => {
    render(<Page />);
    for (const ref of [THIRD, "ev:A:1:pull", "ev:A:1:mech:never", "ev:B:9:death:1", "nonsense"]) {
      act(() => openEvidence(ref));
      expect(view(), ref).toBe("evidence");
      expect(tab("Replay"), ref).toBeNull();
      expect(screen.queryByRole("button", { name: "Open in timeline" }), ref).toBeNull();
    }
    act(() => time("0:41.0").click());
    expect([view(), currentRef()]).toEqual(["replay", null]);
    expect(tab("Evidence")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Moment at 0:41.0" })).toBe(dialog());
  });

  it("a time pressed with the window open keeps focus on the page and is read out", () => {
    render(<Page />);
    openFromChip();
    press("Pop out");
    act(() => {
      time("0:41.0").focus();
      time("0:41.0").click();
    });
    expect(document.activeElement).toBe(time("0:41.0"));
    expect(dialog()!.querySelector('[role="status"].sr-only')!.textContent).toBe("Moment at 0:41.0, Replay, 0:41.0");
    press("Back");
    expect([view(), currentRef()]).toEqual(["evidence", REF]);
  });

  it("gives focus to the selected view when a press inside removes the control pressed", () => {
    render(<Page />);
    act(() => openMoment({ tMs: 20_000, ref: REF }));
    const pause = screen.getByRole("button", { name: "Pause" });
    act(() => pause.focus());
    act(() => replaceFocus({ ref: OTHER, t: null }));
    expect(document.activeElement).toBe(tab("Evidence"));
  });

  it("gives focus back to a time like the one that opened it when that is gone", async () => {
    const page = (key: string) => (
      <>
        <button type="button" data-ref={REF}>
          chip
        </button>
        <TimeLink key={key} tMs={20_000} evidenceRef={REF} />
        <ContextPanel code="A" fight={1} />
      </>
    );
    const { rerender } = render(page("a"));
    act(() => {
      time("0:20.0").focus();
      time("0:20.0").click();
    });
    rerender(page("b"));
    press("Close");
    await waitFor(() => expect(document.activeElement).toBe(time("0:20.0")));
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

  it("Open in timeline shows the record's span on Replay in the preset that draws it, one entry later", async () => {
    window.history.replaceState(null, "", "/r/A/p/1/deaths");
    const push = vi.spyOn(window.history, "pushState");
    render(<Page />);
    openFromChip();
    press("Open in timeline");
    expect(window.location.pathname).toBe("/r/A/p/1/replay");
    expect(new URLSearchParams(window.location.search).get("t")).toBe("15000-25000");
    expect(currentRef()).toBe(REF);
    const params = new URLSearchParams(window.location.search);
    expect([params.get("preset"), params.get("from")]).toEqual(["survival", "deaths"]);
    // The record goes on as its marker: selected, the window closed, and focus not sent back to the chip.
    expect(dialog()).toBeNull();
    await tick();
    expect(document.activeElement).not.toBe(screen.getByText("chip"));
    act(() => openEvidence(REF));
    expect(dialog()).not.toBeNull();
    // On Replay already: the span, on the layout on screen.
    press("Open in timeline");
    expect(dialog()).toBeNull();
    expect(push).toHaveBeenCalledOnce();
    push.mockRestore();
  });

  it("a window on Replay closes when the Replay tab opens, one on Evidence stays", () => {
    window.history.replaceState(null, "", "/r/A/p/1/deaths");
    render(<Page />);
    act(() => openMoment({ tMs: 20_000, ref: REF }));
    act(() => openTab("replay"));
    expect(dialog()).toBeNull();
    expect(currentRef()).toBe(REF);
    window.history.replaceState(null, "", "/r/A/p/1/deaths");
    act(() => openEvidence(OTHER));
    act(() => openTab("replay"));
    expect(dialog()!.dataset.view).toBe("evidence");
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
    expect(windowTitle(parseRef("ev:A:1:burn:venomous_heart:2")!, names)).toBe("Burn window · Venomous heart · 2");
  });
});
