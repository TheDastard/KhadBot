// apps/web/src/components/panel/views/plan.tsx
//
// A link to a raid-plan entry: it has no record yet, and the view says so.

"use client";

import { PanelLayout } from "../parts";

export function PlanView({ evidenceRef }: { evidenceRef: string }) {
  return (
    <PanelLayout kind="plan" title="Raid plans aren't available yet" evidenceRef={evidenceRef}>
      <p className="m-0 text-[13px]">
        This link points at a raid-plan entry. Comparing a plan with the pull arrives in a later release, so there&apos;s
        nothing to show yet.
      </p>
    </PanelLayout>
  );
}
