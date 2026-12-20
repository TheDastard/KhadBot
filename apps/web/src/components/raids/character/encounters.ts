// apps/web/src/components/raids/character/encounters.ts
//
// What the character search's Encounter list offers: every season with encounter files (GET /v1/encounters), each
// with the raids the game splits it into (a lair, the main raid, a single-boss raid) and their bosses in Dungeon
// Journal order, plus the encounters seen in this visit's searches that have no file. Until the list arrives, or when
// it fails, the list offers what it did before the API had one: the encounters seen this visit and the one in the URL.

"use client";

import { unwrap, type ApiGet } from "@khadbot/api-client";
import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";

export type EncounterList = ApiGet<"/v1/encounters">;

export interface KnownEncounter {
  id: number;
  name: string;
}

/** One raid under a section: its name (null when the section's heading already names it) and its bosses. */
export interface EncounterRaidGroup {
  name: string | null;
  lair: boolean;
  encounters: KnownEncounter[];
}

/**
 * One section of the list: a season (`heading` its expansion and name, "Midnight: Season 2"; a zone no season claims
 * is headed by its name) or, with `heading` null, the encounters with nothing to file them under.
 */
export interface EncounterSection {
  heading: string | null;
  raids: EncounterRaidGroup[];
}

/** The encounter list, once an hour at most (the API sends an hour's Cache-Control and an ETag). */
export function useEncounterList() {
  return useQuery({
    queryKey: ["encounters"],
    staleTime: 60 * 60_000,
    retry: 1,
    queryFn: fetchEncounterList,
  });
}

/**
 * GET /v1/encounters. The browser may answer from a copy cached under the list's earlier shape (raids by zone, with no
 * `seasons`) for up to an hour after a deploy, so a body without `seasons` is fetched again past the cache.
 */
export async function fetchEncounterList(): Promise<EncounterList> {
  const first = await unwrap(api().GET("/v1/encounters"));
  if (Array.isArray((first as Partial<EncounterList> | undefined)?.seasons)) return first;
  return unwrap(api().GET("/v1/encounters", { cache: "no-cache" }));
}

const OTHER = "Other encounters";

function listedIds(list: EncounterList | undefined): Set<number> {
  return new Set(list?.seasons.flatMap((s) => s.raids.flatMap((r) => r.encounters.map((e) => e.encounter_id))) ?? []);
}

/**
 * The list's sections. With the list: one per season in the API's order, its raids in order, then "Other encounters"
 * for those seen this visit (or named in the URL) that the list lacks. Without it: one section with no heading of the
 * encounters seen this visit and the one in the URL. `selected` is the URL's encounter, shown as "Encounter <id>" when
 * nothing names it.
 */
export function encounterSections(list: EncounterList | undefined, known: KnownEncounter[], selected: number | null): EncounterSection[] {
  const listed = listedIds(list);
  const rest = known.filter((e) => !listed.has(e.id));
  if (selected && !listed.has(selected) && !rest.some((e) => e.id === selected)) rest.push({ id: selected, name: `Encounter ${selected}` });
  const loose = (heading: string | null): EncounterSection => ({ heading, raids: [{ name: null, lair: false, encounters: rest }] });
  if (!list) return rest.length ? [loose(null)] : [];
  const sections: EncounterSection[] = list.seasons.map((s) => ({
    heading: s.expansion ? `${s.expansion}: ${s.name}` : s.name,
    raids: s.raids
      .map((r) => ({
        // A zone no season claims is one raid named like its section: the heading says it once.
        name: s.raids.length === 1 && r.name === s.name ? null : r.name,
        lair: r.kind === "lair",
        encounters: r.encounters.map((e) => ({ id: e.encounter_id, name: e.name })),
      }))
      .filter((r) => r.encounters.length > 0),
  }));
  if (rest.length) sections.push(loose(OTHER));
  return sections.filter((s) => s.raids.length > 0);
}

/** An encounter's name from the list, else from the encounters seen this visit; null when neither has it. */
export function encounterName(list: EncounterList | undefined, known: KnownEncounter[], id: number): string | null {
  for (const season of list?.seasons ?? []) {
    for (const raid of season.raids) {
      const hit = raid.encounters.find((e) => e.encounter_id === id);
      if (hit) return hit.name;
    }
  }
  return known.find((e) => e.id === id)?.name ?? null;
}
