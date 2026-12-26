// apps/web/src/components/throughput/view-switch.tsx
//
// Throughput's three views, each a page of the tab: damage taken (the tab's own address), burn windows and tanks. Links,
// so a view can be opened in a new tab, copied and gone back from; a change of pull keeps the view. `ViewHead` sets the
// switch beside the sentence a view opens with, above it on a narrow window, and `ViewAnswer` is that sentence for the
// views that read their own route: a placeholder while it is worked out, the error with its way to try again.

"use client";

import { isApiError } from "@khadbot/api-client";
import type { ReactNode } from "react";

import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { ErrorState } from "@/components/shared/error-state";
import { SkeletonBlock } from "@/components/shared/skeletons";
import type { Sentence } from "@/components/summary/queries";
import { VIEW_SUBJECT, type ThroughputView } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import { Answer } from "./answer";

const VIEWS: ReadonlyArray<{ id: ThroughputView; label: string }> = [
  { id: "damage", label: "Damage taken" },
  { id: "burns", label: "Burn windows" },
  { id: "tanks", label: "Tanks" },
];

function ViewSwitch({ view }: { view: ThroughputView }) {
  const { code, fight } = usePull();
  return (
    <nav aria-label="Throughput views" className="inline-flex shrink-0 gap-0.5 self-start rounded-sm border border-line bg-s2 p-0.5">
      {VIEWS.map((v) => (
        <TabLink
          key={v.id}
          code={code}
          fight={fight}
          tab="throughput"
          subject={VIEW_SUBJECT[v.id]}
          aria-current={v.id === view ? "page" : undefined}
          className={cn(
            "rounded-sm px-2.5 py-1 text-[13px] font-medium whitespace-nowrap no-underline",
            v.id === view ? "bg-s3 text-ink" : "text-mut hover:text-ink",
          )}
        >
          {v.label}
        </TabLink>
      ))}
    </nav>
  );
}

export function ViewHead({ view, children }: { view: ThroughputView; children: ReactNode }) {
  return (
    <div className="flex flex-col-reverse gap-3 md:flex-row md:items-start md:justify-between">
      <div className="min-w-0 md:flex-1">{children}</div>
      <ViewSwitch view={view} />
    </div>
  );
}

export function ViewAnswer({
  data,
  error,
  retry,
  testId,
  busy,
  failed,
}: {
  data: { answer: Sentence; detail: Sentence[] } | undefined;
  /** Why the route failed; null while it hasn't. */
  error: unknown;
  retry: () => void;
  testId: string;
  /** What is being worked out, for assistive tech. */
  busy: string;
  /** The error's title. */
  failed: string;
}) {
  if (data) {
    return (
      <div data-testid={testId}>
        <Answer answer={data.answer} detail={data.detail} />
      </div>
    );
  }
  if (!error) {
    return (
      <div role="status" aria-busy="true" aria-label={busy}>
        <SkeletonBlock height={62} />
      </div>
    );
  }
  return (
    <ErrorState
      tone="bad"
      where="Throughput"
      code={isApiError(error) ? error.code : "unexpected_error"}
      error={error as Error}
      title={failed}
      body="Nothing on the pull changed; try again."
      action={{ label: "Try again", onClick: retry }}
    />
  );
}
