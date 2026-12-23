// apps/web/src/components/panel/window-settings.ts
//
// How the detail window opens: the form an evidence chip opens it in, one setting in the code, and where the reader
// last moved the window, remembered in this browser (WEB-82, WEB-83). A time always opens the movable window; this is
// about records.
//
//   modal   the modal dialog, which "Pop out" turns into the movable window;
//   window  the movable window;
//   length  long records (a death, a mechanic, a damage or burn window) in the modal; short ones (a cooldown use, an
//           event, the pull's summary) and anything opened from a timeline marker in the movable window. The kind
//           decides, so the form never changes while a record loads.

import type { RefKind } from "@/lib/refs";

import { parseOffsets, type EdgeOffsets } from "./placement";
import type { WindowMode } from "./trail";

export type ChipOpens = "modal" | "window" | "length";

/** What an evidence chip opens. The one place to change it. */
export const CHIP_OPENS: ChipOpens = "modal";

const LONG_KINDS: ReadonlySet<RefKind> = new Set(["death", "mech", "win", "burn"]);

/** The form a closed window opens in for a record of `kind` (null for a ref of no known shape). */
export function formFor(setting: ChipOpens, kind: RefKind | null, fromMarker: boolean): WindowMode {
  if (setting === "window") return "inspector";
  if (setting === "modal" || kind === null) return "dialog";
  return fromMarker || !LONG_KINDS.has(kind) ? "inspector" : "dialog";
}

// ---------------------------------------------------------------------------
// The remembered place
// ---------------------------------------------------------------------------

export const PLACE_STORAGE_KEY = "khadbot.detail-window.v1";

/** Where the reader last moved the window; null when they never did, or when the browser keeps nothing. */
export function readPlace(): EdgeOffsets | null {
  try {
    return parseOffsets(window.localStorage.getItem(PLACE_STORAGE_KEY));
  } catch {
    return null;
  }
}

export function savePlace(place: EdgeOffsets): void {
  try {
    window.localStorage.setItem(PLACE_STORAGE_KEY, JSON.stringify(place));
  } catch {
    // Storage refused: the window opens at its usual place next time.
  }
}
