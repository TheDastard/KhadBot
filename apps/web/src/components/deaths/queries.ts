// apps/web/src/components/deaths/queries.ts
//
// What the Deaths pages read: the pull's deaths with their verdicts, and for one death the player's health and the
// events on them in the seconds before it. The layout says when a pull's data is old (WEB-78), so nothing here goes
// stale by itself.

"use client";

import { unwrap, type ApiGet } from "@khadbot/api-client";
import { useQuery } from "@tanstack/react-query";

import { asEventRows, type EventRow } from "@/components/events/event-rows";
import { api } from "@/lib/api";
import { queryKeys } from "@/lib/queries";

export type DeathsData = ApiGet<"/v1/reports/{code}/pulls/{fight}/deaths">;
export type DeathData = DeathsData["deaths"][number];
export type HealthReadingsData = Extract<ApiGet<"/v1/reports/{code}/pulls/{fight}/health">, { kind: "readings" }>;

const retry = (count: number, error: unknown) => {
  const status = (error as { status?: number } | null)?.status ?? 0;
  return count < 2 && !(status >= 400 && status < 500);
};

/** `GET .../deaths`: every death of the pull, judged and worded. */
export function usePullDeathVerdicts(code: string, fight: number) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "deaths"],
    queryFn: () => unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/deaths", { params: { path: { code, fight } } })),
    staleTime: Infinity,
    retry,
  });
}

/** `GET .../health` for one player: every reading in the window. */
export function usePlayerHealth(code: string, fight: number, actorId: number, fromMs: number, toMs: number) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "health", actorId, fromMs, toMs],
    queryFn: async () => {
      const health = await unwrap(
        api().GET("/v1/reports/{code}/pulls/{fight}/health", {
          params: { path: { code, fight }, query: { t_from_ms: fromMs, t_to_ms: toMs, actor: String(actorId) } },
        }),
      );
      return health.kind === "readings" ? health : null;
    },
    staleTime: Infinity,
    retry,
  });
}

interface EventFilter {
  actor?: string;
  target?: string;
  ability_id?: number;
  types?: string[];
}

/** Every row of a window: the route caps an answer at 200 rows, so a full one is asked for again in halves. */
async function allEvents(code: string, fight: number, fromMs: number, toMs: number, filter: EventFilter): Promise<EventRow[]> {
  const page = await unwrap(
    api().GET("/v1/reports/{code}/pulls/{fight}/events", {
      params: { path: { code, fight }, query: { t_from_ms: fromMs, t_to_ms: toMs, ...filter } },
    }),
  );
  if (!page.truncated || toMs - fromMs < 2) return asEventRows(page.rows);
  const middle = Math.floor((fromMs + toMs) / 2);
  const halves = await Promise.all([
    allEvents(code, fight, fromMs, middle, filter),
    allEvents(code, fight, middle + 1, toMs, filter),
  ]);
  return halves.flat();
}

/** What happened to a player in the window, and what they cast in it, in log order. */
export function useDeathEvents(code: string, fight: number, actorId: number, fromMs: number, toMs: number) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "death-events", actorId, fromMs, toMs],
    queryFn: async () => {
      const actor = String(actorId);
      const [on, cast] = await Promise.all([
        allEvents(code, fight, fromMs, toMs, { target: actor }),
        allEvents(code, fight, fromMs, toMs, { actor, types: ["cast"] }),
      ]);
      const rows = new Map([...on, ...cast].map((row) => [row.seq, row]));
      return [...rows.values()].sort((a, b) => a.seq - b.seq);
    },
    staleTime: Infinity,
    retry,
  });
}

/** Everyone an ability hit between two moments; null ability asks nothing. */
export function useHitByAbility(code: string, fight: number, abilityId: number | null, fromMs: number, toMs: number) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "hit-by", abilityId, fromMs, toMs],
    queryFn: () => allEvents(code, fight, fromMs, toMs, { ability_id: abilityId!, types: ["damage"] }),
    enabled: abilityId !== null,
    staleTime: Infinity,
    retry,
  });
}
