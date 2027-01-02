// apps/web/src/components/panel/views/death.tsx
//
// The death moment: what killed the player, the damage and healing before it, the defensives active and ready, the
// top hits and the mechanics that hit them.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { ReadyMark } from "@/components/shared/availability";
import { spellIdOf } from "@/components/pull/names";
import { formatNumber, formatSeconds } from "@/lib/format";

import {
  AbilityWithMechanic,
  ListRow,
  ListSection,
  MechChip,
  Muted,
  PanelLayout,
  RecordTime,
  Row,
  Rows,
  Tag,
  type RecordOf,
  type ViewProps,
} from "../parts";
import { Known } from "./ready-lists";

type PersonalItem = NonNullable<RecordOf<"death">["personals_ready"]>[number];

export function DeathView({ record: d, evidenceRef, code, fight, names }: ViewProps<"death">) {
  const n = /:death:(\d+)$/.exec(evidenceRef)?.[1];
  const seconds = (d.window_ms ?? 10_000) / 1000;
  return (
    <PanelLayout
      kind="death"
      evidenceRef={evidenceRef}
      title={
        <>
          Death {n} · <PlayerName name={d.name} code={code} />
        </>
      }
    >
      <div className="flex flex-wrap gap-1.5">
        <Tag>
          <RecordTime tMs={d.t_ms} evidenceRef={evidenceRef} />
        </Tag>
        {d.phase_id ? <Tag>{names.phaseShort(d.phase_id)}</Tag> : null}
        <Tag tone={d.after_cutoff ? "plain" : "bad"}>{d.after_cutoff ? "After cutoff" : "Before cutoff"}</Tag>
      </div>
      <Rows>
        <Row label="Killed by" strong>
          <AbilityWithMechanic
            id={d.killing_ability_id}
            name={d.killing_ability_name}
            code={code}
            fight={fight}
            names={names}
          />
        </Row>
        {d.killer_name ? <Row label="Killer">{d.killer_name}</Row> : null}
        {d.overkill !== null ? <Row label="Overkill">{formatNumber(d.overkill)}</Row> : null}
        {d.time_to_die_ms !== null ? <Row label="Time to die">{formatSeconds(d.time_to_die_ms)}</Row> : null}
        <Row label={`Damage taken, last ${seconds} s`}>{formatNumber(d.window_damage)}</Row>
        {d.window_healing !== null ? (
          <Row label={`Healing received, last ${seconds} s`}>{formatNumber(d.window_healing)}</Row>
        ) : null}
        <Row label="Defensives active">
          {d.active_defensives.length ? d.active_defensives.map((id) => names.spell(id)).join(", ") : "None"}
        </Row>
      </Rows>
      <PersonalsReady
        title="Personals ready, not used"
        why="Known, off cooldown at the death and not cast in its window."
        name="personals-ready"
        items={d.personals_ready ?? []}
      />
      <PersonalsReady
        title="Short cooldowns ready, not used"
        why="Personals with a cooldown under 60 s, which are ready at most deaths."
        name="short-personals-ready"
        items={d.short_personals_ready ?? []}
      />
      {d.top_hits.length ? (
        <div className="flex flex-col gap-1">
          <Muted>Top hits</Muted>
          {d.top_hits.map((h, i) => (
            <div key={i} className="grid grid-cols-[68px_minmax(0,1fr)_auto] gap-2 border-t border-line py-1 text-[13px]">
              <span>
                <RecordTime
                  tMs={h.t_ms}
                  evidenceRef={evidenceRef}
                  caption={`${h.ability_name ?? "An unknown ability"} hits ${d.name} for ${formatNumber(h.amount)}.`}
                />
              </span>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <AbilityWithMechanic id={h.ability_id} name={h.ability_name} code={code} fight={fight} names={names} />
                <span className="text-mut">{h.source_name ?? ""}</span>
              </span>
              <span className="text-right font-medium">{formatNumber(h.amount)}</span>
            </div>
          ))}
        </div>
      ) : null}
      {d.mechanic_ids.length ? (
        <div className="flex flex-col gap-1.5">
          <Muted>
            Mechanics that hit <PlayerName name={d.name} code={code} /> in the last {seconds} s
          </Muted>
          <span className="flex flex-wrap gap-1.5">
            {d.mechanic_ids.map((m) => (
              <MechChip key={m} code={code} fight={fight} id={m} names={names} />
            ))}
          </span>
        </div>
      ) : null}
    </PanelLayout>
  );
}

/** A player's personal defensives ready at their death and not used: spell, how they know it. */
function PersonalsReady({
  title,
  why,
  name,
  items,
}: {
  title: string;
  why: string;
  name: string;
  items: readonly PersonalItem[];
}) {
  return (
    <ListSection title={title} count={items.length} why={why} mark={<ReadyMark />} name={name}>
      {items.map((r) => (
        <ListRow key={r.spell_id} columns="minmax(0,1fr) auto">
          <span className="min-w-0">
            <AbilityName spellId={spellIdOf(r.spell_id)} name={r.spell_name} />
          </span>
          <Known by={r.known_by} />
        </ListRow>
      ))}
    </ListSection>
  );
}
