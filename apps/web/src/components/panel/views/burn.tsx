// apps/web/src/components/panel/views/burn.tsx
//
// A burn window: its stakes, and the offensive cooldowns used, held and spent before.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import {
  STAKES_TEXT,
  STAKES_WHY,
  exactSpent,
  heldIsFinding,
  heldText,
  promptSpent,
} from "@/components/shared/availability";
import { EvidenceChip } from "@/components/shared/evidence-chip";
import { PlayerName } from "@/components/shared/player-name";
import { spellIdOf } from "@/components/pull/names";
import { capitalize, formatClockTenths, formatSeconds } from "@/lib/format";
import { cn } from "@/lib/utils";

import { ListRow, ListSection, PanelLayout, RecordTime, Row, Rows, Tag, type ViewProps } from "../parts";
import { ReadyList, SpentLists } from "./ready-lists";

/** "−12.0 s" or "+0.9 s": a cast's time from the window's start. */
export function fromStart(tMs: number, startMs: number): string {
  const d = tMs - startMs;
  return `${d < 0 ? "−" : "+"}${formatSeconds(Math.abs(d))}`;
}

export function BurnView({ record: b, evidenceRef, code, names }: ViewProps<"burn">) {
  const used = [...(b.offensives_used ?? [])].sort((x, y) => x.t_ms - y.t_ms);
  const held = b.held ?? [];
  const spent = b.spent_before ?? [];
  const name = names.burn(b.burn_id);
  const finding = heldIsFinding(b.stakes);
  const heldWords = heldText(b.stakes, held.length);
  return (
    <PanelLayout kind="burn" evidenceRef={evidenceRef} title={`${name} · ${b.occurrence}`}>
      <div className="flex flex-wrap gap-1.5">
        <Tag>
          <RecordTime tMs={b.start_ms} evidenceRef={evidenceRef} /> – {formatClockTenths(b.end_ms)}
        </Tag>
        <Tag>{formatSeconds(b.end_ms - b.start_ms)}</Tag>
        <Tag>{STAKES_TEXT[b.stakes]} window</Tag>
        <Tag tone={held.length && finding ? "warn" : "plain"}>
          {capitalize(heldWords)}
        </Tag>
      </div>
      <span className="text-xs text-mut" data-stakes={b.stakes}>
        {STAKES_WHY[b.stakes]}
      </span>
      <Rows>
        <Row label="Offensive cooldowns used">{used.length}</Row>
        <Row label="Held">{finding ? held.length : 0}</Row>
        <Row label="On cooldown from a cast before">{exactSpent(spent).length}</Row>
        <Row label="To check">{promptSpent(spent).length + (finding ? 0 : held.length)}</Row>
      </Rows>
      <ReadyList
        title={finding ? "Held" : "To check: held"}
        why={
          finding
            ? "Offensives ready for the whole window, their player alive throughout, not cast in it."
            : "Questions, not failures: offensives ready for the whole window and not cast in it, which the window's stakes leave room for."
        }
        items={held}
        code={code}
        name={finding ? "held" : "held-to-check"}
        ask={!finding}
      />
      <SpentLists
        items={spent}
        momentMs={b.start_ms}
        why="Cast too shortly before to be back when the window opened, by the build's shortest cooldown."
        what="when the window opened"
        code={code}
      />
      <ListSection
        title="Used"
        count={used.length}
        why="Offensives whose effect covered part of the window, by cast time from the window's start."
        name="used"
      >
        {used.map((u) => (
          <ListRow key={u.cast_ref} columns="62px 92px minmax(0,1fr) auto">
            <span className={cn("font-mono", u.t_ms < b.start_ms && "text-mut")}>{fromStart(u.t_ms, b.start_ms)}</span>
            <PlayerName name={u.player} code={code} className="truncate" />
            <span className="min-w-0">
              <AbilityName spellId={spellIdOf(u.spell_id)} name={u.spell_name} />
            </span>
            <EvidenceChip evidenceRef={u.cast_ref} label={`cast ${formatClockTenths(u.t_ms)}`} />
          </ListRow>
        ))}
      </ListSection>
    </PanelLayout>
  );
}
