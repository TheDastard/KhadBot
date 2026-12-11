// apps/web/src/components/raids/character/encounters.ts
//
// What the character search's Encounter select offers: every raid with encounter files (GET /v1/encounters), one
// group per raid, plus the encounters seen in this visit's searches that have no file. Until the list arrives, or when
// it fails, the select offers what it did before the API had a list: the encounters seen this visit and the one in the
// URL.

"use client";

import { unwrap, type ApiGet } from "@khadbot/api-client";
import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";

export type EncounterList = ApiGet<"/v1/encounters">;

export interface KnownEncounter {
  id: number;
  name: string;
}

/** One group of the select: a raid (`label` its name) or, with `label` null, encounters with no raid to file under. */
export interface EncounterGroup {
  label: string | null;
  encounters: KnownEncounter[];
}

/** The encounter list, once an hour at most (the API sends an hour's Cache-Control and an ETag). */
export function useEncounterList() {
  return useQuery({
    queryKey: ["encounters"],
    staleTime: 60 * 60_000,
    retry: 1,
    queryFn: () => unwrap(api().GET("/v1/encounters")),
  });
}

const OTHER = "Other encounters";

/**
 * The select's groups. With the list: one group per raid in the API's order, then "Other encounters" for those seen
 * this visit (or named in the URL) that the list lacks. Without it: one unlabelled group of the encounters seen this
 * visit and the one in the URL. `selected` is the URL's encounter, shown as "Encounter <id>" when nothing names it.
 */
export function encounterGroups(list: EncounterList | undefined, known: KnownEncounter[], selected: number | null): EncounterGroup[] {
  const listed = new Set(list?.zones.flatMap((z) => z.encounters.map((e) => e.encounter_id)) ?? []);
  const rest = known.filter((e) => !listed.has(e.id));
  if (selected && !listed.has(selected) && !rest.some((e) => e.id === selected)) rest.push({ id: selected, name: `Encounter ${selected}` });
  if (!list) return rest.length ? [{ label: null, encounters: rest }] : [];
  const groups: EncounterGroup[] = list.zones.map((z) => ({
    label: z.name,
    encounters: z.encounters.map((e) => ({ id: e.encounter_id, name: e.name })),
  }));
  if (rest.length) groups.push({ label: OTHER, encounters: rest });
  return groups.filter((g) => g.encounters.length > 0);
}

/** An encounter's name from the list, else from the encounters seen this visit; null when neither has it. */
export function encounterName(list: EncounterList | undefined, known: KnownEncounter[], id: number): string | null {
  for (const zone of list?.zones ?? []) {
    const hit = zone.encounters.find((e) => e.encounter_id === id);
    if (hit) return hit.name;
  }
  return known.find((e) => e.id === id)?.name ?? null;
}
