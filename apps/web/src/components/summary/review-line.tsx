// apps/web/src/components/summary/review-line.tsx
//
// The pull's review: its checked findings when there are some, else one quiet line, with a way to ask for one when
// this reader can. The header's review control (components/review/) keeps the estimate, the progress and what went
// wrong; both follow the same review.

"use client";

import { FindingsSection } from "@/components/pull/sections-more";
import type { FindingsData } from "@/components/pull/queries";
import { useReview } from "@/components/review/use-review";
import { useFeature } from "@/lib/capabilities";

function Ask({ code, fight }: { code: string; fight: number }) {
  const { view, start } = useReview(code, fight);
  if (view.kind === "running") return <>A review is running. Its findings will show here.</>;
  if (view.kind === "cached") return <>Reviewed: no findings.</>;
  return (
    <>
      No review yet.
      {view.kind === "ready" ? (
        <button type="button" onClick={start} className="ml-2 cursor-pointer text-info hover:underline">
          Review this pull for a deeper answer
        </button>
      ) : null}
    </>
  );
}

export function ReviewLine({
  code,
  fight,
  findings,
  loading,
  failed,
}: {
  code: string;
  fight: number;
  findings: FindingsData | undefined;
  loading: boolean;
  failed: boolean;
}) {
  const offered = useFeature("reviews");
  if (findings?.findings.some((f) => f.findings.length > 0)) return <FindingsSection findings={findings} />;
  return (
    <p data-testid="section-findings" className="m-0 rounded-sm border border-line px-4 py-2.5 text-[13px] text-mut">
      {loading ? "Looking for a review…" : failed ? "Whether this pull has a review couldn't be read." : offered ? <Ask code={code} fight={fight} /> : "No review yet."}
    </p>
  );
}
