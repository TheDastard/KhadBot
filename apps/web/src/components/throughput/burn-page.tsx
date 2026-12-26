// apps/web/src/components/throughput/burn-page.tsx
//
// One occurrence of a burn window (/throughput/burns/{burn_id}/{n}): how long its adds lived against the others, the
// pull around it, the offensive cooldowns active in it by player, those kept back and those cast before it, and the
// same occurrence on the kill or the night's best pull. Damage by target isn't read here: the page says whether the
// pull holds it.

"use client";

import Link from "next/link";
import { useMemo } from "react";

import { usePull } from "@/components/pull/pull-context";
import { RefChip } from "@/components/pull/ref-chip";
import { SectionCard, TableBox, Th } from "@/components/pull/section-card";
import { SubjectPage } from "@/components/pull/subject";
import { TabLink } from "@/components/pull/tab-link";
import { withSearch } from "@/components/pull/tab-navigation";
import { spellIdOf } from "@/components/pull/names";
import { AbilityName } from "@/components/shared/ability-name";
import { STAKES_TEXT } from "@/components/shared/availability";
import { PlayerName } from "@/components/shared/player-name";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { TimeLink } from "@/components/shared/time-link";
import { sentenceText, Words } from "@/components/summary/words";
import { TimelineSlice } from "@/components/timeline/slice";
import { useFocusCarried } from "@/lib/focus";
import { burnSubject, pullTabPath, type BurnPageId } from "@/lib/pull-route";

import { Answer } from "./answer";
import { BurnWindowsPage, CooldownName, LifetimeBars } from "./burn-windows";
import { Fold } from "./fold";
import { byPlayer, measuredSet, noLength, sameSet, sameWindowPull } from "./logic";
import { usePullBurnWindows, type BurnAnswer, type BurnCooldown, type BurnWindowsData } from "./queries";

const BURN_ROWS = ["burn-windows", "raid-buffs", "offensives"] as const;
/** How much of the pull is drawn on each side of the window. */
const AROUND_MS = 20_000;
/** Players listed before the rest are folded. */
const PLAYERS = 7;

const NAV = "rounded-sm border border-line px-3 py-1.5 text-[13px] text-ink no-underline hover:bg-s2";

// ---------------------------------------------------------------------------
// The cooldowns
// ---------------------------------------------------------------------------

function PlayerRows({ players }: { players: ReadonlyArray<{ player: string; casts: BurnCooldown[] }> }) {
  const { code } = usePull();
  return (
    <TableBox minWidth={360} label="Offensive casts by player">
      <thead>
        <tr>
          <Th>Player</Th>
          <Th>Cooldowns active in the window</Th>
        </tr>
      </thead>
      <tbody>
        {players.map((p) => (
          <tr key={p.player} data-player={p.player} className="border-t border-line align-top">
            <td className="px-2 py-1.5">
              <PlayerName name={p.player} code={code} />
            </td>
            <td className="px-2 py-1.5">
              <span className="flex flex-wrap gap-x-4 gap-y-1">
                {p.casts.map((c) => (
                  <span key={c.ref} className="inline-flex items-center gap-1.5 whitespace-nowrap">
                    <AbilityName spellId={spellIdOf(c.spell_id)} name={c.name} />
                    <TimeLink tMs={c.t_ms!} evidenceRef={c.ref} className="text-xs text-mut" />
                  </span>
                ))}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </TableBox>
  );
}

function UsedCard({ w }: { w: BurnAnswer }) {
  const players = byPlayer(w.used);
  const [shown, more] = [players.slice(0, PLAYERS), players.slice(PLAYERS)];
  return (
    <SectionCard title="Offensive cooldowns in it" testId="burn-used">
      {players.length ? <PlayerRows players={shown} /> : <p className="m-0 text-sm text-mut">None was active.</p>}
      {more.length ? (
        <Fold label={`${more.length} more player${more.length === 1 ? "" : "s"}`}>
          <PlayerRows players={more} />
        </Fold>
      ) : null}
    </SectionCard>
  );
}

function Said({ title, of: cooldowns, note, testId }: { title: string; of: readonly BurnCooldown[]; note?: string; testId: string }) {
  if (!cooldowns.length) return null;
  return (
    <SectionCard title={title} testId={testId}>
      <ul className="m-0 flex list-none flex-col p-0 text-sm">
        {cooldowns.map((c) => (
          <li key={`${c.player}:${c.spell_id}`} data-question={c.question || undefined} className="border-t border-line py-1.5">
            <span className="flex flex-wrap items-center justify-between gap-2">
              <CooldownName c={c} />
              {c.ref ? <RefChip evidenceRef={c.ref} label="cd" /> : null}
            </span>
            {c.words ? (
              <p className="m-0 text-[13px] text-mut">
                <Words sentence={c.words} />
              </p>
            ) : null}
          </li>
        ))}
      </ul>
      {note ? <p className="m-0 text-xs text-mut">{note}</p> : null}
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// Damage by target, and the same window elsewhere
// ---------------------------------------------------------------------------

function DamageByTarget({ stored }: { stored: BurnWindowsData["damage_by_target"] }) {
  return (
    <SectionCard title="Damage by target" testId="burn-damage">
      <p className="m-0 text-sm text-mut">
        {stored === "not_stored"
          ? "This pull was loaded before damage to enemies was stored, so damage by target and by player isn't here."
          : "Damage by target isn't shown here yet."}
      </p>
    </SectionCard>
  );
}

function Elsewhere({ w, own }: { w: BurnAnswer; own: readonly BurnAnswer[] }) {
  const { code, fight, group } = usePull();
  const carried = useFocusCarried();
  const pull = useMemo(() => sameWindowPull(group?.pulls ?? [], fight), [group, fight]);
  const other = usePullBurnWindows(code, pull?.fight ?? 0, pull !== null).data;
  const same = other && sameSet(own, other.windows, w);
  if (!pull || !same) return null;
  const on = pull.outcome === "kill" ? "the kill" : "the night's best wipe";
  return (
    <SectionCard title={`${w.name} #${w.occurrence} on ${on}`} note={pull.label} testId="burn-elsewhere">
      <div className="flex flex-col items-start gap-2 border-t border-line pt-2 text-sm">
        {/* In plain words: its names and times belong to the other pull. */}
        <p className="m-0">{[same.answer, ...same.detail].map(sentenceText).join(" ")}</p>
        <Link
          href={withSearch(pullTabPath(code, pull.fight, "throughput", burnSubject(w.burn_id, w.occurrence)), carried)}
          prefetch={false}
          className="text-info underline-offset-2 hover:underline"
        >
          Open it on {pull.label}
        </Link>
      </div>
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// The page
// ---------------------------------------------------------------------------

function Found({ data, w }: { data: BurnWindowsData; w: BurnAnswer }) {
  const { code, fight, digest } = usePull();
  const span = useMemo(
    () => ({ startMs: Math.max(0, w.start_ms - AROUND_MS), endMs: Math.min(digest.duration_ms, w.end_ms + AROUND_MS) }),
    [w, digest.duration_ms],
  );
  const at = data.windows.indexOf(w);
  const [before, after] = [data.windows[at - 1], data.windows[at + 1]];
  const to = (x: BurnAnswer, text: string) => (
    <TabLink code={code} fight={fight} tab="throughput" subject={burnSubject(x.burn_id, x.occurrence)} className={NAV}>
      {text}
    </TabLink>
  );
  const others = data.windows.filter((x) => x.burn_id === w.burn_id);
  return (
    <>
      <nav aria-label="Burn windows" className="flex flex-wrap items-center justify-between gap-2">
        <TabLink code={code} fight={fight} tab="throughput" subject="burns" className="text-sm">
          ‹ All burn windows
        </TabLink>
        <span className="flex gap-2">
          {before ? to(before, `‹ ${before.name} #${before.occurrence}`) : null}
          {after ? to(after, `${after.name} #${after.occurrence} ›`) : null}
        </span>
      </nav>
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex min-w-0 flex-col gap-2">
          <p className="m-0 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm">
            <b className="font-semibold">
              {w.name} #{w.occurrence}
            </b>
            <TimeLink tMs={w.start_ms} evidenceRef={w.ref} />
            <span data-stakes={w.stakes} className="rounded-sm bg-s3 px-2 text-xs font-semibold text-mut">
              {STAKES_TEXT[w.stakes]}
            </span>
            {w.unfinished ? <span className="text-xs text-mut">{noLength(w.unfinished)}</span> : null}
            <RefChip evidenceRef={w.ref} label="burn" />
          </p>
          <Answer answer={w.answer} detail={w.detail} />
        </div>
        {measuredSet(w) && others.filter(measuredSet).length > 1 ? (
          <SectionCard title="The result, against the other sets" note="How long the adds lived" testId="burn-against">
            <LifetimeBars windows={others} current={w.ref} />
          </SectionCard>
        ) : null}
      </div>
      <SectionCard title={`Around ${w.name} #${w.occurrence}`} testId="section-burn-timeline">
        <TimelineSlice code={code} fight={fight} label={`${w.name} #${w.occurrence}`} rows={BURN_ROWS} preset="damage" span={span} subject={w.ref} />
      </SectionCard>
      <DamageByTarget stored={data.damage_by_target} />
      <UsedCard w={w} />
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Said
          title={w.stakes === "optimal" ? "Kept back: to check" : "Ready and not cast"}
          of={w.held}
          testId="burn-held"
          note={w.stakes === "optimal" ? "The log can't show what a cooldown was kept for." : undefined}
        />
        <Said title="Cast before it" of={w.cast_before} testId="burn-before" note="Whether they could have waited is uncertain." />
        <Elsewhere w={w} own={data.windows} />
      </div>
    </>
  );
}

export function BurnPage({ id }: { id: BurnPageId }) {
  const { code, fight, names } = usePull();
  const answer = usePullBurnWindows(code, fight);
  if (answer.isPending) {
    return (
      <div role="status" aria-busy="true" aria-label="Working out the burn windows">
        <SkeletonBlock height={420} />
      </div>
    );
  }
  // Failed: the list says so, with its way to try again.
  if (!answer.data) return <BurnWindowsPage />;
  const w = answer.data.windows.find((x) => x.burn_id === id.burnId && x.occurrence === id.n);
  return (
    <SubjectPage
      found={w ? <Found key={w.ref} data={answer.data} w={w} /> : null}
      missing={`${names.burn(id.burnId)} #${id.n} didn't open on this pull.`}
      list={<BurnWindowsPage />}
    />
  );
}
