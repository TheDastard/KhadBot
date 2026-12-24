import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildNames } from "./names";
import { MechanicsPage } from "./pages";
import { PullProvider, type PullValue } from "./pull-context";

vi.mock("./sections", () => ({
  WindowsSection: () => null,
  CooldownsSection: () => null,
}));
vi.mock("@/components/mechanics/mechanics-list", () => ({ MechanicsList: () => <p>the mechanics</p> }));
vi.mock("@/components/mechanics/mechanic-page", () => ({ MechanicPage: ({ id }: { id: string }) => <p>the page of {id}</p> }));
vi.mock("@/components/replay/replay-view", () => ({ ReplayView: () => null }));
vi.mock("@/components/timeline/pull-timeline", () => ({ PullTimeline: () => null }));

afterEach(cleanup);

const pull = {
  code: "A",
  fight: 1,
  full: false,
  group: undefined,
  names: buildNames(undefined, undefined),
} as unknown as PullValue;

const show = (page: React.ReactNode) => render(<PullProvider value={pull}>{page}</PullProvider>);

describe("Mechanics", () => {
  it("is the list, or one mechanic's page", () => {
    show(<MechanicsPage subject={null} />);
    expect(screen.getByText("the mechanics")).toBeTruthy();
    cleanup();
    show(<MechanicsPage subject="beam" />);
    expect(screen.getByText("the page of beam")).toBeTruthy();
  });
});
