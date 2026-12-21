// apps/web/src/components/replay/lenses.ts
//
// Lenses: which players the floor keeps bright. A lens is a rule that, given what is selected and followed, names the
// players it is about; every other player is dimmed. It never hides or moves anyone, so the floor still shows the
// whole raid as recorded. Three lenses:
//
//   Everyone     nobody dimmed;
//   This moment  the players the selected moment involves (selection.ts's `involved`: the player hit, the player
//                charged, the dead), while its spots are drawn; nobody dimmed without one;
//   Followed     the followed player (`?follow`); nobody dimmed without one.
//
// A new lens is one more entry in `LENSES`: an ID, a label, a note for when it has nothing to show, and `keeps`, which
// returns the unit keys to keep bright (or null to dim nobody). The lens chosen is remembered in this browser with the
// layers (settings.ts), never in the URL. Pure, tested in lenses.test.ts.

import { spotsVisibleAt, type Selection } from "./selection";
import type { Unit } from "./tracks";

export type LensId = "everyone" | "moment" | "followed";

export interface LensContext {
  players: readonly Unit[];
  selection: Selection | null;
  followKey: string | null;
  /** The playhead, fight ms. */
  ms: number;
}

export interface Lens {
  id: LensId;
  label: string;
  /** Why nobody is dimmed when the lens has nothing to keep (shown beside the switch); null when it never does. */
  idleNote: string | null;
  /** The unit keys to keep bright, or null to dim nobody. */
  keeps: (ctx: LensContext) => ReadonlySet<string> | null;
}

export const LENSES: readonly Lens[] = [
  { id: "everyone", label: "Everyone", idleNote: null, keeps: () => null },
  {
    id: "moment",
    label: "This moment",
    idleNote: "Select a moment to dim everyone else",
    keeps: ({ players, selection, ms }) => {
      if (!selection || !spotsVisibleAt(selection, ms)) return null;
      const names = new Set(selection.involved);
      return new Set(players.filter((u) => names.has(u.name)).map((u) => u.key));
    },
  },
  {
    id: "followed",
    label: "Followed",
    idleNote: "Follow a player to dim everyone else",
    keeps: ({ followKey }) => (followKey ? new Set([followKey]) : null),
  },
];

export const DEFAULT_LENS: LensId = "everyone";

export function isLensId(value: unknown): value is LensId {
  return LENSES.some((l) => l.id === value);
}

export function lensById(id: LensId): Lens {
  return LENSES.find((l) => l.id === id) ?? LENSES[0]!;
}

/** The unit keys `lens` keeps bright at this context, or null when nobody is dimmed. */
export function lensKeeps(id: LensId, ctx: LensContext): ReadonlySet<string> | null {
  return lensById(id).keeps(ctx);
}

/** How opaque a dimmed player is drawn. */
export const DIMMED_ALPHA = 0.2;

/** A player's opacity factor under a lens: 1 when kept or nobody is dimmed, else `DIMMED_ALPHA`. */
export function lensAlpha(keeps: ReadonlySet<string> | null, unitKey: string): number {
  return !keeps || keeps.has(unitKey) ? 1 : DIMMED_ALPHA;
}
