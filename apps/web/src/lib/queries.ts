// apps/web/src/lib/queries.ts
//
// TanStack Query keys and the hooks more than one area reads. A key starts with the route's resource and its path
// parameters, so `invalidateQueries({ queryKey: queryKeys.pull(code, fight) })` refreshes everything about a pull
// (the opening-a-pull flow does this when the digest is written, which swaps the pull page in without a reload).
// Area-specific queries live with their components and build their keys from these prefixes.

"use client";

import { unwrap, type ApiGet } from "@khadbot/api-client";
import { keepPreviousData, queryOptions, useQuery } from "@tanstack/react-query";

import { api, healthApi } from "./api";

export const queryKeys = {
  health: ["health"] as const,
  me: ["me"] as const,
  report: (code: string) => ["report", code] as const,
  pull: (code: string, fight: number) => ["report", code, "pull", fight] as const,
  digest: (code: string, fight: number) => ["report", code, "pull", fight, "digest"] as const,
  players: (code: string) => ["report", code, "players"] as const,
  encounterArt: ["art", "encounters"] as const,
  spellIcons: ["art", "spells"] as const,
};

/** `GET /v1/health`: what this server offers. Read once per visit; the capability gate waits for it. */
export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: () => unwrap(healthApi().GET("/v1/health")),
    staleTime: Infinity,
    retry: 1,
  });
}

/**
 * `GET /v1/reports/{code}/pulls/{fight}/timeline`: the timeline's markers, one request per pull, started beside the
 * digest by `usePullDigest`. Never stale to the components that read it: they come and go with the pull's tabs, and a
 * tab change must not ask again. `usePullDigest`, mounted for as long as the pull is open, decides when it is old.
 */
export function pullTimelineQuery(code: string, fight: number) {
  return queryOptions({
    queryKey: [...queryKeys.pull(code, fight), "timeline"] as const,
    queryFn: () =>
      unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/timeline", { params: { path: { code, fight } } })),
    staleTime: Infinity,
    retry: (count, error) => count < 2 && !isClientError(error),
  });
}

/** The pull timeline's markers, duration and phases (the timeline draws them; the mechanic panel's strip reads them). */
export function usePullTimeline(code: string, fight: number) {
  return useQuery(pullTimelineQuery(code, fight));
}

/**
 * `GET /v1/reports/{code}/pulls/{fight}/digest`: the pull page's main payload. A 404 (`pull_not_found`, or
 * `report_not_found` for a report this server holds nothing of) means the pull isn't loaded here; the pull route
 * shell shows its "not loaded" slot then. Not retried on a 4xx.
 *
 * Mount it once per open pull, in the route's layout. It also holds the pull's timeline: requested now rather than
 * once the digest has rendered a page (for a pull that isn't loaded it answers 404 like the digest, and opening the
 * pull refetches both), and kept in the cache on tabs that draw none of it. Opening a pull again once its data is
 * older than the default stale time refetches both; `invalidateQueries(queryKeys.pull(...))` does at once.
 *
 * `timelineAfter` starts the timeline once the digest is in, for a page whose first content is another request
 * (Summary's story): the API works a pull's answers out one at a time, and the timeline is the slowest.
 */
export function usePullDigest(code: string, fight: number, options: { full?: boolean; timelineAfter?: boolean } = {}) {
  const digest = useQuery({
    queryKey: [...queryKeys.digest(code, fight), { full: !!options.full }],
    queryFn: () =>
      unwrap(
        api().GET("/v1/reports/{code}/pulls/{fight}/digest", {
          params: { path: { code, fight }, query: options.full ? { full: true } : {} },
        }),
      ),
    retry: (count, error) => count < 2 && !isClientError(error),
    // "Include after the wipe" changes the key: keep the page on screen (the capped digest) while the full one loads,
    // rather than swapping the whole pull page for its skeleton.
    placeholderData: keepPreviousData,
  });
  const { staleTime: _never, ...timeline } = pullTimelineQuery(code, fight);
  useQuery({ ...timeline, enabled: !options.timelineAfter || digest.isSuccess, notifyOnChangeProps: [] });
  return digest;
}

/** `GET /v1/reports/{code}/players`: the report's players and their classes (PlayerName colours). */
export function usePlayers(code: string | undefined) {
  return useQuery({
    queryKey: queryKeys.players(code ?? ""),
    queryFn: () => unwrap(api().GET("/v1/reports/{code}/players", { params: { path: { code: code ?? "" } } })),
    enabled: !!code,
    staleTime: 5 * 60_000,
    retry: (count, error) => count < 2 && !isClientError(error),
  });
}

/**
 * `GET /v1/art/encounters`: every raid boss's portrait and thumbnail paths, fetched once and kept for the session
 * (the route is public and cacheable for an hour). Components read it through `useBossArt` (components/shared/
 * boss-art.tsx); a failed read leaves every image to its fallback, so it is not retried and never shown as an error.
 */
export function useEncounterArt() {
  return useQuery({
    queryKey: queryKeys.encounterArt,
    queryFn: () => unwrap(api().GET("/v1/art/encounters")),
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });
}

/**
 * `GET /v1/art/spells`: icon paths by spell ID (cooldown spells, dispel spells and mechanic icon abilities), fetched once and kept
 * for the session like the boss art listing; `useSpellIconUrls` (components/shared/boss-art.tsx) makes them absolute.
 * A spell missing from it (or a failed read) keeps its fallback, so it is not retried. `enabled` false skips the
 * request, for a screen that draws no spell icon.
 */
export function useSpellIcons(enabled = true) {
  return useQuery({
    queryKey: queryKeys.spellIcons,
    queryFn: () => unwrap(api().GET("/v1/art/spells")),
    enabled,
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });
}

function isClientError(error: unknown): boolean {
  const status = (error as { status?: number } | null)?.status ?? 0;
  return status >= 400 && status < 500;
}

/** The digest as the client reads it. */
export type PullDigestData = ApiGet<"/v1/reports/{code}/pulls/{fight}/digest">;
