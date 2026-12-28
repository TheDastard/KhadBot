import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { commitPlayhead, currentPlayhead, resetPlayheadForTests } from "@/lib/playhead";

import { ReplayControls } from "./controls";

afterEach(() => {
  cleanup();
  resetPlayheadForTests();
  vi.restoreAllMocks();
});

it("draws a stage the fight returned to once per visit, each with a key of its own", () => {
  const errors = vi.spyOn(console, "error").mockImplementation(() => {});
  const noop = () => {};
  render(
    <ReplayControls
      durationMs={90_000}
      playing={false}
      atEnd={false}
      speed={1}
      moments={[]}
      phases={[
        { id: "p1", name: "Stage One", start_ms: 0, end_ms: 30_000 },
        { id: "p2", name: "Stage Two", start_ms: 30_000, end_ms: 60_000 },
        { id: "p1", name: "Stage One", start_ms: 60_000, end_ms: 90_000 },
      ]}
      follow={null}
      onTogglePlay={noop}
      onStep={noop}
      onMoment={noop}
      onSpeed={noop}
      onUnfollow={noop}
      onScrub={noop}
    />,
  );
  expect(screen.getAllByText("Stage One")).toHaveLength(2);
  expect(errors).not.toHaveBeenCalled();
});

describe("the slider", () => {
  const PATH = "/r/T/p/1/replay";
  beforeEach(() => window.history.replaceState(null, "", `${PATH}?t=1000`));

  /** The controls as the paused replay wires them: a scrub writes the playhead to the address. */
  function open(search?: string) {
    if (search) window.history.replaceState(null, "", `${PATH}${search}`);
    const noop = () => {};
    const onScrub = vi.fn(commitPlayhead);
    render(
      <ReplayControls
        durationMs={90_000}
        playing={false}
        atEnd={false}
        speed={1}
        moments={[]}
        phases={[]}
        follow={null}
        onTogglePlay={noop}
        onStep={noop}
        onMoment={noop}
        onSpeed={noop}
        onUnfollow={noop}
        onScrub={onScrub}
      />,
    );
    const slider = screen.getByTestId<HTMLInputElement>("replay-slider");
    const writes = vi.spyOn(window.history, "replaceState");
    const move = (ms: number) => fireEvent.change(slider, { target: { value: String(ms) } });
    return { slider, writes, onScrub, move };
  }

  it.each(["pointerUp", "pointerCancel", "lostPointerCapture", "blur"] as const)(
    "moves the playhead live while held, and writes the address once on %s",
    (end) => {
      const { slider, writes, onScrub, move } = open();
      const captured = vi.fn();
      slider.setPointerCapture = captured;
      fireEvent.pointerDown(slider, { button: 0, pointerId: 7 });
      // The release is heard from outside the slider because the pointer is captured.
      expect(captured).toHaveBeenCalledWith(7);
      for (let i = 1; i <= 60; i++) move(2000 + i * 100);
      expect(writes).not.toHaveBeenCalled();
      expect(window.location.search).toBe("?t=1000");
      expect(currentPlayhead()).toBe(8000);
      expect(screen.getByTestId("replay-clock").textContent).toBe("0:08.0");
      fireEvent[end](slider);
      // Whatever follows the first end writes nothing more.
      fireEvent.pointerUp(slider);
      fireEvent.lostPointerCapture(slider);
      expect(window.location.search).toBe("?t=8000");
      expect(writes).toHaveBeenCalledTimes(1);
      expect(onScrub).toHaveBeenCalledTimes(1);
    },
  );

  it("writes a click on the track once, and nothing for a press that moves nowhere", () => {
    const { slider, writes, move } = open();
    fireEvent.pointerDown(slider, { button: 0 });
    fireEvent.pointerUp(slider);
    expect(writes).not.toHaveBeenCalled();
    fireEvent.pointerDown(slider, { button: 0 });
    move(45_000);
    fireEvent.pointerUp(slider);
    expect(window.location.search).toBe("?t=45000");
    expect(writes).toHaveBeenCalledTimes(1);
  });

  it.each(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"])(
    "writes a press of %s when the key is let go",
    (key) => {
      const { slider, writes, move } = open();
      fireEvent.keyDown(slider, { key });
      move(3000);
      expect(writes).not.toHaveBeenCalled();
      fireEvent.keyUp(slider, { key });
      expect(window.location.search).toBe("?t=3000");
      expect(writes).toHaveBeenCalledTimes(1);
    },
  );

  it("writes a held key once, not once per repeat", () => {
    const { slider, writes, move } = open();
    for (let i = 1; i <= 30; i++) {
      fireEvent.keyDown(slider, { key: "ArrowRight", repeat: i > 1 });
      move(1000 + i * 100);
    }
    fireEvent.keyUp(slider, { key: "Shift" });
    expect(writes).not.toHaveBeenCalled();
    fireEvent.keyUp(slider, { key: "ArrowRight" });
    expect(window.location.search).toBe("?t=4000");
    expect(writes).toHaveBeenCalledTimes(1);
  });

  it("writes a move nothing is held for at once, as after Alt+Left or a right press", () => {
    const { slider, writes, move } = open();
    fireEvent.keyDown(slider, { key: "ArrowLeft", altKey: true });
    fireEvent.pointerDown(slider, { button: 2 });
    move(5000);
    expect(window.location.search).toBe("?t=5000");
    expect(writes).toHaveBeenCalledTimes(1);
  });

  it("keeps a zoomed window released inside it, and replaces one released outside", () => {
    const { slider, writes, move } = open("?t=10000-40000");
    const drag = (...ms: number[]) => {
      fireEvent.pointerDown(slider, { button: 0 });
      ms.forEach(move);
      fireEvent.pointerUp(slider);
    };
    drag(60_000, 20_000);
    expect(window.location.search).toBe("?t=10000-40000");
    expect(currentPlayhead()).toBe(20_000);
    expect(writes).not.toHaveBeenCalled();
    drag(20_000, 60_000);
    expect(window.location.search).toBe("?t=60000");
  });

  it("leaves an address changed during a drag as it is", () => {
    const { slider, move } = open();
    fireEvent.pointerDown(slider, { button: 0 });
    move(5000);
    act(() => window.history.replaceState(null, "", `${PATH}?t=7000`));
    fireEvent.pointerUp(slider);
    expect(window.location.search).toBe("?t=7000");
  });
});
