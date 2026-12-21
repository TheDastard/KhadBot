// apps/web/src/components/replay/use-selection.ts
//
// The replay's side of the selected ref: what `?ref` (with `?c` or `?f`) is on the replay (selection.ts), and the jump that
// makes opening a ref anywhere on the page land the replay on it. Whenever the selected ref changes to one with a time
// (a ref chip, a finding, an inspector record, a timeline marker, a mark on the floor), the playhead moves to its
// moment, and its spots show on the floor when its record has a place. A ref the timeline doesn't hold but the
// evidence route does (an event that is no failed hit) takes its time from the evidence record, the same request the
// detail window makes. Two exceptions keep a link's own time: a page opened with both `?ref` and `?t` stays at `?t`,
// and a ref of another pull is not this replay's. A selected ref whose `?t` is cleared (an evidence chip clears it)
// goes back to its moment.

"use client";

import { useEffect, useMemo, useRef } from "react";

import { useEvidence } from "@/components/pull/queries";
import { useFocusCluster, useFocusFailure, useFocusPlayhead, useFocusRef } from "@/lib/focus";
import { currentPlayhead } from "@/lib/playhead";
import { parseRef } from "@/lib/refs";

import type { PullTimelineData } from "./marks";
import { buildRefIndex, eventSelection, resolveSelection, type Selection } from "./selection";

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
  const index = useMemo(() => buildRefIndex(timeline, nameOf), [timeline, nameOf]);
  const parsed = ref ? parseRef(ref) : null;
  const ours = !!parsed && parsed.kind !== "plan" && parsed.report === code && parsed.fight === fight;

  // A mechanic's ref alone means its record at the playhead when the ref was set (a moment row puts the playhead
  // there first), so it is resolved once per ref, not again as the playhead moves.
  const fromTimeline = useMemo(
    () => (ours ? resolveSelection(index, ref, cluster, currentPlayhead(), failure) : null),
    [ours, index, ref, cluster, failure],
  );
  const asksEvidence = ours && !fromTimeline && parsed?.kind === "event";
  const evidence = useEvidence(asksEvidence ? ref : null);
  const fromEvidence = useMemo(
    () => (asksEvidence && evidence.data?.kind === "event" ? eventSelection(evidence.data.record) : null),
    [asksEvidence, evidence.data],
  );
  const selection = fromTimeline ?? fromEvidence;
  const waiting = asksEvidence && evidence.isPending;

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
  }, [key, selection, waiting, noTime, onJump]);

  return { selection, untimed: ours && !selection && !waiting };
}
