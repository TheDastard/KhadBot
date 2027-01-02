// apps/web/src/components/replay/use-scene.ts
//
// What a floor (stage.tsx) draws of a pull, read from its positions and timeline: the units, the marks, the arena
// background at each moment and the boss's portrait. The Replay tab and the pop-up replay (mini-replay.tsx) draw the
// same scene. The units are worked out once per response and kept as long as it is, so opening a second floor, or the
// same one again, doesn't go through every sample again.
//
// The layers over the floor (layers/index.ts) come from the pull's scene, one request per pull that the tab and the
// pop-up share, and the followed player's casts, one per player. Neither is asked for until a layer draws from it.
// While they load, or when they fail, the floor is drawn without them.

"use client";

import { isApiError, unwrap } from "@khadbot/api-client";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";

import type { Names } from "@/components/pull/names";
import { usePull } from "@/components/pull/pull-context";
import { useReportAbilities, type ReportAbilitiesData } from "@/components/pull/queries";
import { usePullContext } from "@/components/pull/use-pull-context";
import { useBossArt } from "@/components/shared/boss-art";
import { api } from "@/lib/api";
import { queryKeys } from "@/lib/queries";

import { floorSources, phaseIdAt, type ArenaList, type FloorSource } from "./floor-geometry";
import { refKey } from "./layers/frame";
import { buildOverlay, FOLLOWED_NEEDED, layerNotes, SCENE_LAYERS, SCENE_NEEDED, type Overlay } from "./layers/index";
import type { LayerNames, LayerSource, SceneData } from "./layers/layer";
import { buildMarks, type Mark, type PullTimelineData } from "./moments/marks";
import { useArenaList } from "./queries";
import type { LayerId } from "./settings";
import { buildUnits, unitKey, type PullPositionsData, type Unit } from "./tracks";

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
  /** What can be drawn under a floor at a moment, best first (floor-geometry.ts). */
  sourcesAt: (uimapId: number | null, ms: number) => FloorSource[];
  /** When the arena can change: the pull's start and each phase's. */
  phaseStarts: number[];
  arenas: ArenaList | undefined;
  portraitSrc: string | undefined;
  /** What the scene's layers draw; null until the scene is here. */
  overlay: Overlay | null;
  /** A debuff's normal length, ms; null when it isn't known, or the scene isn't here yet. */
  lengthMs: (abilityId: number) => number | null;
}

// ---------------------------------------------------------------------------
// The layers' data
// ---------------------------------------------------------------------------

/** Not after a 4xx: the same request would be refused again. */
const retryUnlessRefused = (count: number, error: unknown) => count < 2 && !(isApiError(error) && error.status < 500);

/** `GET .../scene`: what the layers draw. Kept as long as the positions are. */
function usePullScene(code: string, fight: number) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "scene"],
    queryFn: () => unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/scene", { params: { path: { code, fight } } })),
    enabled: SCENE_NEEDED,
    staleTime: Infinity,
    retry: retryUnlessRefused,
  });
}

/** `GET .../scene/casts`: one player's casts; nothing is asked while nobody is followed. */
function usePlayerCasts(code: string, fight: number, player: number | null) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "scene", "casts", player],
    queryFn: () =>
      unwrap(
        api().GET("/v1/reports/{code}/pulls/{fight}/scene/casts", { params: { path: { code, fight }, query: { player: player! } } }),
      ),
    enabled: FOLLOWED_NEEDED && player !== null,
    staleTime: Infinity,
    retry: retryUnlessRefused,
  });
}

/** Names for the layers' labels: the log's own for spells, and units the positions don't list from the scene. */
export function buildLayerNames(
  units: ReadonlyMap<string, Unit>,
  scene: Pick<SceneData, "unplaced_units">,
  abilities: ReportAbilitiesData | undefined,
  names: Pick<Names, "spell" | "mechanic">,
): LayerNames {
  const spells = new Map(abilities?.abilities.map((a) => [a.id, a.name]));
  const unplaced = new Map(scene.unplaced_units.map((u) => [unitKey(u.actor_id, u.instance), u.name]));
  return {
    spell: (id) => spells.get(id) ?? names.spell(id),
    mechanic: names.mechanic,
    unit: (ref) => units.get(refKey(ref))?.name ?? unplaced.get(refKey(ref)) ?? "Unknown",
  };
}

const PULL_LAYERS = SCENE_LAYERS.filter((l) => !l.follows);
const FOLLOWED_LAYERS = SCENE_LAYERS.filter((l) => l.follows);

function useOverlay(
  code: string,
  fight: number,
  { positions, timeline, units: list, names, followId }: { positions: PullPositionsData; timeline: PullTimelineData; units: Unit[]; names: Names; followId: number | null },
): Overlay | null {
  const scene = usePullScene(code, fight).data;
  const casts = usePlayerCasts(code, fight, followId).data;
  const abilities = useReportAbilities(code, SCENE_NEEDED).data;
  const source = useMemo((): LayerSource | null => {
    if (!scene) return null;
    const units = new Map(list.map((u) => [u.key, u]));
    return { scene, positions, timeline, units, names: buildLayerNames(units, scene, abilities, names), followed: null };
  }, [scene, positions, timeline, list, abilities, names]);
  // Following someone else prepares only the layers that draw them.
  const pull = useMemo(() => source && buildOverlay(source, PULL_LAYERS), [source]);
  const followed = useMemo(() => source && buildOverlay({ ...source, followed: casts ?? null }, FOLLOWED_LAYERS), [source, casts]);
  return useMemo(() => {
    if (!pull || !followed) return null;
    const layers = [...pull.layers, ...followed.layers];
    const order = SCENE_LAYERS.map((l) => l.id);
    return { units: pull.units, layers: layers.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id)) };
  }, [pull, followed]);
}

const NO_NOTES: Partial<Record<LayerId, string>> = {};

/** For the Layers tab: what to say beside the switch of a layer this pull has nothing, or not everything, for. */
export function useLayerNotes(): Partial<Record<LayerId, string>> {
  const { code, fight } = usePull();
  const scene = usePullScene(code, fight).data;
  return useMemo(() => (scene ? layerNotes(scene) : NO_NOTES), [scene]);
}

// ---------------------------------------------------------------------------
// The floor's scene
// ---------------------------------------------------------------------------

export function useScene(
  code: string,
  fight: number,
  positions: PullPositionsData,
  timeline: PullTimelineData,
  followId: number | null = null,
): Scene {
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
  const overlay = useOverlay(code, fight, { positions, timeline, units, names, followId });
  const debuffs = usePullScene(code, fight).data?.mechanics.debuffs;
  const lengthMs = useCallback((abilityId: number) => debuffs?.[abilityId]?.lasts_ms ?? null, [debuffs]);
  return { units, players, marks, markTimes, sourcesAt, phaseStarts, arenas, portraitSrc, overlay, lengthMs };
}
