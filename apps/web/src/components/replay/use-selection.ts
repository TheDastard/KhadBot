// apps/web/src/components/replay/use-selection.ts
//
// The replay's side of the selected ref: what `?ref` (with `?c` or `?f`) is on the replay (selection.ts), and the jump that
// makes opening a ref anywhere on the page land the replay on it. Whenever the selected ref changes to one with a time
// (a ref chip, a finding, an inspector record, a timeline marker, a mark on the floor), the playhead moves to its
// moment, and its spots show on the floor when its record has a place. A ref the timeline doesn't hold but the
// evidence route does (an event that is no failed hit) takes its time from the evidence record, the same request the
// detail window makes. Three exceptions keep a time that isn't the ref's: a page opened with both `?ref` and `?t` stays
// at `?t`, a time link that names a record keeps its own time (panel/open-request.ts), and a ref of another pull is not
// this replay's. A selected ref whose `?t` is cleared (an evidence chip clears it)
// goes back to its moment.

"use client";

import { useEffect, useMemo, useRef } from "react";

import { takeAskedTime } from "@/components/panel/open-request";
import { useEvidence } from "@/components/pull/queries";
import { useFocusCluster, useFocusFailure, useFocusPlayhead, useFocusRef } from "@/lib/focus";
import { currentPlayhead } from "@/lib/playhead";
import { parseRef } from "@/lib/refs";

import type { PullTimelineData } from "./moments/marks";
import { eventSelection, refIndexFor, resolveSelection, type EventRecord, type Selection } from "./selection";

/** What a ref of this pull is on the replay: from the timeline, or for an event it doesn't hold, from its evidence. */
export function useRecordSelection({
  timeline,
  nameOf,
  ref,
  cluster,
  failure,
  atMs,
}: {
  timeline: PullTimelineData | undefined;
  nameOf: (mechanicId: string) => string;
  /** Null for none, or for a ref of another pull. */
  ref: string | null;
  cluster: number | null;
  failure: number | null;
  /** The time that picks among a mechanic's records when neither `cluster` nor `failure` does; else the playhead's. */
  atMs?: number | null;
}): { selection: Selection | null; event: EventRecord | null; waiting: boolean } {
  const index = timeline ? refIndexFor(timeline, nameOf) : null;
  // A mechanic's ref alone means its record at the playhead when the ref was set (a moment row puts the playhead
  // there first), so it is resolved once per ref, not again as the playhead moves.
  const fromTimeline = useMemo(
    () => (index && ref ? resolveSelection(index, ref, cluster, atMs ?? currentPlayhead(), failure) : null),
    [index, ref, cluster, failure, atMs],
  );
  const asksEvidence = !!index && !!ref && !fromTimeline && parseRef(ref)?.kind === "event";
  const evidence = useEvidence(asksEvidence ? ref : null);
  const event = asksEvidence && evidence.data?.kind === "event" ? evidence.data.record : null;
  const fromEvidence = useMemo(() => (event ? eventSelection(event) : null), [event]);
  return { selection: fromTimeline ?? fromEvidence, event, waiting: asksEvidence && evidence.isPending };
}

export interface ReplaySelection {
  selection: Selection | null;
  /** The selected ref is this pull's but neither the timeline nor its evidence gives it a time. */
  untimed: boolean;
}

export function useReplaySelection({
  code,
  fight,
  timeline,
  nameOf,
  onJump,
}: {
  code: string;
  fight: number;
  timeline: PullTimelineData;
  nameOf: (mechanicId: string) => string;
  /** Move the playhead to a selection's moment. */
  onJump: (ms: number) => void;
}): ReplaySelection {
  const ref = useFocusRef();
  const cluster = useFocusCluster();
  const failure = useFocusFailure();
  const noTime = useFocusPlayhead() === null;
  const parsed = ref ? parseRef(ref) : null;
  const ours = !!parsed && parsed.kind !== "plan" && parsed.report === code && parsed.fight === fight;

  const { selection, waiting } = useRecordSelection({ timeline, nameOf, ref: ours ? ref : null, cluster, failure });

  const key = ref === null ? null : `${ref}|${cluster ?? ""}|${failure ?? ""}`;
  // On the first selection only: a link that carries its own time keeps it.
  const first = useRef<{ hadTime: boolean } | null>({ hadTime: currentPlayhead() !== null });
  const done = useRef<string | null>(null);
  useEffect(() => {
    if (key === null) {
      done.current = null;
      first.current = null;
      return;
    }
    // A time link set the ref with its own time (a hit before a death, say): that time stands.
    if (done.current !== key && takeAskedTime(ref, cluster, failure) && !noTime) {
      done.current = key;
      first.current = null;
      return;
    }
    if (done.current === key && !(noTime && selection)) return;
    if (!selection) {
      if (!waiting) {
        done.current = key;
        first.current = null;
      }
      return;
    }
    done.current = key;
    const keepLinkTime = first.current?.hadTime ?? false;
    first.current = null;
    if (keepLinkTime && !noTime) return;
    if (currentPlayhead() !== selection.tMs) onJump(selection.tMs);
  }, [key, ref, cluster, failure, selection, waiting, noTime, onJump]);

  return { selection, untimed: ours && !selection && !waiting };
}
