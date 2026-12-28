// apps/web/src/components/pull/pull-context.ts
//
// What the pull's frame gives every page inside it: the pull, its overview, its place in the report, the display names
// and whether deaths after the wipe are included. Never the time or the selection, which pages read from lib/focus.ts
// and lib/playhead.ts, so moving either re-renders no page.

"use client";

import { createContext, useContext } from "react";

import type { PullOverviewData } from "@/lib/queries";

import type { PullContext } from "./use-pull-context";

export interface PullValue extends Pick<PullContext, "group" | "summary" | "names"> {
  code: string;
  fight: number;
  overview: PullOverviewData;
  full: boolean;
}

const Context = createContext<PullValue | null>(null);

export const PullProvider = Context.Provider;

/** The open pull. Only inside the pull's frame (pull-frame.tsx). */
export function usePull(): PullValue {
  const value = useContext(Context);
  if (!value) throw new Error("usePull() is for the pull's pages, inside PullFrame");
  return value;
}
