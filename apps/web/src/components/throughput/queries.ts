// apps/web/src/components/throughput/queries.ts
//
// What Throughput alone reads: whether the pull's raid cooldowns met the damage that needed them, who was lowest
// just after a damage window hit, the pull's burn windows and who held its bosses. The first is asked for beside the overview (`usePullDamageTakenEarly`, in the route's
// shell), so the page's first sentence doesn't wait for a page.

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

export type BurnWindowsData = ApiGet<"/v1/reports/{code}/pulls/{fight}/burn-windows">;
export type BurnAnswer = BurnWindowsData["windows"][number];
export type BurnCooldown = BurnAnswer["used"][number];
export type TanksData = ApiGet<"/v1/reports/{code}/pulls/{fight}/tanks">;
export type TankMoment = TanksData["moments"][number];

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

export function usePullDamageTaken(code: string, fight: number, enabled = true) {
  return useQuery({ ...pullDamageTakenQuery(code, fight), enabled });
}

export type HealthLows = Extract<ApiGet<"/v1/reports/{code}/pulls/{fight}/health">, { kind: "lows" }>;

/** How long after a hit the lowest players are read, ms. */
const LOWS_MS = 1_000;

/** `GET .../health` over the second from `tMs`: each player's lowest in it. */
export function useWindowLows(code: string, fight: number, tMs: number) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "health", tMs, tMs + LOWS_MS],
    queryFn: async () => {
      const health = await unwrap(
        api().GET("/v1/reports/{code}/pulls/{fight}/health", {
          params: { path: { code, fight }, query: { t_from_ms: tMs, t_to_ms: tMs + LOWS_MS } },
        }),
      );
      return health.kind === "lows" ? health : null;
    },
    staleTime: Infinity,
    retry,
  });
}

/** Starts it while the overview is still on its way, when Throughput is the page being opened. */
export function usePullDamageTakenEarly(code: string, fight: number, wanted: boolean): void {
  const { staleTime: _never, ...query } = pullDamageTakenQuery(code, fight);
  useQuery({ ...query, enabled: wanted, notifyOnChangeProps: [] });
}

/** `GET .../burn-windows`. */
export function pullBurnWindowsQuery(code: string, fight: number) {
  return queryOptions({
    queryKey: [...queryKeys.pull(code, fight), "burn-windows"] as const,
    queryFn: () =>
      unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/burn-windows", { params: { path: { code, fight } } })),
    staleTime: Infinity,
    retry,
  });
}

export function usePullBurnWindows(code: string, fight: number, enabled = true) {
  return useQuery({ ...pullBurnWindowsQuery(code, fight), enabled });
}

/** `GET .../tanks`. */
export function usePullTanks(code: string, fight: number) {
  return useQuery({
    queryKey: [...queryKeys.pull(code, fight), "tanks"] as const,
    queryFn: () => unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/tanks", { params: { path: { code, fight } } })),
    staleTime: Infinity,
    retry,
  });
}
