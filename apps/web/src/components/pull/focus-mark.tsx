// apps/web/src/components/pull/focus-mark.tsx
//
// How every page marks the focus player's rows (focus-player.tsx): an accent bar at the left, and the same in words.
// No row is ever hidden for them.

/** The focus player's rows: an accent bar, clear of the selected row's tint. */
export const FOCUS_BAR = "shadow-[inset_3px_0_0_var(--acc)]";

/** The bar, in words, for a screen reader. */
export function FocusNote() {
  return <span className="sr-only"> (your focus player)</span>;
}
