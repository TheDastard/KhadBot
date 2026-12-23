// apps/web/src/components/replay/caption.ts
//
// The line under the pop-up replay: what happens at its moment, from the record's own fields and nothing else. A
// caller that knows more (a hit's amount, the story's words) passes its own line instead (mini-replay.tsx). Pure,
// tested in caption.test.ts.

import { formatClockTenths } from "@/lib/format";

import { distanceLabel } from "./failure-geometry";
import type { PullTimelineData } from "./marks";
import type { EventRecord, Selection } from "./selection";

/** A line in pieces, so players can be written in their class colour. */
export type CaptionPart = string | { player: string };

type Timeline = Pick<PullTimelineData, "mechanics" | "failures" | "cooldowns" | "dispels" | "windows" | "burns">;

/** How many names a line lists before it counts the rest. */
const NAMED = 3;

function people(names: readonly string[]): CaptionPart[] {
  const shown = names.length > NAMED + 1 ? names.slice(0, NAMED) : names;
  const rest = names.length - shown.length;
  const out: CaptionPart[] = [];
  shown.forEach((player, i) => {
    if (i > 0) out.push(i === shown.length - 1 && rest === 0 ? " and " : ", ");
    out.push({ player });
  });
  if (rest > 0) out.push(` and ${rest} more`);
  return out;
}

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

/** What the record says happens at its own moment. */
function recorded(s: Selection, t: Timeline, event: EventRecord | null): CaptionPart[] {
  switch (s.kind) {
    case "death":
      return [{ player: s.label }, " dies."];
    case "cluster": {
      const m = t.mechanics.find((c) => c.ref === s.ref && c.cluster === s.cluster);
      const hits = m ? `${s.label}: ${m.hits} ${m.hits === 1 ? "hit" : "hits"}.` : `${s.label}.`;
      return m?.failed_players.length ? [`${hits} Failed by `, ...people(m.failed_players), "."] : [hits];
    }
    case "failed-hit": {
      const hit = t.mechanics.flatMap((m) => m.failed_hits ?? []).find((h) => h.event_ref === s.ref);
      if (!hit) return [`${s.label}: a failed hit.`];
      const out: CaptionPart[] = [`${s.label} hits `, { player: hit.target }];
      if (hit.player && hit.player !== hit.target) out.push(", charged to ", { player: hit.player });
      out.push(s.geometry ? `. Measured by the rule: ${distanceLabel(s.geometry.distanceYd)}.` : ".");
      return out;
    }
    case "cast":
    case "failure": {
      const f = t.failures.find((x) => x.ref === s.ref && x.failure === s.failure);
      const out: CaptionPart[] = [`${s.label}: ${s.kind === "cast" ? "an enemy cast counted as a failure" : "a failure"}`];
      if (f?.player) out.push(", charged to ", { player: f.player });
      if (f?.target && f.target !== f.player) out.push(", on ", { player: f.target });
      return [...out, "."];
    }
    case "dispel": {
      const d = t.dispels.find((x) => x.event_ref === s.ref);
      if (!d) return [`${s.label} is dispelled.`];
      return [...(d.dispeller ? [{ player: d.dispeller }, " dispels "] : ["Dispelled: "]), `${s.label} from `, { player: d.player }, "."];
    }
    case "cooldown": {
      const c = t.cooldowns.find((x) => x.ref === s.ref);
      if (!c) return [`${s.label} is cast.`];
      const out: CaptionPart[] = [{ player: c.caster }, ` casts ${c.spell}`];
      if (c.recipient && c.recipient !== c.caster) out.push(" on ", { player: c.recipient });
      out.push(".");
      if (c.end_ms !== null && c.end_ms > c.t_ms) out.push(` It lasted ${seconds(c.end_ms - c.t_ms)}.`);
      return out;
    }
    case "window": {
      const w = t.windows.find((x) => x.ref === s.ref);
      return w ? [`${s.label} #${w.occurrence} starts, ${w.covered ? "covered" : "not covered"}.`] : [`${s.label} starts.`];
    }
    case "burn": {
      const b = t.burns.find((x) => x.ref === s.ref);
      return b ? [`${s.label} #${b.occurrence} starts. It lasted ${seconds(b.end_ms - b.start_ms)}.`] : [`${s.label} starts.`];
    }
    case "event": {
      if (!event) return [`${s.label}.`];
      const out: CaptionPart[] = [`${s.label} (${event.type})`];
      if (event.source) out.push(event.target ? ": " : " by ", { player: event.source });
      if (event.target) out.push(event.source ? " to " : " on ", { player: event.target });
      return [...out, "."];
    }
  }
}

/** The line for the moment `tMs` of `selection`; without one, only the time. */
export function captionFor(tMs: number, selection: Selection | null, timeline: Timeline, event: EventRecord | null = null): CaptionPart[] {
  if (!selection) return [`The pull at ${formatClockTenths(tMs)}.`];
  const away = selection.tMs - tMs;
  const line = recorded(selection, timeline, event);
  return Math.abs(away) < 100 ? line : [`${seconds(Math.abs(away))} ${away > 0 ? "before" : "after"}: `, ...line];
}
