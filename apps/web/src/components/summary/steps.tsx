// apps/web/src/components/summary/steps.tsx
//
// How the pull ended, in time order: each step's number (the one the chart marks), its time, what the story says and
// the records behind it. The cause's own step is labelled, and as probable when the story isn't sure. What came after
// the deaths that lost the pull is one line at the end, its records folded until "Include after the wipe" is on.

"use client";

import { useFocusName } from "@/components/pull/focus-player";
import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { FOCUS_BAR, FocusNote } from "@/components/pull/sections";
import { TimeLink } from "@/components/shared/time-link";
import { cn } from "@/lib/utils";

import { refsOf, stepParts, type NumberedStep } from "./logic";
import type { StoryData } from "./queries";
import { Records } from "./records";
import { sentenceText, Words } from "./words";

const TITLE = { cause: "How it ended", facts: "What happened", short: "What happened", kill: "Closest calls" } as const;

function Step({ step, sure }: { step: NumberedStep; sure: boolean }) {
  const { code } = usePull();
  const focus = useFocusName(code);
  const refs = refsOf(step.sentences);
  const mine = focus !== null && step.sentences.some((s) => s.parts.some((p) => p.kind === "player" && p.text === focus));
  // Steps about deaths are timed by the last of them.
  const record = step.group === "end" || step.subject.kind === "deaths" ? refs.at(-1) : refs[0];
  return (
    <li
      data-step={step.n}
      data-group={step.group}
      className={cn(
        "grid grid-cols-[16px_minmax(0,1fr)] gap-x-2 gap-y-1 border-t border-line px-2 py-2 text-sm sm:grid-cols-[16px_76px_minmax(0,1fr)_auto]",
        mine && FOCUS_BAR,
      )}
    >
      <span aria-hidden className="pt-px font-mono text-xs leading-5 text-mut">
        {step.n}
      </span>
      <span className="flex items-baseline gap-2 text-[13px] leading-5 sm:flex-col sm:items-start sm:gap-0.5">
        <TimeLink
          tMs={step.t_ms}
          evidenceRef={record ?? null}
          caption={step.sentences[0] ? sentenceText(step.sentences[0]) : null}
        />
        {step.group === "cause" ? (
          <span className="text-[11px] leading-tight text-mut">{sure ? "Cause" : "Probable cause"}</span>
        ) : null}
      </span>
      <p className="col-start-2 m-0 min-w-0 leading-5 sm:col-start-3">
        {step.sentences.map((s, i) => (
          <span key={i}>
            {i > 0 ? " " : null}
            <Words sentence={s} />
          </span>
        ))}
        {mine ? <FocusNote /> : null}
      </p>
      <Records
        refs={refs}
        mechanicId={step.subject.kind === "mechanic" ? (step.subject.id ?? null) : null}
        className="col-start-2 max-w-60 self-start sm:col-start-4 sm:justify-end"
      />
    </li>
  );
}

export function StepsCard({ story }: { story: StoryData }) {
  const { full } = usePull();
  const parts = stepParts(story.steps);
  return (
    <SectionCard
      title={story.basis === "kill" && story.steps.length === 1 ? "Closest call" : TITLE[story.basis]}
      testId="summary-steps"
      className="gap-1.5"
    >
      {parts.map((part) => (
        <div key={part.title ?? "all"}>
          {part.title ? <h3 className="m-0 px-2 pb-1 font-sans text-xs font-semibold text-mut">{part.title}</h3> : null}
          <ol className="m-0 list-none p-0">
            {part.steps.map((s) => (
              <Step key={s.n} step={s} sure={story.sure} />
            ))}
          </ol>
        </div>
      ))}
      {parts.length === 0 ? <p className="m-0 px-2 text-[13px] text-mut">No moments to show.</p> : null}
      {story.after.length > 0 ? (
        <div
          data-testid="summary-after"
          className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 border-t border-line px-2 pt-2 text-[13px] text-mut"
        >
          <p className="m-0 min-w-0 flex-1 basis-60 leading-[26px]">
            {story.after.map((s, i) => (
              <span key={i}>
                {i > 0 ? " " : null}
                <Words sentence={s} />
              </span>
            ))}
          </p>
          <Records key={String(full)} refs={refsOf(story.after)} open={full} className="max-w-full" />
        </div>
      ) : null}
    </SectionCard>
  );
}
