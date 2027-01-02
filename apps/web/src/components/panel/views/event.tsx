// apps/web/src/components/panel/views/event.tsx
//
// An event row of the log: its source, target, ability, mechanic, amount and failure.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { spellIdOf, type Names } from "@/components/pull/names";
import { useReportAbilities } from "@/components/pull/queries";
import { formatClockMillis, formatNumber, formatPct } from "@/lib/format";

import { Ability, MechChip, PanelLayout, RecordTime, Row, Rows, Tag, type RecordOf, type ViewProps } from "../parts";

export function EventView({ record: e, evidenceRef, code, fight, names }: ViewProps<"event">) {
  const who = (name: string | null | undefined) => (name ? <PlayerName name={name} code={code} /> : "—");
  return (
    <PanelLayout
      kind="event"
      evidenceRef={evidenceRef}
      title={e.ability ? <Ability id={e.ability_id} name={e.ability} /> : `${e.type} event`}
    >
      <Rows>
        <Row label="Time · phase">
          <RecordTime tMs={e.t_ms} evidenceRef={evidenceRef} text={formatClockMillis(e.t_ms)} />
          {e.phase_id ? ` · ${names.phaseShort(e.phase_id)}` : ""}
        </Row>
        <Row label="Type">{e.type}</Row>
        <Row label="Source → target">
          {e.source ?? "—"} → {who(e.target)}
        </Row>
        {e.ability ? (
          <Row label="Ability">
            <Ability id={e.ability_id} name={e.ability} />{" "}
            {e.ability_id ? <span className="font-mono text-[11px] text-mut">{e.ability_id}</span> : null}
          </Row>
        ) : null}
        <ExtraAbilityRow event={e} code={code} names={names} />
        {e.mechanic_id ? (
          <Row label="Mechanic">
            <MechChip code={code} fight={fight} id={e.mechanic_id} names={names} />
            <UnverifiedTag verified={names.mechanicVerified(e.mechanic_id)} />
          </Row>
        ) : null}
        {e.amount !== null && e.amount !== undefined ? (
          <Row label="Amount · health after">
            {formatNumber(e.amount)}
            {e.hp_pct !== null && e.hp_pct !== undefined ? ` · ${formatPct(e.hp_pct)}` : ""}
          </Row>
        ) : null}
        {e.overkill ? <Row label="Overkill">{formatNumber(e.overkill)}</Row> : null}
      </Rows>
      {e.failure ? (
        <Tag tone="bad">
          Failure{e.blamed ? " · charged to " : ""}
          {e.blamed ? who(e.blamed) : null}
        </Tag>
      ) : null}
    </PanelLayout>
  );
}

/** What a WCL event's second ability is, by its type; another type's extra ability is labelled plainly. */
const EXTRA_ABILITY_LABEL: Record<string, string> = { dispel: "Dispelled", interrupt: "Interrupted" };

/**
 * An event's `extra_ability_id` (the aura a dispel removed, the cast an interrupt stopped) as a Wowhead link named
 * from the report's abilities, with its ID; nothing when the event has none.
 */
function ExtraAbilityRow({ event: e, code, names }: { event: RecordOf<"event">; code: string; names: Names }) {
  const id = e.extra_ability_id;
  const abilities = useReportAbilities(code, typeof id === "number");
  if (typeof id !== "number") return null;
  const name = abilities.data?.abilities.find((a) => a.id === id)?.name ?? names.spell(id);
  return (
    <Row label={EXTRA_ABILITY_LABEL[e.type] ?? "Extra ability"}>
      <AbilityName spellId={spellIdOf(id)} name={name} />{" "}
      <span className="font-mono text-[11px] text-mut">{id}</span>
    </Row>
  );
}
