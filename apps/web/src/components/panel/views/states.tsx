// apps/web/src/components/panel/views/states.tsx
//
// What the window shows in place of a record: the evidence couldn't be loaded, or is still loading.

"use client";

import { SkeletonBlock } from "@/components/shared/skeletons";
import { Button } from "@/components/ui/button";

import { PanelLayout } from "../parts";

export function ErrorView({
  evidenceRef,
  code,
  message,
  unresolvable,
  onRetry,
}: {
  evidenceRef: string;
  code: string;
  message: string;
  unresolvable: boolean;
  onRetry?: () => void;
}) {
  return (
    <PanelLayout
      kind="error"
      title={unresolvable ? "This evidence can't be found" : "This evidence couldn't be loaded"}
      evidenceRef={evidenceRef}
    >
      <div role="alert" className="rounded-sm bg-badt px-2.5 py-2 text-[13px] text-ink">
        <b className="font-semibold text-bad">{code}</b> · {message}
      </div>
      {unresolvable ? (
        <p className="m-0 text-[13px]">The link may be mistyped, or come from data that has since changed.</p>
      ) : onRetry ? (
        <Button variant="secondary" size="sm" className="self-start" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </PanelLayout>
  );
}

export function LoadingView() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading the evidence" className="flex flex-col gap-2.5" data-panel-kind="loading">
      <span className="font-mono text-[11px] font-medium tracking-[0.06em] text-acc uppercase">loading</span>
      <SkeletonBlock width="60%" height={20} />
      <SkeletonBlock width="80%" height={12} />
      <SkeletonBlock height={12} />
      <SkeletonBlock width="90%" height={12} />
      <SkeletonBlock width="70%" height={12} />
    </div>
  );
}
