// apps/web/src/components/throughput/queries.ts
//
// What Throughput alone reads: whether the pull's raid cooldowns met the damage that needed them. It is
// asked for beside the digest (`usePullDamageTakenEarly`, in the route's shell), so the page's first sentence doesn't wait for a page.

"use client";

import { unwrap, type ApiGet } from "@khadbot/api-client";
import { queryOptions, useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";
import { queryKeys } from "@/lib/queries";

export type DamageTakenData = ApiGet<"/v1/reports/{code}/pulls/{fight}/damage-taken">;
export type DamageWindow = DamageTakenData["windows"][number];
export type WindowCooldown = DamageWindow["up"][number];
export type BigHit = DamageTakenData["big_hits"][number];
export type RaidCast = DamageTakenData["casts"][number];

const retry = (count: number, error: unknown) => {
  const status = (error as { status?: number } | null)?.status ?? 0;
  return count < 2 && !(status >= 400 && status < 500);
};

/** `GET .../damage-taken`. The layout says when a pull's data is old (WEB-78), so tabs never ask again. */
export function pullDamageTakenQuery(code: string, fight: number) {
  return queryOptions({
    queryKey: [...queryKeys.pull(code, fight), "damage-taken"] as const,
    queryFn: () =>
      unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/damage-taken", { params: { path: { code, fight } } })),
    staleTime: Infinity,
    retry,
  });
}

export function usePullDamageTaken(code: string, fight: number) {
  return useQuery(pullDamageTakenQuery(code, fight));
}

/** Starts it while the digest is still on its way, when Throughput is the page being opened. */
export function usePullDamageTakenEarly(code: string, fight: number, wanted: boolean): void {
  const { staleTime: _never, ...query } = pullDamageTakenQuery(code, fight);
  useQuery({ ...query, enabled: wanted, notifyOnChangeProps: [] });
}
