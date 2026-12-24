// apps/web/src/components/mechanics/abilities.tsx
//
// A boss with no encounter file: the damage players took by ability, the most first. Nothing here is a failure and no
// ability is called avoidable, because no rule says so.

"use client";

import { spellIdOf } from "@/components/pull/names";
import { SectionCard, TableBox, Th } from "@/components/pull/section-card";
import { AbilityName } from "@/components/shared/ability-name";
import { formatCompact, formatNumber } from "@/lib/format";

import type { PullMechanicsData } from "./queries";

type Taken = NonNullable<PullMechanicsData["taken"]>;

const SHOWN = 7;

function AbilityTable({ rows, label }: { rows: Taken["abilities"]; label: string }) {
  return (
    <TableBox minWidth={520} label={label}>
      <thead>
        <tr>
          <Th>Ability</Th>
          <Th right>Damage</Th>
          <Th right>Hits</Th>
          <Th right>Players hit</Th>
          <Th right>Killing blows</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a.ability_id} className="border-t border-line">
            <th scope="row" className="px-2 py-1.5 text-left font-medium">
              <AbilityName spellId={spellIdOf(a.ability_id)} name={a.name ?? `Ability ${a.ability_id}`} />
            </th>
            <td className="px-2 py-1.5 text-right">{formatNumber(a.damage)}</td>
            <td className="px-2 py-1.5 text-right">{formatNumber(a.hits)}</td>
            <td className="px-2 py-1.5 text-right">{a.players}</td>
            <td className="px-2 py-1.5 text-right">{a.killing_blows}</td>
          </tr>
        ))}
      </tbody>
    </TableBox>
  );
}

export function AbilitiesCard({ taken, note }: { taken: Taken; note?: string }) {
  const rest = taken.abilities.slice(SHOWN);
  const total = rest.reduce((n, a) => n + a.damage, 0);
  return (
    <SectionCard title="Damage taken by ability" note={note} testId="mechanics-abilities">
      <AbilityTable rows={taken.abilities.slice(0, SHOWN)} label="Damage taken by ability" />
      {rest.length > 0 ? (
        <details className="text-[13px]">
          <summary className="cursor-pointer px-2 text-info">
            {rest.length} more, {formatCompact(total)} together
          </summary>
          <AbilityTable rows={rest} label="The other abilities" />
        </details>
      ) : null}
      {taken.own_damage > 0 ? (
        <p className="m-0 px-2 text-[13px] text-mut">
          Players did {formatCompact(taken.own_damage)} to themselves and each other, which isn&apos;t in the list.
        </p>
      ) : null}
    </SectionCard>
  );
}
