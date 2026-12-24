// apps/web/src/components/deaths/checks.tsx
//
// The three checks behind a verdict, the same three in the same order on every death: was there time, was anything
// ready, was the hit avoidable or foreseeable. The answer is the API's and so is every sentence. Defensives that
// decide nothing and no sentence names (only a proc could have readied them, or short and only possibly ready) are
// listed under the second check.

"use client";

import { Fragment } from "react";

import { spellIdOf } from "@/components/pull/names";
import { AbilityName } from "@/components/shared/ability-name";
import type { Sentence } from "@/components/summary/queries";
import { Words } from "@/components/summary/words";
import { cn } from "@/lib/utils";

import { CHECKS, HIT_WORDS, READY_WORDS, TIME_WORDS } from "./logic";
import type { DeathData } from "./queries";

type Personal = DeathData["ready"]["personals"][number];

function Sentences({ sentences }: { sentences: readonly Sentence[] }) {
  return sentences.map((s, i) => (
    <span key={i} className="block">
      <Words sentence={s} />
    </span>
  ));
}

function Uncounted({ label, personals }: { label: string; personals: Personal[] }) {
  if (personals.length === 0) return null;
  return (
    <span className="block text-mut">
      {label}:{" "}
      {personals.map((p, i) => (
        <Fragment key={p.spell_id}>
          {i > 0 ? ", " : null}
          <AbilityName spellId={spellIdOf(p.spell_id)} name={p.name} />
        </Fragment>
      ))}
      . This decides nothing.
    </span>
  );
}

export function Checks({ death: d }: { death: DeathData }) {
  const answers = {
    time: [d.time.answer, TIME_WORDS[d.time.answer]],
    ready: [d.ready.answer, READY_WORDS[d.ready.answer]],
    hit: [d.hit.answer, HIT_WORDS[d.hit.answer]],
  } as const;
  return (
    <section aria-label="Three checks" className="@container rounded-sm border border-line bg-s1" data-testid="death-checks">
      <dl className="m-0">
        {CHECKS.map((check, i) => {
          const [answer, word] = answers[check.id];
          return (
            <div
              key={check.id}
              data-check={check.id}
              data-answer={answer}
              className={cn(
                "grid gap-x-3 gap-y-1 px-3.5 py-3 text-[13px] @[620px]:grid-cols-[220px_100px_minmax(0,1fr)]",
                i > 0 && "border-t border-line",
              )}
            >
              <dt className="text-mut">{check.question}</dt>
              <dd className={cn("m-0 font-semibold", answer === "avoidable" && "text-bad", answer === "unknown" && "text-mut")}>
                {word}
              </dd>
              <dd className="m-0 min-w-0">
                <Sentences sentences={d[check.id].sentences} />
                {check.id === "ready" ? (
                  <>
                    <Uncounted
                      label="Short, and possibly ready"
                      personals={d.ready.personals.filter((p) => p.short && p.state === "maybe")}
                    />
                    <Uncounted
                      label="On cooldown unless a proc shortened it"
                      personals={d.ready.personals.filter((p) => p.state === "proc")}
                    />
                  </>
                ) : null}
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}
