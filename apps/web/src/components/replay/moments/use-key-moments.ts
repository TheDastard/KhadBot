// apps/web/src/components/replay/moments/use-key-moments.ts
//
// Reads what the pull's key moments are made of (key-moments.ts): the story, the deaths and the mechanics, each from
// the cache its own page fills. They are asked for once the replay has its positions and timeline, so they never hold
// up the floor. One that can't be read is named, and the others still list theirs.

"use client";

import { useMemo } from "react";

import { usePullDeathVerdicts } from "@/components/deaths/queries";
import { usePullMechanics, type PullMechanicsData } from "@/components/mechanics/queries";
import { usePullStory, type StoryData } from "@/components/summary/queries";

import { keyMoments, type KeyMoments } from "./key-moments";
import type { PullTimelineData } from "./marks";

export interface KeyMomentsRead {
  keys: KeyMoments;
  story: StoryData | undefined;
  mechanics: PullMechanicsData | undefined;
  loading: boolean;
  missing: string[];
}

export function useKeyMoments(code: string, fight: number, timeline: PullTimelineData): KeyMomentsRead {
  const story = usePullStory(code, fight);
  const deaths = usePullDeathVerdicts(code, fight);
  const mechanics = usePullMechanics(code, fight);
  const keys = useMemo(
    () => keyMoments({ timeline, story: story.data, deaths: deaths.data, mechanics: mechanics.data }),
    [timeline, story.data, deaths.data, mechanics.data],
  );
  const missing = useMemo(
    () => [
      ...(story.isError ? ["the pull's story"] : []),
      ...(deaths.isError ? ["its deaths"] : []),
      ...(mechanics.isError ? ["its mechanics"] : []),
    ],
    [story.isError, deaths.isError, mechanics.isError],
  );
  return {
    keys,
    story: story.data,
    mechanics: mechanics.data,
    loading: story.isPending || deaths.isPending || mechanics.isPending,
    missing,
  };
}
