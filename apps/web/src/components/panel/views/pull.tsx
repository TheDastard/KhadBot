// apps/web/src/components/panel/views/pull.tsx
//
// The pull summary: outcome, progress, deaths, data coverage and who the bosses hit.

"use client";

import { PlayerName } from "@/components/shared/player-name";
import { formatClockTenths, formatPct } from "@/lib/format";

import { Muted, PanelLayout, RecordTime, Row, Rows, type ViewProps } from "../parts";

export function PullView({ record: p, evidenceRef, code, names }: ViewProps<"pull">) {
  const kill = p.outcome === "kill";
  return (
    <PanelLayout kind="pull" evidenceRef={evidenceRef} title={`${p.encounter_name} · pull summary`}>
      <Rows>
        <Row label="Outcome · duration">
          {kill ? "Kill" : "Wipe"} · {formatClockTenths(p.duration_ms)}
        </Row>
        <Row label="Fight % · boss health">
          {p.boss_pct === null ? "—" : formatPct(p.boss_pct, 2)} · {p.boss_hp_pct === null ? "—" : formatPct(p.boss_hp_pct, 2)}
        </Row>
        <Row label="Phase reached">{names.phaseShort(p.phase_reached) ?? "—"}</Row>
        <Row label="Cutoff">{p.cutoff_ms === null ? "None" : <RecordTime tMs={p.cutoff_ms} evidenceRef={null} caption="The death cutoff." />}</Row>
        <Row label="Deaths · before cutoff">
          {p.deaths} · {p.deaths_before_cutoff}
        </Row>
        <Row label="Coverage · anomalies">
          {p.coverage[0]?.toUpperCase()}
          {p.coverage.slice(1)} · {p.anomalies.length}
        </Row>
      </Rows>
      {p.aggro.length ? (
        <Muted>
          Aggro:{" "}
          {p.aggro.map((a, i) => (
            <span key={a.npc}>
              {i > 0 ? " · " : ""}
              {a.npc} {a.swings} swings
              {a.targets.map((t) => (
                <span key={t.name}>
                  , <PlayerName name={t.name} code={code} /> {formatPct(t.share_pct)}
                </span>
              ))}
            </span>
          ))}
        </Muted>
      ) : null}
    </PanelLayout>
  );
}
