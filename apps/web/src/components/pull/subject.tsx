// apps/web/src/components/pull/subject.tsx
//
// A page about one subject of a tab (a mechanic, a death) on a pull that may not have it. Changing pull in the rail
// keeps the subject, so when the new pull lacks it the tab's list stands in, under a line that says so. The address
// keeps the subject: the next pull that has it shows it again.

"use client";

import type { ReactNode } from "react";

import { Notice } from "@/components/shared/notice";

export function SubjectPage({
  found,
  missing,
  list,
}: {
  /** The subject's page, or null when this pull has no such subject. */
  found: ReactNode | null;
  /** The line shown instead ("Malignance didn't happen on this pull."). */
  missing: string;
  /** The tab's list. */
  list: ReactNode;
}) {
  if (found !== null) return found;
  return (
    <>
      <Notice boxed tone="info">
        {missing}
      </Notice>
      {list}
    </>
  );
}
