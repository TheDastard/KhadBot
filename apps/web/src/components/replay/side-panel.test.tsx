import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { DEFAULT_LAYERS, LAYER_GROUPS } from "./settings";
import { ReplaySidePanel } from "./side-panel";

vi.mock("./use-scene", () => ({ useLayerNotes: () => ({ drops: "None in this pull" }) }));

afterEach(cleanup);

it("says beside a layer's switch that the pull has nothing for it, and what the layer draws otherwise", () => {
  render(
    <ReplaySidePanel
      moments={[]}
      filter="all"
      onFilter={vi.fn()}
      keyList={null}
      keyCount={null}
      onMoment={vi.fn()}
      raid={null}
      layers={DEFAULT_LAYERS}
      onToggleLayer={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("tab", { name: "Layers" }));
  const layers = LAYER_GROUPS.flatMap((g) => g.layers);
  const drops = layers.find((l) => l.id === "drops")!;
  const kicks = layers.find((l) => l.id === "kicks")!;
  expect(screen.getByText("None in this pull").closest("label")?.textContent).toContain(drops.label);
  expect(screen.queryByText(drops.note)).toBeNull();
  expect(screen.getByText(kicks.note)).toBeTruthy();
});
