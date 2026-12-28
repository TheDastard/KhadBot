// apps/web/src/components/summary/summary-skeleton.tsx
//
// The Summary's shape: the grid its cards stand in, and the placeholder shown while the overview, then the story, loads.
// Whoever shows it says what is loading (role="status"). Apart from the page so the route's own skeleton can show it
// without loading the page.

import { SkeletonBlock, SkeletonCard } from "@/components/shared/skeletons";

/** Two cards in a row, the left the wider; one above the other when the column is narrow. */
export const ROW = "grid grid-cols-[minmax(0,1fr)] items-stretch gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]";
export const CARDS_HEIGHT = 330;

/** The page's shape while the story, or the overview before it, loads. */
export function SummarySkeleton() {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <SkeletonBlock height={30} width="80%" />
        <SkeletonBlock height={18} width="45%" />
      </div>
      <div className={ROW}>
        <SkeletonCard height={CARDS_HEIGHT} />
        <SkeletonCard height={CARDS_HEIGHT} />
      </div>
      <div className={ROW}>
        <SkeletonCard height={200} />
        <SkeletonCard height={200} />
      </div>
    </div>
  );
}
