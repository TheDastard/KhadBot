// apps/web/src/components/replay/queries.ts
//
// The replay's reads, keyed under the pull's prefix (`queryKeys.pull`), so opening a pull that was loading refreshes
// them with the digest:
//   GET /v1/reports/{code}/pulls/{fight}/positions   the tracks, health and encounter debuffs (404
//                                                    `positions_unavailable` for a pull stored before positions)
//   GET /v1/art/arenas                               the arena backgrounds, once per session (`useArenaList`)

"use client";

import { isApiError, unwrap } from "@khadbot/api-client";
import { useQuery } from "@tanstack/react-query";

import { artUrl } from "@/components/shared/boss-art";
import { api, apiBase } from "@/lib/api";
import { queryKeys } from "@/lib/queries";

import type { ArenaList } from "./floor";
import type { PullPositionsData } from "./tracks";

function isClientError(error: unknown): boolean {
  const status = (error as { status?: number } | null)?.status ?? 0;
  return status >= 400 && status < 500;
}

/** The pull's positions. Not retried on a 4xx; kept for the session (the route revalidates by ETag). */
export function usePullPositions(code: string, fight: number) {
  return useQuery<PullPositionsData>({
    queryKey: [...queryKeys.pull(code, fight), "positions"],
    queryFn: () =>
      unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/positions", { params: { path: { code, fight } } })),
    staleTime: Infinity,
    retry: (count, error) => count < 2 && !isClientError(error),
  });
}

/** Whether an error is the route's "this pull was stored before positions". */
export function isPositionsUnavailable(error: unknown): boolean {
  return isApiError(error) && error.code === "positions_unavailable";
}

/** The listing with its image paths made absolute; a module function, so the selection is computed once per read. */
function absoluteArenas(list: ArenaList): ArenaList {
  const base = apiBase();
  return { ...list, arenas: list.arenas.map((a) => ({ ...a, url: artUrl(a.url, base) ?? a.url })) };
}

/**
 * The arena backgrounds (`GET /v1/art/arenas`), read once per session like the boss art listing, its image paths made
 * absolute on the API's origin. A failed read leaves every arena a plain grid, so it is not retried and never shown
 * as an error.
 */
export function useArenaList(): ArenaList | undefined {
  return useQuery({
    queryKey: ["art", "arenas"],
    queryFn: () => unwrap(api().GET("/v1/art/arenas")),
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
    select: absoluteArenas,
  }).data;
}
