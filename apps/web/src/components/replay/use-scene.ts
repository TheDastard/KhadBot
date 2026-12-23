// apps/web/src/components/replay/use-scene.ts
//
// What a floor (stage.tsx) draws of a pull, read from its positions and timeline: the units, the marks, the arena
// background at each moment and the boss's portrait. The Replay tab and the pop-up replay (mini-replay.tsx) draw the
// same scene. The units are worked out once per response and kept as long as it is, so opening a second floor, or the
// same one again, doesn't go through every sample again.

"use client";

import { useCallback, useMemo } from "react";

import { usePullContext } from "@/components/pull/use-pull-context";
import { useBossArt } from "@/components/shared/boss-art";

import { floorSources, phaseIdAt, type ArenaList, type FloorSource } from "./floor";
import { buildMarks, type Mark, type PullTimelineData } from "./marks";
import { useArenaList } from "./queries";
import { buildUnits, type PullPositionsData, type Unit } from "./tracks";

const unitsOf = new WeakMap<PullPositionsData, { deaths: PullTimelineData["deaths"]; units: Unit[] }>();

function unitsFor(positions: PullPositionsData, deaths: PullTimelineData["deaths"]): Unit[] {
  const kept = unitsOf.get(positions);
  if (kept?.deaths === deaths) return kept.units;
  const units = buildUnits(positions, deaths);
  unitsOf.set(positions, { deaths, units });
  return units;
}

export interface Scene {
  units: Unit[];
  players: Unit[];
  marks: Mark[];
  markTimes: number[];
  /** What can be drawn under a floor at a moment, best first (floor.ts). */
  sourcesAt: (uimapId: number | null, ms: number) => FloorSource[];
  /** When the arena can change: the pull's start and each phase's. */
  phaseStarts: number[];
  arenas: ArenaList | undefined;
  portraitSrc: string | undefined;
}

export function useScene(code: string, fight: number, positions: PullPositionsData, timeline: PullTimelineData): Scene {
  const { names, group } = usePullContext(code, fight);
  const { portraitSrc } = useBossArt(group?.encounter_id);
  const arenas = useArenaList();
  const units = unitsFor(positions, timeline.deaths);
  const players = useMemo(() => units.filter((u) => u.kind === "player"), [units]);
  const marks = useMemo(() => buildMarks(timeline, names.mechanic), [timeline, names.mechanic]);
  const markTimes = useMemo(() => marks.map((m) => m.tMs), [marks]);
  const encounterId = group?.encounter_id;
  const sourcesAt = useCallback(
    (uimapId: number | null, ms: number) =>
      floorSources(arenas, uimapId, { encounterId, phaseId: phaseIdAt(timeline.phases, ms) }),
    [arenas, encounterId, timeline.phases],
  );
  const phaseStarts = useMemo(() => [0, ...timeline.phases.map((p) => p.start_ms)], [timeline.phases]);
  return { units, players, marks, markTimes, sourcesAt, phaseStarts, arenas, portraitSrc };
}
