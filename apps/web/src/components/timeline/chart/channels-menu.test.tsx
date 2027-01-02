import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import {
  DEFAULT_ORDER,
  DEFAULT_SETTINGS,
  moveChannel,
  moveChannelTo,
  pickPreset,
  resetChannels,
  resetChannelStoreForTests,
  toggleChannel,
  type ChannelActions,
  type ChannelSettings,
} from "../channels";
import { useTimelineLayout } from "./use-timeline-layout";
import { ChannelControls, ChannelList, ChannelsPanel, channelNote, dropIndex } from "./channels-menu";

/** The list over plain state, so a test reads the order it produces. */
function Harness({ onChange }: { onChange?: (settings: ChannelSettings) => void }) {
  const [settings, setSettings] = useState(DEFAULT_SETTINGS);
  const apply = (next: ChannelSettings) => {
    if (next === settings) return;
    setSettings(next);
    onChange?.(next);
  };
  const actions: Pick<ChannelActions, "toggle" | "move" | "moveTo" | "reset"> = {
    toggle: (id) => apply(toggleChannel(settings, id)),
    move: (id, delta) => apply(moveChannel(settings, id, delta)),
    moveTo: (id, index) => apply(moveChannelTo(settings, id, index)),
    reset: () => apply(resetChannels()),
  };
  return <ChannelList settings={settings} actions={actions} notes={{ deaths: "11 players", "damage-done": "x" }} />;
}

const rowNames = () =>
  screen
    .getAllByRole("listitem")
    .map((row) => row.getAttribute("data-channel"));

// jsdom has no PointerEvent; without one fireEvent drops the pointer's button and position.
if (typeof window.PointerEvent === "undefined") {
  class PointerEventStub extends MouseEvent {
    pointerId: number;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
    }
  }
  window.PointerEvent = PointerEventStub as typeof PointerEvent;
}

afterEach(cleanup);

describe("ChannelList", () => {
  it("lists every channel with its note; the locked one can't be checked", () => {
    render(<Harness />);
    expect(rowNames()).toEqual(DEFAULT_ORDER);
    expect(screen.getByLabelText(/^Deaths/)).toBeTruthy();
    expect(screen.getByText("11 players")).toBeTruthy();
    // A locked channel always gives its reason, whatever the chart passes.
    expect(screen.getByText("Needs a new WCL fetch")).toBeTruthy();
    const locked = screen.getByLabelText(/^Damage done/) as HTMLInputElement;
    expect(locked.disabled).toBe(true);
    expect(screen.getByText("Saved in this browser")).toBeTruthy();
  });

  it("checkboxes turn channels on and off", () => {
    const seen: ChannelSettings[] = [];
    render(<Harness onChange={(s) => seen.push(s)} />);
    const utility = screen.getByLabelText(/^Utility/) as HTMLInputElement;
    expect(utility.checked).toBe(false);
    fireEvent.click(utility);
    expect(utility.checked).toBe(true);
    expect(seen.at(-1)?.preset).toBe("custom");
    const locked = screen.getByLabelText(/^Damage done/) as HTMLInputElement;
    fireEvent.click(locked);
    expect(locked.checked).toBe(false);
    expect(seen).toHaveLength(1);
  });

  it("moves rows with the up and down buttons and keeps focus on the moved row", () => {
    render(<Harness />);
    const up = screen.getByRole("button", { name: "Move Deaths up" });
    up.focus();
    fireEvent.click(up);
    expect(rowNames().slice(0, 2)).toEqual(["deaths", "mechanics"]);
    // At the top the up button turns off, so focus passes to the row's down button.
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Move Deaths down" }));
    expect((screen.getByRole("button", { name: "Move Deaths up" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole("status").textContent).toBe("Deaths moved to 1 of 14");
    fireEvent.click(screen.getByRole("button", { name: "Move Deaths down" }));
    expect(rowNames()).toEqual(DEFAULT_ORDER);
  });

  it("moves a row with Alt+arrow on its checkbox", () => {
    render(<Harness />);
    const dispels = screen.getByLabelText(/^Dispels/);
    dispels.focus();
    fireEvent.keyDown(dispels, { key: "ArrowUp", altKey: true });
    expect(rowNames().indexOf("dispels")).toBe(2);
    expect(document.activeElement).toBe(screen.getByLabelText(/^Dispels/));
    fireEvent.keyDown(dispels, { key: "ArrowDown" });
    expect(rowNames().indexOf("dispels")).toBe(2);
  });

  it("reset puts back Mechanics", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Move Utility up" }));
    fireEvent.click(screen.getByRole("button", { name: "Reset to Mechanics" }));
    expect(rowNames()).toEqual(DEFAULT_ORDER);
  });

  it("drags a row by its handle", () => {
    render(<Harness />);
    // jsdom lays nothing out: give each row a 30 px slot.
    screen.getAllByRole("listitem").forEach((row, index) => {
      row.getBoundingClientRect = () => ({ top: index * 30, height: 30 }) as DOMRect;
    });
    const handle = screen.getAllByRole("listitem")[3]!.querySelector('[data-part="handle"]')!;
    fireEvent.pointerDown(handle, { button: 0, pointerId: 1, clientY: 105 });
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 5 });
    expect(rowNames()[0]).toBe("dispels");
    fireEvent.pointerUp(handle, { pointerId: 1, clientY: 5 });
    expect(rowNames()[0]).toBe("dispels");
    expect(screen.getByRole("status").textContent).toBe("Dispels moved to 1 of 14");
  });

  it("Escape cancels a drag", () => {
    render(<Harness />);
    screen.getAllByRole("listitem").forEach((row, index) => {
      row.getBoundingClientRect = () => ({ top: index * 30, height: 30 }) as DOMRect;
    });
    const handle = screen.getAllByRole("listitem")[3]!.querySelector('[data-part="handle"]')!;
    fireEvent.pointerDown(handle, { button: 0, pointerId: 1, clientY: 105 });
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 300 });
    expect(rowNames()[3]).not.toBe("dispels");
    fireEvent.keyDown(handle, { key: "Escape" });
    expect(rowNames()).toEqual(DEFAULT_ORDER);
  });
});

describe("dropIndex", () => {
  it("counts the other rows whose middle is above the pointer", () => {
    const middles = [15, 45, 75, 105];
    expect(dropIndex(middles, 3, 0)).toBe(0);
    expect(dropIndex(middles, 3, 50)).toBe(2);
    expect(dropIndex(middles, 0, 200)).toBe(3);
  });
});

describe("channelNote", () => {
  it("uses the pull's note, the fallback, and always the lock reason", () => {
    expect(channelNote("deaths", { deaths: "3 players" })).toBe("3 players");
    expect(channelNote("deaths")).toBe("Who died, and when");
    expect(channelNote("damage-done", { "damage-done": "0" })).toBe("Needs a new WCL fetch");
  });
});

describe("ChannelControls", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetChannelStoreForTests();
  });

  function Controls({ beside = false }: { beside?: boolean }) {
    const { settings, actions } = useTimelineLayout();
    const [open, setOpen] = useState(false);
    const list = { settings, actions };
    return (
      <>
        <ChannelControls {...list} open={open} onOpenChange={setOpen} beside={beside} />
        {beside && open && <ChannelsPanel {...list} onClose={() => setOpen(false)} />}
      </>
    );
  }

  it("presses the current preset and counts the channels on", () => {
    render(<Controls />);
    const group = screen.getByRole("group", { name: "Channel preset" });
    const pressed = within(group)
      .getAllByRole("button")
      .filter((b) => b.getAttribute("aria-pressed") === "true")
      .map((b) => b.textContent);
    expect(pressed).toEqual(["Mechanics"]);
    expect(within(group).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Mechanics",
      "Survival",
      "Damage",
      "Everything",
      "Custom",
    ]);
    expect(screen.getByRole("button", { name: /Channels/ }).textContent).toContain("4 of 13");
    fireEvent.click(within(group).getByRole("button", { name: "Everything" }));
    expect(screen.getByRole("button", { name: /Channels/ }).textContent).toContain("13 of 13");
    expect(within(group).getByRole("button", { name: "Everything" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("picking Custom opens the Channels menu, and a toggle there presses Custom", () => {
    render(<Controls />);
    const group = screen.getByRole("group", { name: "Channel preset" });
    act(() => fireEvent.click(within(group).getByRole("button", { name: "Custom" })));
    const utility = screen.getByLabelText(/^Utility/);
    fireEvent.click(utility);
    expect(within(group).getByRole("button", { name: "Custom" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Reset to Mechanics" }));
    expect(within(group).getByRole("button", { name: "Mechanics" }).getAttribute("aria-pressed")).toBe("true");
    expect(pickPreset(DEFAULT_SETTINGS, "mechanics")).toEqual(DEFAULT_SETTINGS);
  });

  it("beside the chart, the list takes focus and gives it back on Escape and Close", () => {
    render(<Controls beside />);
    const button = screen.getByRole("button", { name: /^Channels/ });
    const panel = () => screen.queryByRole("region", { name: "Channels" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    for (const close of [
      () => fireEvent.keyDown(document.activeElement!, { key: "Escape" }),
      () => fireEvent.click(screen.getByRole("button", { name: "Close channels" })),
    ]) {
      fireEvent.click(button);
      expect(button.getAttribute("aria-expanded")).toBe("true");
      expect(document.activeElement).toBe(screen.getByRole("checkbox", { name: /^Mechanics/ }));
      fireEvent.click(screen.getByLabelText(/^Utility/));
      act(close);
      expect(panel()).toBeNull();
      expect(document.activeElement).toBe(button);
    }
    fireEvent.click(screen.getByRole("button", { name: "Custom" }));
    expect(panel()).not.toBeNull();
  });
});
