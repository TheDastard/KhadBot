// apps/web/src/components/throughput/window-page.tsx
//
// One hit of a damage window (/throughput/windows/{window_id}/{n}): what was up for it, what the raid's health did, the
// pull around it, every raid cooldown near it by name, who was lowest just after it, and the same hit on the kill or
// the night's best pull. Another pull keeps the page, so a pull without this hit says so over the whole list.
//
// This is the one place that names who had a cooldown ready, with the line that says what the log can't show beside
// it. A cooldown that may have been back is asked about, never stated.

"use client";

import Link from "next/link";
import { useMemo, type ReactNode } from "react";

import { useFocusName } from "@/components/pull/focus-player";
import { usePull } from "@/components/pull/pull-context";
import { RefChip } from "@/components/pull/ref-chip";
import { SectionCard } from "@/components/pull/section-card";
import { SubjectPage } from "@/components/pull/subject";
import { TabLink } from "@/components/pull/tab-link";
import { withSearch } from "@/components/pull/tab-navigation";
import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { sentenceText, Words } from "@/components/summary/words";
import { TimelineSlice } from "@/components/timeline/slice";
import { useFocusCarried } from "@/lib/focus";
import { pullTabPath, windowSubject, type WindowPageId } from "@/lib/pull-route";

import { Answer } from "./answer";
import { DAMAGE_ROWS, DamageTakenPage, LinesKey } from "./damage-taken";
import { Fold } from "./fold";
import { laneNotes, lowest, peaksOf, sameWindowPull, seconds } from "./logic";
import { usePullDamageTaken, useWindowLows, type DamageTakenData, type DamageWindow, type WindowCooldown } from "./queries";
import { StateBadge } from "./window-rows";

/** How much of the pull is drawn on each side of the hit. */
const AROUND_MS = 45_000;
/** Questions listed before the rest are folded. */
const ASKED = 4;

const NAV = "rounded-sm border border-line px-3 py-1.5 text-[13px] text-ink no-underline hover:bg-s2";

// ---------------------------------------------------------------------------
// The raid cooldowns around it
// ---------------------------------------------------------------------------

function Group({ title, children, name }: { title: ReactNode; children: ReactNode; name: string }) {
  return (
    <div data-group={name} className="flex flex-col gap-1 border-t border-line pt-2 text-sm">
      <h3 className="m-0 font-sans text-xs font-semibold text-mut">{title}</h3>
      {children}
    </div>
  );
}

function CooldownLine({ c, when }: { c: WindowCooldown; when?: string }) {
  const { code } = usePull();
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
        {c.player ? <PlayerName name={c.player} code={code} /> : null}
        <AbilityName spellId={c.spell_id} name={c.name} />
        {c.player ? null : <span className="text-mut">{c.procced ? "procced, with no cast in the log" : "with no cast in the log"}</span>}
        {when ? <span className="text-mut">{when}</span> : null}
      </span>
      {c.ref ? <RefChip evidenceRef={c.ref} label="cd" /> : null}
    </div>
  );
}

function Lines({ of: cooldowns, when }: { of: readonly WindowCooldown[]; when?: (gap: string, c: WindowCooldown) => string }) {
  return cooldowns.map((c, i) => (
    <CooldownLine key={c.ref ?? `${c.spell_id}:${i}`} c={c} when={when && typeof c.gap_ms === "number" ? when(seconds(c.gap_ms), c) : undefined} />
  ));
}

function Question({ c }: { c: WindowCooldown }) {
  const { code } = usePull();
  return c.question ? (
    <p data-question="" className="m-0 text-[13px] text-mut [&_a]:text-mut">
      {c.player ? (
        <>
          <PlayerName name={c.player} code={code} />:{" "}
        </>
      ) : null}
      <Words sentence={c.question} />
    </p>
  ) : null;
}

function CooldownsCard({ w }: { w: DamageWindow }) {
  const { code } = usePull();
  const [asked, more] = [w.to_check.slice(0, ASKED), w.to_check.slice(ASKED)];
  return (
    <SectionCard title="Raid cooldowns" testId="window-cooldowns">
      <Group title="Up when it hit" name="up">
        {w.up.length ? <Lines of={w.up} /> : <span>None</span>}
      </Group>
      {w.came_after.length ? (
        <Group title="Came after" name="after">
          <Lines of={w.came_after} when={(gap) => `${gap} after its first hit`} />
        </Group>
      ) : null}
      {w.ended_before.length ? (
        <Group title="Before it hit" name="before">
          <Lines of={w.ended_before} when={(gap, c) => (c.from_cast ? `cast ${gap} before` : `ended ${gap} before`)} />
        </Group>
      ) : null}
      <Group title="Certainly ready" name="ready">
        {w.ready.length ? (
          <>
            {w.ready.map((r) => (
              <span key={r.spell_id} className="flex flex-wrap items-baseline gap-x-1.5">
                <AbilityName spellId={r.spell_id} name={r.name} />
                <span>
                  {r.players.map((p, i) => (
                    <span key={p}>
                      {i ? ", " : ""}
                      <PlayerName name={p} code={code} />
                    </span>
                  ))}
                </span>
              </span>
            ))}
            <p className="m-0 text-xs text-mut">The log can&apos;t show what they were kept for.</p>
          </>
        ) : (
          <span>None the log can show</span>
        )}
      </Group>
      {w.on_cooldown.length ? (
        <Group title="On cooldown" name="on-cooldown">
          <Lines of={w.on_cooldown} when={(gap) => `cast ${gap} before`} />
        </Group>
      ) : null}
      {asked.length ? (
        <Group title={<span className="rounded-sm border border-dashed border-mut px-1.5 font-medium">To check</span>} name="to-check">
          {asked.map((c, i) => (
            <Question key={c.ref ?? i} c={c} />
          ))}
          {more.length ? (
            <Fold label={`${more.length} more to check`}>
              {more.map((c, i) => (
                <Question key={c.ref ?? i} c={c} />
              ))}
            </Fold>
          ) : null}
        </Group>
      ) : null}
      <p className="m-0 border-t border-line pt-2 text-xs text-mut">
        A cooldown counts as a player&apos;s once they cast it in this pull, or when their talents are known.
      </p>
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// Who was lowest, and the same hit elsewhere
// ---------------------------------------------------------------------------

function LowestCard({ w }: { w: DamageWindow }) {
  const { code, fight } = usePull();
  const lows = useWindowLows(code, fight, w.t_ms);
  const players = lowest(lows.data);
  return (
    <SectionCard title="Who was lowest" note="In the second after it hit" testId="window-lowest">
      {players.length ? (
        <ul className="m-0 flex list-none flex-col p-0 text-sm">
          {players.map((p) => (
            <li key={p.actor_id} className="flex justify-between gap-2 border-t border-line py-1.5">
              <PlayerName name={p.name} code={code} />
              <span className="font-mono">{p.dead ? "Died" : `${Math.round(p.pct!)}%`}</span>
            </li>
          ))}
        </ul>
      ) : lows.isPending ? (
        <SkeletonBlock height={150} />
      ) : (
        <p className="m-0 text-[13px] text-mut">
          {lows.isError ? "The players' health couldn't be read." : "The log shows nobody's health in that second."}
        </p>
      )}
    </SectionCard>
  );
}

function ElsewhereCard({ w }: { w: DamageWindow }) {
  const { code, fight, group } = usePull();
  const carried = useFocusCarried();
  const pull = useMemo(() => sameWindowPull(group?.pulls ?? [], fight), [group, fight]);
  const other = usePullDamageTaken(code, pull?.fight ?? 0, pull !== null).data;
  const same = other?.windows.find((x) => x.window_id === w.window_id && x.occurrence === w.occurrence);
  if (!pull || !same) return null;
  const on = pull.outcome === "kill" ? "the kill" : "the night's best wipe";
  return (
    <SectionCard title={`${w.name} #${w.occurrence} on ${on}`} note={pull.label} testId="window-elsewhere">
      <div className="flex flex-col items-start gap-2 border-t border-line pt-2 text-sm">
        <StateBadge state={same.state} />
        {/* In plain words: its names and times belong to the other pull. */}
        <p className="m-0">{[same.answer, ...same.detail].map(sentenceText).join(" ")}</p>
        <Link
          href={withSearch(pullTabPath(code, pull.fight, "throughput", windowSubject(w.window_id, w.occurrence)), carried)}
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

function Found({ data, w }: { data: DamageTakenData; w: DamageWindow }) {
  const { code, fight, digest } = usePull();
  const focus = useFocusName(code);
  const lanes = useMemo(() => ({ notes: laneNotes(data, w.ref), focus }), [data, w.ref, focus]);
  const peaks = useMemo(() => peaksOf(data.big_hits), [data]);
  const span = useMemo(
    () => ({ startMs: Math.max(0, w.t_ms - AROUND_MS), endMs: Math.min(digest.duration_ms, w.end_ms + AROUND_MS) }),
    [w, digest.duration_ms],
  );
  const at = data.windows.indexOf(w);
  const [before, after] = [data.windows[at - 1], data.windows[at + 1]];
  const to = (x: DamageWindow, text: string) => (
    <TabLink code={code} fight={fight} tab="throughput" subject={windowSubject(x.window_id, x.occurrence)} className={NAV}>
      {text}
    </TabLink>
  );
  return (
    <>
      <nav aria-label="Damage windows" className="flex flex-wrap items-center justify-between gap-2">
        <TabLink code={code} fight={fight} tab="throughput" className="text-sm">
          ‹ All damage taken
        </TabLink>
        <span className="flex gap-2">
          {before ? to(before, `‹ ${before.name} #${before.occurrence}`) : null}
          {after ? to(after, `${after.name} #${after.occurrence} ›`) : null}
        </span>
      </nav>
      <Answer answer={w.answer} detail={w.detail} />
      <SectionCard title={`${w.name} #${w.occurrence}`} note={<StateBadge state={w.state} />} testId="section-damage-taken">
        <LinesKey />
        <TimelineSlice code={code} fight={fight} label={`${w.name} #${w.occurrence}`} rows={DAMAGE_ROWS} preset="survival" span={span} subject={w.ref} lanes={lanes} peaks={peaks} />
      </SectionCard>
      <div className="grid items-start gap-4 lg:grid-cols-3">
        <CooldownsCard w={w} />
        <LowestCard w={w} />
        <ElsewhereCard w={w} />
      </div>
    </>
  );
}

export function WindowPage({ id }: { id: WindowPageId }) {
  const { code, fight, names } = usePull();
  const answer = usePullDamageTaken(code, fight);
  if (answer.isPending) {
    return (
      <div role="status" aria-busy="true" aria-label="Working out what the raid's cooldowns met">
        <SkeletonBlock height={420} />
      </div>
    );
  }
  // Failed: the list says so, with its way to try again.
  if (!answer.data) return <DamageTakenPage />;
  const w = answer.data.windows.find((x) => x.window_id === id.windowId && x.occurrence === id.n);
  return (
    <SubjectPage
      found={w ? <Found key={w.ref} data={answer.data} w={w} /> : null}
      missing={`${names.window(id.windowId)} #${id.n} didn't hit on this pull.`}
      list={<DamageTakenPage />}
    />
  );
}
