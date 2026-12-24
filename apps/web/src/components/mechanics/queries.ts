// apps/web/src/components/mechanics/queries.ts
//
// What the Mechanics pages read: the pull's own mechanics (`GET .../mechanics`), which failures stand out in it
// already sorted by the API, and the report's players by ID. How a mechanic went over the night is the Summary's
// `useBossMechanics`.

"use client";

import { unwrap, type ApiGet } from "@khadbot/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { api } from "@/lib/api";
import { queryKeys, usePlayers } from "@/lib/queries";

export type PullMechanicsData = ApiGet<"/v1/reports/{code}/pulls/{fight}/mechanics">;
export type PullMechanic = PullMechanicsData["mechanics"][number];
export type MechanicTime = PullMechanic["occurrences"][number];
export type Reading = MechanicTime["players"][number];

const retry = (count: number, error: unknown) => {
  const status = (error as { status?: number } | null)?.status ?? 0;
  return count < 2 && !(status >= 400 && status < 500);
};

/** Kept while the pull is open, like its story: the layout says when a pull's data is old (WEB-78). */
export function usePullMechanics(code: string, fight: number, enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...queryKeys.pull(code, fight), "mechanics"],
    queryFn: () =>
      unwrap(api().GET("/v1/reports/{code}/pulls/{fight}/mechanics", { params: { path: { code, fight } } })),
    staleTime: Infinity,
    retry,
  });
}

/**
 * How long nothing of the pull has to be loading before its page counts as drawn: longer than one read starting
 * another, and short enough that the number is on its way before the reader uses the page.
 */
export const QUIET_MS = 200;

/** Whether the page open on the pull has loaded what it reads. Once true it stays so. */
function useLoaded(code: string, fight: number): boolean {
  const client = useQueryClient();
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    if (loaded) return;
    const queryKey = queryKeys.pull(code, fight);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = () => {
      if (client.isFetching({ queryKey }) > 0) {
        clearTimeout(timer);
        timer = undefined;
      } else {
        timer ??= setTimeout(() => setLoaded(true), QUIET_MS);
      }
    };
    look();
    const stop = client.getQueryCache().subscribe(look);
    return () => {
      stop();
      clearTimeout(timer);
    };
  }, [client, code, fight, loaded]);
  return loaded;
}

/**
 * How many mechanics are worth a look on the pull: the list's rows, for the tab's number. The number needs the whole
 * list, so on another tab (`open` false) it is asked for only after that tab's page has loaded.
 */
export function useMechanicsToLookAt(code: string, fight: number, open: boolean): number | undefined {
  const loaded = useLoaded(code, fight);
  return usePullMechanics(code, fight, open || loaded).data?.mechanics.filter((m) => m.group === "listed").length;
}

export interface KnownPlayer {
  name: string;
  playerClass: string | null;
}

/** The report's players by actor ID. */
export function usePlayersById(code: string): (id: number) => KnownPlayer {
  const players = usePlayers(code).data?.players;
  return useMemo(() => {
    const byId = new Map(players?.map((p) => [p.id, { name: p.name, playerClass: p.class_name ?? null }]));
    return (id) => byId.get(id) ?? { name: `Player ${id}`, playerClass: null };
  }, [players]);
}
