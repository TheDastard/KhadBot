import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ReplayControls } from "./controls";

afterEach(() => {
  cleanup();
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
