// apps/web/src/components/summary/words.tsx
//
// A sentence of the pull's story, as the API words it, with its parts made usable: a time opens the pop-up replay, a
// mechanic, damage window or player opens its page, and an ability or cooldown is a Wowhead link. Nothing is
// reworded here.
//
// One hit of a window opens that hit's page, and a window's name alone opens Throughput, which lists its hits. A player
// has no page of their own yet: their name opens their death, or Mechanics when they lived.

"use client";

import { Fragment } from "react";

import { AbilityName } from "@/components/shared/ability-name";
import { MechanicTooltip } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { spellIdOf } from "@/components/pull/names";
import { deathNumber } from "@/components/pull/logic";
import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { windowSubject } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import { usePullDeaths } from "./deaths";
import { recordAt } from "./logic";
import type { Sentence, StoryPart } from "./queries";

/** A name in a sentence: ink, underlined, so it reads as text first and a link second. */
const NAME = "font-semibold text-ink decoration-line hover:decoration-info";

export const sentenceText = (s: Sentence) => s.parts.map((p) => p.text).join("");

function Part({ part, sentence, headline }: { part: StoryPart; sentence: Sentence; headline: boolean }) {
  const { code, fight, names } = usePull();
  const deaths = usePullDeaths();
  switch (part.kind) {
    case "time":
      return part.t_ms === null ? (
        part.text
      ) : (
        <TimeLink
          tMs={part.t_ms!}
          text={part.text}
          evidenceRef={recordAt(part, sentence.refs, deaths)}
          caption={sentenceText(sentence)}
          className={cn("mx-0 items-baseline px-0.5", headline && "font-display")}
        />
      );
    case "mechanic":
      return (
        <MechanicTooltip facts={names.mechanicFacts(part.id ?? "")}>
          <TabLink code={code} fight={fight} tab="mechanics" subject={part.id} className={NAME}>
            {part.text}
          </TabLink>
        </MechanicTooltip>
      );
    case "window":
      return (
        <TabLink
          code={code}
          fight={fight}
          tab="throughput"
          subject={part.id && part.value ? windowSubject(part.id, part.value) : null}
          className={NAME}
        >
          {part.text}
        </TabLink>
      );
    case "player": {
      const death = deaths.find((d) => d.name === part.text);
      const n = death ? deathNumber(death.ref) : null;
      return (
        <TabLink
          code={code}
          fight={fight}
          tab={n === null ? "mechanics" : "deaths"}
          subject={n === null ? null : String(n)}
          className="text-inherit"
        >
          <PlayerName name={part.text} code={code} />
        </TabLink>
      );
    }
    case "ability":
    case "cooldown":
      return <AbilityName spellId={spellIdOf(Number(part.id))} name={part.text} />;
    case "health":
    case "alive":
    case "damage":
    case "count":
      return headline ? part.text : <span className="font-medium whitespace-nowrap">{part.text}</span>;
    default:
      return part.text;
  }
}

export interface GluedPart {
  part: StoryPart;
  before: string;
  after: string;
}

/** Parts drawn as boxes of their own, which a line could otherwise break from the punctuation that touches them. */
const BOXES: ReadonlySet<StoryPart["kind"]> = new Set(["time", "ability", "cooldown"]);

/** The parts with the punctuation that touches a box moved to it, so a line never breaks between "1:47" and ")". */
export function glued(parts: readonly StoryPart[]): GluedPart[] {
  const out: GluedPart[] = parts.map((part) => ({ part, before: "", after: "" }));
  out.forEach((g, i) => {
    if (!BOXES.has(g.part.kind)) return;
    const [prev, next] = [out[i - 1], out[i + 1]];
    if (prev?.part.kind === "text" && prev.part.text.endsWith("(")) {
      g.before = "(";
      prev.part = { ...prev.part, text: prev.part.text.slice(0, -1) };
    }
    const marks = next?.part.kind === "text" ? (/^[).,:;]+/.exec(next.part.text)?.[0] ?? "") : "";
    if (next && marks) {
      g.after = marks;
      next.part = { ...next.part, text: next.part.text.slice(marks.length) };
    }
  });
  return out;
}

export function Words({ sentence, headline = false }: { sentence: Sentence; headline?: boolean }) {
  return glued(sentence.parts).map(({ part, before, after }, i) => {
    const inner = <Part part={part} sentence={sentence} headline={headline} />;
    return before || after ? (
      <span key={i} className="whitespace-nowrap">
        {before}
        {inner}
        {after}
      </span>
    ) : (
      <Fragment key={i}>{inner}</Fragment>
    );
  });
}
