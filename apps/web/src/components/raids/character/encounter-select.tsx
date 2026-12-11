// apps/web/src/components/raids/character/encounter-select.tsx
//
// The character search's Encounter select: "Any encounter", then the groups `encounterGroups` builds (one per raid
// once GET /v1/encounters has answered; the encounters seen this visit until then or if it fails).

"use client";

import { Fragment } from "react";

import { encounterGroups, useEncounterList, type KnownEncounter } from "./encounters";

interface EncounterSelectProps {
  id: string;
  value: string;
  onChange: (value: string) => void;
  /** The encounters seen in this visit's searches. */
  known: KnownEncounter[];
  /** The encounter the URL names, offered even when nothing else does. */
  selected: number | null;
}

export function EncounterSelect({ id, value, onChange, known, selected }: EncounterSelectProps) {
  const list = useEncounterList();
  const groups = encounterGroups(list.data, known, selected);
  return (
    <select
      id={id}
      name="encounter"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-busy={list.isPending ? true : undefined}
      className="min-h-10 w-full rounded-sm border border-line bg-s2 px-3 py-2 text-sm text-ink"
    >
      <option value="">Any encounter</option>
      {groups.map((group) => {
        const options = group.encounters.map((e) => (
          <option key={e.id} value={e.id}>
            {e.name}
          </option>
        ));
        return group.label ? (
          <optgroup key={group.label} label={group.label}>
            {options}
          </optgroup>
        ) : (
          <Fragment key="">{options}</Fragment>
        );
      })}
    </select>
  );
}
