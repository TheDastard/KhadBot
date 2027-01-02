// apps/web/src/components/replay/moments/why-card.tsx
//
// The Why card: why the chosen key moment mattered and what to do about it. Every sentence is the API's: the story's
// step, a death's reason, what a mechanic did. What to do is the story's own change for a damage window, or the
// mechanic's `fix` line, which the Summary and the mechanic's page show too; a moment with neither says so. Its links
// open the subject's page, and its chip and "Open evidence" the record.

"use client";

import { memo, type ReactNode } from "react";

import { VerdictChip } from "@/components/deaths/verdict-chip";
import { sharedReason, type Verdict } from "@/components/deaths/logic";
import { DeathLink } from "@/components/deaths/parts";
import type { DeathData } from "@/components/deaths/queries";
import { usePlayersById, type PullMechanicsData } from "@/components/mechanics/queries";
import { deathNumber } from "@/components/pull/logic";
import { usePull } from "@/components/pull/pull-context";
import { useEncounterNames } from "@/components/pull/queries";
import { TabLink } from "@/components/pull/tab-link";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { wipesText } from "@/components/summary/changes";
import { nightCount, refsOf } from "@/components/summary/logic";
import { useBossMechanics, type Sentence, type StoryData } from "@/components/summary/queries";
import { sentenceText, Words } from "@/components/summary/words";
import { windowSubject } from "@/lib/pull-route";
import { parseRef } from "@/lib/refs";

import { KeyBadge, keyTitle, mixedVerdicts, whoFailed } from "./key-list";
import type { FailureMoment, KeyMoment } from "./key-moments";
import type { PullTimelineData } from "./marks";
import { cardFacts, RecordLinks } from "./moment-card";
import type { Selection } from "../selection";

type Change = StoryData["changes"][number];

/** What a moment's advice is about: a mechanic that was failed, or a damage window by its ref. */
export type Subject = { mechanic: string } | { window: string };

/** The failure or damage window that decided a death's verdict; null when its verdict rests on neither. */
export function decidedBy(d: DeathData): Subject | null {
  if (d.verdict !== "avoidable" && d.verdict !== "raid") return null;
  const share = d.hit.shares.find((s) => s.passed && (s.charged === "self" && !s.mass) === (d.verdict === "avoidable"));
  if (!share?.subject.id) return null;
  if (share.subject.kind === "mechanic") return { mechanic: share.subject.id };
  const window = share.refs.find((r) => parseRef(r)?.kind === "win");
  return window ? { window } : null;
}

const RAID_FIRST: readonly (Verdict | null)[] = ["raid", "avoidable", "survivable", "check", "none", null];
const raidFirst = (deaths: readonly DeathData[]) =>
  [...deaths].sort((a, b) => RAID_FIRST.indexOf(a.verdict) - RAID_FIRST.indexOf(b.verdict) || a.t_ms - b.t_ms);

/** What a moment's advice is about, the raid's problems first. Only what went wrong gets any. */
export function subjectsOf(m: KeyMoment, story: StoryData | undefined, mechanics: PullMechanicsData | undefined): Subject[] {
  if (m.kind === "failure") return [{ mechanic: m.mechanic.mechanic_id }];
  const out: Subject[] = [];
  if (m.kind === "step") {
    const { kind, id } = m.step.subject;
    // The story can name one failed only as the pull was being lost, which the mechanics' own count leaves out.
    const failed =
      story?.changes.some((c) => c.mechanic_id === id) || mechanics?.mechanics.some((x) => x.mechanic_id === id && x.failures > 0);
    if (kind === "mechanic" && id && failed) out.push({ mechanic: id });
    out.push(...refsOf(m.step.sentences).filter((r) => parseRef(r)?.kind === "win").map((window) => ({ window })));
  }
  out.push(...raidFirst(m.deaths).flatMap((d) => decidedBy(d) ?? []));
  const byKey = new Map(out.map((s) => [JSON.stringify(s), s]));
  return [...byKey.values()];
}

/** The story's change for one hit of a damage window. */
const changeFor = (story: StoryData | undefined, window: string): Change | undefined =>
  story?.changes.find((c) => c.window_id && c.why.refs.includes(window));

// ---------------------------------------------------------------------------
// Parts
// ---------------------------------------------------------------------------

function Part({ title, testId, children }: { title: string; testId?: string; children: ReactNode }) {
  return (
    <div className="border-t border-line pt-2.5 text-[13px] leading-[1.5]" data-testid={testId}>
      <h4 className="m-0 mb-0.5 font-sans text-xs font-semibold text-mut">{title}</h4>
      {children}
    </div>
  );
}

function Said({ sentences }: { sentences: readonly Sentence[] }) {
  return sentences.map((s, i) => (
    <span key={i}>
      {i > 0 ? " " : null}
      <Words sentence={s} />
    </span>
  ));
}

const SHOWN_DEATHS = 5;

/** Who died, each with a verdict, and why: once when it is the same for all. */
function Deaths({ deaths }: { deaths: readonly DeathData[] }) {
  const { code, fight } = usePull();
  const reason = sharedReason(deaths);
  const sorted = raidFirst(deaths);
  const more = sorted.length - SHOWN_DEATHS;
  if (sorted.length === 1) {
    return (
      <p className="m-0 text-sm leading-[1.5]">
        <Words sentence={sorted[0]!.reason} />
      </p>
    );
  }
  return (
    <div className="text-[13px] leading-[1.5]">
      {reason ? (
        <p className="m-0 mb-1 text-sm">
          <Words sentence={reason} />
        </p>
      ) : null}
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
        {sorted.slice(0, SHOWN_DEATHS).map((d) => (
          <li key={d.ref}>
            <span className="flex items-baseline justify-between gap-2">
              <DeathLink death={d} />
              {d.verdict ? <VerdictChip verdict={d.verdict} /> : null}
            </span>
            {reason ? null : (
              <span className="text-mut">
                <Words sentence={d.reason} />
              </span>
            )}
          </li>
        ))}
      </ul>
      {more > 0 ? (
        <TabLink code={code} fight={fight} tab="deaths" className="text-xs">
          {more} more on Deaths
        </TabLink>
      ) : null}
    </div>
  );
}

function Failed({ moment: m }: { moment: FailureMoment }) {
  const { code } = usePull();
  const who = whoFailed(m, usePlayersById(code));
  return (
    <>
      <p className="m-0 text-sm leading-[1.5]">
        <Said sentences={m.mechanic.text} />
      </p>
      <Part title="Failed this time" testId="why-who">
        {who.length === 0 ? (
          <>No one can be charged. {m.mechanic.why_no_one}</>
        ) : (
          who.map((p, i) => (
            <span key={p.name}>
              {i > 0 ? ", " : null}
              <PlayerName name={p.name} playerClass={p.playerClass} />
            </span>
          ))
        )}
      </Part>
    </>
  );
}

/** One line of advice; `said` are the sentences the card already shows, so a change's reason isn't said twice. */
function Advice({ subject, story, said }: { subject: Subject; story: StoryData | undefined; said: ReadonlySet<string> }) {
  const { group, names } = usePull();
  const info = useEncounterNames(group?.encounter_id, group?.difficulty).data?.mechanic_info;
  if ("mechanic" in subject) {
    return (
      <p className="m-0">
        <b className="font-semibold">{info?.[subject.mechanic]?.fix?.text}</b>
        <UnverifiedTag verified={names.mechanicVerified(subject.mechanic)} />
      </p>
    );
  }
  const change = changeFor(story, subject.window)!;
  return (
    <p className="m-0">
      <b className="font-semibold">{change.text}</b>{" "}
      {said.has(sentenceText(change.why)) ? null : <Words sentence={change.why} />}
      {change.check ? (
        <span className="block text-mut">
          To check: <Words sentence={change.check} />
        </span>
      ) : null}
    </p>
  );
}

/** The page about the moment's subject. */
function PageLink({ moment: m }: { moment: KeyMoment }) {
  const { code, fight } = usePull();
  const place = m.ref ? parseRef(m.ref) : null;
  const link = (tab: "deaths" | "mechanics" | "throughput", subject: string | null, text = "Open full page") => (
    <TabLink code={code} fight={fight} tab={tab} subject={subject}>
      {text}
    </TabLink>
  );
  if (m.kind === "failure") return link("mechanics", m.mechanic.mechanic_id);
  if (m.deaths.length === 1) return link("deaths", String(deathNumber(m.deaths[0]!.ref)));
  if (m.kind === "step" && m.step.subject.kind === "mechanic") return link("mechanics", m.step.subject.id ?? null);
  if (place?.kind === "win") return link("throughput", windowSubject(place.key, place.n));
  if (m.kind === "step" && m.step.subject.kind === "window") return link("throughput", null, "Open Throughput");
  if (m.kind === "death" || m.step.subject.kind === "deaths") return link("deaths", null, "Open Deaths");
  return null;
}

// ---------------------------------------------------------------------------
// The card
// ---------------------------------------------------------------------------

/** Memoized: the replay around it renders for things that change nothing here. */
export const WhyCard = memo(function WhyCard({
  moment: m,
  story,
  mechanics,
  timeline,
  selection,
}: {
  moment: KeyMoment;
  story: StoryData | undefined;
  mechanics: PullMechanicsData | undefined;
  timeline: PullTimelineData;
  selection: Selection | null;
}) {
  const { code, group, names } = usePull();
  const info = useEncounterNames(group?.encounter_id, group?.difficulty).data?.mechanic_info;
  const subjects = subjectsOf(m, story, mechanics);
  const mechanic = subjects.flatMap((s) => ("mechanic" in s ? [s.mechanic] : []))[0] ?? null;
  const night = useBossMechanics(code, group?.encounter_id, group?.difficulty, mechanic !== null).data;
  const count = nightCount(night, mechanic);
  const advice = subjects.filter((s) => ("mechanic" in s ? info?.[s.mechanic]?.fix : changeFor(story, s.window)));
  const said = new Set(m.kind === "step" ? m.step.sentences.map(sentenceText) : []);
  const mixed = m.kind === "failure" ? null : mixedVerdicts(m.deaths);
  // A death's own reason says what could have been pressed; only what went wrong can lack an instruction.
  const lacks = m.kind === "failure" || (m.kind === "step" && m.step.subject.kind !== "deaths");
  const title = keyTitle(m, names);
  return (
    <section
      aria-label={`Selected moment: ${title}`}
      data-testid="replay-moment-card"
      data-why={m.id}
      className="flex min-w-0 flex-col gap-2.5 px-4 py-3.5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <KeyBadge moment={m} timeline={timeline} sure={story?.sure ?? false} />
        <TimeLink tMs={m.tMs} evidenceRef={m.ref} cluster={m.cluster ?? null} failure={m.failure ?? null} className="ml-auto text-sm" />
      </div>
      <h3 className="m-0 font-display text-xl leading-tight font-semibold break-words">{title}</h3>
      {mixed ? <p className="m-0 text-xs text-mut">{mixed}</p> : null}
      {m.kind === "step" ? (
        <p className="m-0 text-sm leading-[1.5]">
          <Said sentences={m.step.sentences} />
        </p>
      ) : null}
      {m.kind === "failure" ? <Failed moment={m} /> : m.deaths.length > 0 ? <Deaths deaths={m.deaths} /> : null}
      {advice.length > 0 ? (
        <Part title="What to do" testId="why-advice">
          {advice.map((s) => (
            <Advice key={JSON.stringify(s)} subject={s} story={story} said={said} />
          ))}
        </Part>
      ) : lacks ? (
        <Part title="What to do" testId="why-advice">
          <span className="text-mut">KhadBot has no specific change to suggest for this moment.</span>
        </Part>
      ) : null}
      {count ? (
        <Part title="Over the night" testId="why-night">
          {names.mechanic(count.id)} went wrong on {wipesText(count)}.
        </Part>
      ) : null}
      <div className="flex flex-col gap-2 border-t border-line pt-2.5">
        {m.ref ? (
          <>
            <p className="m-0 text-xs text-mut" data-testid="replay-moment-where">
              {cardFacts(null, selection, () => null).where}
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <RecordLinks evidenceRef={m.ref} cluster={m.cluster ?? null} failure={m.failure ?? null} />
            </div>
          </>
        ) : null}
        <span className="text-[13px]">
          <PageLink moment={m} />
        </span>
      </div>
    </section>
  );
});
