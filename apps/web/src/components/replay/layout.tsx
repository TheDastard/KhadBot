// apps/web/src/components/replay/layout.tsx
//
// How the pull page places the replay beside the timeline. One layout exists: Stacked, the replay at the main column's
// full width above the channel timeline. A second (Beside: the replay and the timeline side by side) is designed but
// not built; it joins `ReplayLayoutId`, picks its own arrangement here, and the switch that chooses between them is
// remembered in this browser like the replay's layers, never in the URL. The pull page only ever renders
// `ReplayAndTimeline`, so adding a layout touches this file alone.

"use client";

import type { ReactNode } from "react";

export type ReplayLayoutId = "stacked";

export const DEFAULT_LAYOUT: ReplayLayoutId = "stacked";

export function ReplayAndTimeline({
  replay,
  timeline,
  layout = DEFAULT_LAYOUT,
}: {
  replay: ReactNode;
  timeline: ReactNode;
  layout?: ReplayLayoutId;
}) {
  return (
    <div data-replay-layout={layout} className="flex min-w-0 flex-col gap-4">
      {replay}
      {timeline}
    </div>
  );
}
