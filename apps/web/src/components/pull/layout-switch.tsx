// apps/web/src/components/pull/layout-switch.tsx
//
// The Stacked / Beside switch at the top of the Replay page: which layout the replay and the timeline take (components/replay/
// layout-state.ts), remembered in this browser, never in the URL. The pressed button is the layout drawn. Below
// about 1280 px of window Beside can't fit, so it is disabled and the page stays Stacked; the reader's choice is kept
// and comes back when the window widens.

"use client";

import { BESIDE_MIN_WIDTH, useLayoutPreference, useWideEnoughForBeside, type ReplayLayoutId } from "@/components/replay/layout-state";
import { cn } from "@/lib/utils";

const OPTIONS: ReadonlyArray<{ id: ReplayLayoutId; label: string }> = [
  { id: "stacked", label: "Stacked" },
  { id: "beside", label: "Beside" },
];

export function LayoutSwitch() {
  const { preference, setLayout } = useLayoutPreference();
  const wide = useWideEnoughForBeside();
  const drawn = preference.layout === "beside" && !wide ? "stacked" : preference.layout;
  return (
    <span className="inline-flex items-center gap-2" data-testid="layout-switch">
      <span id="layout-switch-label" className="text-xs text-mut">
        Layout
      </span>
      <span
        role="group"
        aria-labelledby="layout-switch-label"
        className="inline-flex gap-0.5 rounded-sm border border-line bg-s2 p-0.5"
      >
        {OPTIONS.map((o) => {
          const off = o.id === "beside" && !wide;
          return (
            <button
              key={o.id}
              type="button"
              aria-pressed={drawn === o.id}
              disabled={off}
              title={off ? `Beside needs a window at least ${BESIDE_MIN_WIDTH} px wide` : undefined}
              onClick={() => setLayout(o.id)}
              className={cn(
                "rounded-sm px-2.5 py-1 text-xs font-medium",
                drawn === o.id ? "bg-s3 text-ink" : "text-mut hover:text-ink",
                off && "cursor-not-allowed hover:text-mut",
              )}
            >
              {o.label}
            </button>
          );
        })}
      </span>
      {preference.layout === "beside" && !wide && (
        <span className="text-xs text-mut" data-testid="layout-fallback">
          Stacked while the window is under {BESIDE_MIN_WIDTH} px
        </span>
      )}
    </span>
  );
}
