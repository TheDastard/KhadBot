// apps/web/src/components/replay/failure-geometry.ts
//
// What the replay draws for a failure judged by position (a `range` rule or `nearest_carrier` blame), from the
// cluster's marker alone: the failed hits where they landed (each from its own row), the player the rule charged at
// the sample it measured from (`blamed_place`), and the distance the rule measured (`distance_yd`), exactly as
// annotation recorded it. Nothing here measures: the label is the record's number, never the length of a drawn line.
//
// The line joins the judged hit's place to the blamed player's sample only when they are two different players on
// one floor (nearest_carrier: the hit and the carrier charged). Under a range rule the player charged is the player
// hit and the other end (the NPC or the nearest other carrier) isn't in the record, so there is no line: the distance
// is written at the blamed sample. Pure, tested in failure-geometry.test.ts.

import type { Schema } from "@khadbot/api-client";

import type { Place } from "./moments/marks";

export type MechanicMarker = Schema<"MechanicMarker">;

export interface FailureGeometry {
  /** Every failed hit of the cluster that has a place, with the player hit. */
  hits: Array<{ place: Place; target: string }>;
  /** The player charged, at the sample the rule measured from; null when the record holds none. */
  blamed: { place: Place; player: string | null } | null;
  /** From the judged hit to the blamed player, when they are two players on one floor. */
  line: { from: Place; to: Place } | null;
  /** The distance the rule measured, yards (0.1), as recorded. */
  distanceYd: number;
  /** Where the distance is written: the line's middle, else the blamed sample, else the judged hit; null unplaced. */
  labelAt: Place | null;
}

/** The yards label, as the moment list and the card write it. */
export function distanceLabel(distanceYd: number): string {
  return `${distanceYd.toFixed(1)} yd`;
}

/** The geometry of a cluster judged by position; null when none of its failed hits carries a distance. */
export function failureGeometry(marker: Pick<MechanicMarker, "failed_hits">): FailureGeometry | null {
  const failed = marker.failed_hits ?? [];
  const judged = failed.find((f) => f.distance_yd !== null && f.distance_yd !== undefined);
  if (!judged || judged.distance_yd === null) return null;
  const hits = failed.flatMap((f) => (f.place ? [{ place: f.place, target: f.target }] : []));
  const blamed = judged.blamed_place ? { place: judged.blamed_place, player: judged.player } : null;
  const twoPlayers = !!judged.player && judged.player !== judged.target;
  const line =
    twoPlayers && judged.place && blamed && judged.place.uimap_id === blamed.place.uimap_id
      ? { from: judged.place, to: blamed.place }
      : null;
  const labelAt: Place | null = line
    ? {
        x: (line.from.x + line.to.x) / 2,
        y: (line.from.y + line.to.y) / 2,
        uimap_id: line.from.uimap_id,
        sample_age_ms: Math.max(line.from.sample_age_ms, line.to.sample_age_ms),
      }
    : (blamed?.place ?? judged.place ?? null);
  return { hits, blamed, line, distanceYd: judged.distance_yd, labelAt };
}
