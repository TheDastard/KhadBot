import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PullDigestData } from "@/lib/queries";

import { buildNames } from "./names";
import { MechanicsPage } from "./pages";
import { PullProvider, type PullValue } from "./pull-context";
import type { EncounterNamesData } from "./queries";

vi.mock("./sections", () => ({
  WindowsSection: () => null,
  CooldownsSection: () => null,
}));
vi.mock("@/components/mechanics/mechanics-list", () => ({ MechanicsList: () => <p>the mechanics</p> }));
vi.mock("@/components/replay/replay-view", () => ({ ReplayView: () => null }));
vi.mock("@/components/timeline/pull-timeline", () => ({ PullTimeline: () => null }));

afterEach(cleanup);

const pull = {
  code: "A",
  fight: 1,
  full: false,
  group: undefined,
  digest: {
    mechanics: [
      { mechanic_id: "waves", hits: 3, failures: 0 },
      { mechanic_id: "curse", hits: 0, failures: 1 },
      { mechanic_id: "beam", hits: 0, failures: 0 },
    ],
  } as unknown as PullDigestData,
  names: buildNames({ mechanics: { beam: "Void Beam", soak: "Soak" } } as unknown as EncounterNamesData, undefined),
} as unknown as PullValue;

const show = (page: React.ReactNode) => render(<PullProvider value={pull}>{page}</PullProvider>);

describe("a page about one mechanic", () => {
  it.each([null, "waves", "curse"])("shows the pull's own for %j, with no line", (subject) => {
    show(<MechanicsPage subject={subject} />);
    expect(screen.getByText("the mechanics")).toBeTruthy();
    expect(screen.queryByText(/didn't happen/)).toBeNull();
  });

  it("falls back to the list, saying the mechanic didn't happen", () => {
    show(<MechanicsPage subject="beam" />);
    expect(screen.getByText("Void Beam didn't happen on this pull.")).toBeTruthy();
    expect(screen.getByText("the mechanics")).toBeTruthy();
    cleanup();
    show(<MechanicsPage subject="soak" />);
    expect(screen.getByText("Soak didn't happen on this pull.")).toBeTruthy();
  });
});
