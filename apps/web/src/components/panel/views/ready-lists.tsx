// apps/web/src/components/panel/views/ready-lists.tsx
//
// The cooldown availability lists the damage window, burn window and death views draw: what was ready and not used,
// what was still on cooldown from a cast before, and how a player knows a spell.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import {
  AskMark,
  KNOWN_BY_TEXT,
  ReadyMark,
  castAtText,
  exactSpent,
  promptSpent,
  secondsBefore,
} from "@/components/shared/availability";
import { EvidenceChip } from "@/components/shared/evidence-chip";
import { PlayerName } from "@/components/shared/player-name";
import { spellIdOf } from "@/components/pull/names";

import { ListRow, ListSection, type RecordOf } from "../parts";

type ReadyItem = NonNullable<RecordOf<"win">["ready_unused"]>[number];
type SpentItem = NonNullable<RecordOf<"win">["spent_before"]>[number];

const PLAYER_ROW = "96px minmax(0,1fr) auto";

export function Known({ by }: { by: ReadyItem["known_by"] }) {
  return <span className="text-right text-xs whitespace-nowrap text-mut">{KNOWN_BY_TEXT[by]}</span>;
}

/**
 * Cooldowns a player had ready and did not use (or held): player, spell, how they know it. Findings by default; with
 * `ask` they are questions (held through an optimal burn window): the dashed "?" and muted rows.
 */
export function ReadyList({
  title,
  why,
  items,
  code,
  name,
  ask = false,
}: {
  title: string;
  why: string;
  items: readonly ReadyItem[];
  code: string;
  name: string;
  ask?: boolean;
}) {
  return (
    <ListSection title={title} count={items.length} why={why} mark={ask ? <AskMark /> : <ReadyMark />} name={name}>
      {items.map((r) => (
        <ListRow key={`${r.player}:${r.spell_id}`} columns={PLAYER_ROW} muted={ask}>
          <PlayerName name={r.player} code={code} className="truncate" />
          <span className="min-w-0">
            <AbilityName spellId={spellIdOf(r.spell_id)} name={r.spell_name} />
          </span>
          <Known by={r.known_by} />
        </ListRow>
      ))}
    </ListSection>
  );
}

/**
 * Spent-before items, measured against `momentMs` (the window's first hit or start): those the build proves were
 * still on cooldown, then the prompts in their own muted "To check" list, each a question (`what` names the moment:
 * "for it", "when the window opened").
 */
export function SpentLists({
  items,
  momentMs,
  why,
  what,
  code,
}: {
  items: readonly SpentItem[];
  momentMs: number;
  why: string;
  what: string;
  code: string;
}) {
  const exact = exactSpent(items);
  const prompt = promptSpent(items);
  return (
    <>
      <ListSection title="On cooldown from a cast before" count={exact.length} why={why} name="spent-before">
        {exact.map((s) => (
          <ListRow key={s.cast_ref} columns={PLAYER_ROW}>
            <PlayerName name={s.player} code={code} className="truncate" />
            <span className="min-w-0">
              <AbilityName spellId={spellIdOf(s.spell_id)} name={s.spell_name} />
            </span>
            <span className="flex items-center justify-end gap-2 text-xs whitespace-nowrap text-mut">
              {secondsBefore(s.before_ms)}
              <EvidenceChip evidenceRef={s.cast_ref} label={castAtText(momentMs, s.before_ms)} />
            </span>
          </ListRow>
        ))}
      </ListSection>
      <ListSection
        title="To check"
        count={prompt.length}
        why="Questions, not failures: these were likely still on cooldown, but something in the build can bring them back sooner."
        mark={<AskMark />}
        name="to-check"
      >
        {prompt.map((s) => (
          <ListRow key={s.cast_ref} columns="16px minmax(0,1fr)" muted>
            <AskMark className="mt-0.5" />
            <span>
              Was <PlayerName name={s.player} code={code} />
              &apos;s <span className="font-medium">{s.spell_name}</span> back {what}? Cast {secondsBefore(s.before_ms)}.{" "}
              <EvidenceChip evidenceRef={s.cast_ref} label={castAtText(momentMs, s.before_ms)} className="text-ink" />
            </span>
          </ListRow>
        ))}
      </ListSection>
    </>
  );
}
