// apps/web/src/components/timeline/chart/timeline-chart-fixtures.testing.tsx
//
// A small made-up pull and the chart drawn on it, shared by the chart's tests. Each test file mocks the API itself.

import { render, screen } from "@testing-library/react";
import { vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";

import { buildTimeline } from "../marker-build";
import type { PullTimelineData } from "../queries";
import { CHANNELS_STORAGE_KEY, resetChannelStoreForTests, serializeSettings, type ChannelSettings } from "../channels";
import TimelineChart from "./timeline-chart";

/** The channels a test draws, saved as the reader's settings; most tests draw every channel. */
export function saveChannels(settings: ChannelSettings) {
  window.localStorage.setItem(CHANNELS_STORAGE_KEY, serializeSettings(settings));
  resetChannelStoreForTests();
}

export const R = "ev:T:1";
export const data: PullTimelineData = {
  pull_key: "T:1",
  ref: `${R}:pull`,
  duration_ms: 100_000,
  cutoff_ms: null,
  phases: [],
  deaths: [
    { t_ms: 20_000, name: "Aaa", after_cutoff: false, ref: `${R}:death:1`, personals_ready: [] },
    { t_ms: 50_000, name: "Bbb", after_cutoff: false, ref: `${R}:death:2`, personals_ready: [] },
  ],
  mechanics: [
    { mechanic_id: "m", name: "Mech", cluster: 1, t_ms: 30_000, end_ms: 31_000, hits: 1, failures: 1, failed_players: [], blame_state: null, ref: `${R}:mech:m` },
  ],
  cooldowns: [{ t_ms: 40_000, spell_id: 1, spell: "Spell", caster: "C", category: "defensive", target: "raid", role: null, end_ms: null, recipient: null, ref: `${R}:cd:1:1` }],
  windows: [],
  burns: [],
  failures: [],
  dispels: [],
  damage_taken_per_s: [],
  tank_holds: [], taunts: [], healing_per_s: [],
};

export function setup(selectedRef: string | null = null) {
  const onSelect = vi.fn();
  const onZoomAround = vi.fn();
  render(
    <TooltipProvider>
      <TimelineChart
        code="T"
        model={buildTimeline(data)}
        durationMs={data.duration_ms}
        cutoffMs={null}
        phases={[]}
        selectedRef={selectedRef}
        zoom={null}
        onSelect={onSelect}
        onZoom={vi.fn()}
        onZoomAround={onZoomAround}
      />
    </TooltipProvider>,
  );
  return { onSelect, onZoomAround, group: screen.getByRole("group", { name: "Timeline markers" }) };
}

export const markers = () => screen.getAllByRole("button", { pressed: false }).filter((b) => b.dataset.marker);
