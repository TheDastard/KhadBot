// apps/web/src/components/panel/views/window.tsx
//
// A damage window's coverage: the raid cooldowns active, what was ready at it or still on cooldown, and the window's
// other occurrences.

"use client";

import { StatusBadge } from "@/components/shared/status-badge";
import { useLazyOverview } from "@/components/pull/queries";
import { formatSeconds } from "@/lib/format";

import { ListRow, ListSection, PanelLayout, RecordTime, Row, Rows, Tag, type ViewProps } from "../parts";
import { ReadyList, SpentLists } from "./ready-lists";

export function WindowView({ record: w, evidenceRef, code, fight, names }: ViewProps<"win">) {
  const overview = useLazyOverview(code, fight, true);
  const others = (overview.data?.windows ?? []).filter((o) => o.window_id === w.window_id && o.ref !== evidenceRef);
  return (
    <PanelLayout kind="win" evidenceRef={evidenceRef} title={`${names.window(w.window_id)} · ${w.occurrence}`}>
      <span className="self-start">
        <StatusBadge status={w.covered ? "covered" : "missed"} />
      </span>
      <Rows>
        <Row label="Starts">
          <RecordTime tMs={w.t_ms} evidenceRef={evidenceRef} />
        </Row>
        <Row label="Raid cooldowns active">
          {w.defensive_cooldowns_active.length ? w.defensive_cooldowns_active.map((id) => names.spell(id)).join(", ") : "None"}
        </Row>
        <Row label="Expected">{w.expected_defensive_cooldowns}</Row>
        {(w.defensive_cooldowns_late ?? []).map((l) => (
          <Row key={l.spell_id} label={`${names.spell(l.spell_id)} came`}>
            {formatSeconds(l.late_ms)} after its first hit
          </Row>
        ))}
      </Rows>
      <ReadyList
        title="Ready and not used"
        why="Raid and external defensives off cooldown at the first hit, their player alive, not cast on this occurrence."
        items={w.ready_unused ?? []}
        code={code}
        name="ready-unused"
      />
      <SpentLists
        items={w.spent_before ?? []}
        momentMs={w.t_ms}
        why="Cast too shortly before to be back at the first hit, by the build's shortest cooldown."
        what="for it"
        code={code}
      />
      <ListSection
        title="Other occurrences"
        count={others.length}
        why="Raid cooldowns active on each, to compare with this one."
        name="other-occurrences"
      >
        {others.map((o) => {
          const ready = o.ready_unused?.length ?? 0;
          return (
            <ListRow key={o.ref} columns="auto minmax(0,1fr) auto">
              <span className="text-mut whitespace-nowrap tabular-nums">
                {o.occurrence} · <RecordTime tMs={o.t_ms} evidenceRef={o.ref} />
              </span>
              <span className="min-w-0">
                {o.defensive_cooldowns_active.length
                  ? o.defensive_cooldowns_active.map((id) => names.spell(id)).join(", ")
                  : "None"}
              </span>
              <span className="flex items-center justify-end gap-2 text-xs whitespace-nowrap text-mut">
                {ready ? `${ready} ready` : null}
                <Tag tone={o.covered ? "plain" : "bad"}>{o.covered ? "Covered" : "Missed"}</Tag>
              </span>
            </ListRow>
          );
        })}
      </ListSection>
    </PanelLayout>
  );
}
