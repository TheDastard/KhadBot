import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { ChannelRow, ChartLayout } from "../rows/channel-layout";
import { ChartSvg } from "./chart-svg";
import { makeTimeScale } from "../scale";

const layout = (kind: ChannelRow["kind"]): ChartLayout => ({
  rows: [{ id: kind === "tanks" ? "tanks" : "deaths", kind, top: 30, height: 60 }],
  personal: 90,
  personalRows: 0,
  ticks: 90,
  total: 108,
});

function draw(kind: ChannelRow["kind"], cutoffMs: number | null) {
  const { container } = render(
    <ChartSvg
      width={950}
      layout={layout(kind)}
      scale={makeTimeScale(120_100, 950)}
      tickStep={15_000}
      durationMs={120_100}
      cutoffMs={cutoffMs}
      phases={[]}
      bands={[]}
      windows={[]}
      burns={[]}
      zoom={null}
    />,
  );
  const axis = container.querySelector("[data-chart-axis]")!;
  return {
    body: container.querySelector("[data-chart-body] [data-cutoff-flag]"),
    axis: axis.querySelector("[data-cutoff-flag]"),
    ticks: Array.from(axis.querySelectorAll("svg > text")).map((t) => t.textContent),
  };
}

afterEach(cleanup);

describe("ChartSvg", () => {
  it("names the cutoff over the first row", () => {
    const { body, axis, ticks } = draw("deaths", 113_300);
    expect(body?.textContent).toBe("Cutoff 1:53.3");
    expect(axis).toBeNull();
    expect(ticks).toContain("1:45");
  });

  it("names it on the axis over a tanks row, whose bands have names, in place of the ticks it covers", () => {
    const { body, axis, ticks } = draw("tanks", 113_300);
    expect(body).toBeNull();
    expect(axis?.textContent).toBe("Cutoff 1:53.3");
    expect(ticks).toEqual(["0:00", "0:15", "0:30", "0:45", "1:00", "1:15", "1:30", "2:00"]);
  });

  it("keeps a last tick's label inside the track", () => {
    draw("tanks", null);
    expect(screen.getByText("2:00").getAttribute("text-anchor")).toBe("end");
    expect(screen.getByText("1:45").getAttribute("text-anchor")).toBe("middle");
  });
});
