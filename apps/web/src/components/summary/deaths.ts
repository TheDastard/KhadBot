// apps/web/src/components/summary/deaths.ts
//
// Every death of the pull, with those after the wipe: the timeline's list, or the digest's (which leaves those out)
// until it is there.

"use client";

import { usePull } from "@/components/pull/pull-context";
import { usePullTimeline } from "@/lib/queries";

export interface PullDeath {
  ref: string;
  name: string;
  t_ms: number;
  after_cutoff: boolean;
}

export function usePullDeaths(): readonly PullDeath[] {
  const { code, fight, digest } = usePull();
  return usePullTimeline(code, fight).data?.deaths ?? digest.deaths;
}
