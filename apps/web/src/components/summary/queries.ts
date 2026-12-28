// apps/web/src/components/summary/queries.ts
//
// What the Summary alone reads: the pull's story, its health per second, and its boss's mechanics over the night. The
// story is asked for beside the overview (`usePullStoryEarly`, in the route's shell), so the page's first sentence
// doesn't wait for the overview to draw a page first.

"use client";

import { unwrap, type ApiGet } from "@khadbot/api-client";
import { queryOptions, useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";
import { queryKeys } from "@/lib/queries";

type StoryBody = ApiGet<"/v1/reports/{code}/pulls/{fight}/story">;
/** The story. Fields with a default are optional in the contract, but the API always sends them. */
export type StoryData = StoryBody & Required<Pick<StoryBody, "cause" | "detail" | "steps" | "after" | "changes">>;
export type StoryStep = StoryData["steps"][number];
export type Sentence = StoryData["verdict"];
export type StoryPart = Sentence["parts"][number];
export type HealthData = Extract<ApiGet<"/v1/reports/{code}/pulls/{fight}/health">, { kind: "raid" }>;
export type BossMechanicsData = ApiGet<"/v1/reports/{code}/encounters/{encounter_id}/{difficulty}/mechanics">;

const retry = (count: number, error: unknown) => {
  const status = (error as { status?: number } | null)?.status ?? 0;
  return count < 2 && !(status >= 400 && status < 500);
};

/** `GET .../story`: what ended the pull. The layout says when a pull's data is old (WEB-78), so tabs never ask again. */
export function pullStoryQuery(code: string, fight: number) {
  return queryOptions({
    queryKey: [...queryKeys.pull(code, fight), "story"] as const,
    queryFn: async () =>
      (await unwrap(
        api().GET("/v1/reports/{code}/pulls/{fight}/story", { params: { path: { code, fight } } }),
      )) as StoryData,
    staleTime: Infinity,
    retry,
  });
}

export function usePullStory(code: string, fight: number) {
  return useQuery(pullStoryQuery(code, fight));
}

/** Starts the story while the overview is still on its way, when the Summary is the page being opened. */
export function usePullStoryEarly(code: string, fight: number, wanted: boolean): void {
  const { staleTime: _never, ...story } = pullStoryQuery(code, fight);
  useQuery({ ...story, enabled: wanted, notifyOnChangeProps: [] });
}

/** `GET .../health`: the raid's average health and players alive, for each second. */
export function useRaidHealth(code: string, fight: number, enabled: boolean) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "health"],
    queryFn: async () => {
      const health = await unwrap(
        api().GET("/v1/reports/{code}/pulls/{fight}/health", { params: { path: { code, fight } } }),
      );
      return health.kind === "raid" ? health : null;
    },
    enabled,
    staleTime: Infinity,
    retry,
  });
}

/** `GET .../mechanics`: the boss's mechanics over the night's pulls. Null IDs, or a pull with no file, ask nothing. */
export function useBossMechanics(code: string, encounterId?: number, difficulty?: number | null, enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.report(code), "mechanics", encounterId, difficulty],
    queryFn: () =>
      unwrap(
        api().GET("/v1/reports/{code}/encounters/{encounter_id}/{difficulty}/mechanics", {
          params: { path: { code, encounter_id: encounterId as number, difficulty: difficulty as number } },
        }),
      ),
    enabled: enabled && encounterId !== undefined && typeof difficulty === "number",
    retry,
  });
}
