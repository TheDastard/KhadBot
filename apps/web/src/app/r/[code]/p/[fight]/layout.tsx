// apps/web/src/app/r/[code]/p/[fight]/layout.tsx
//
// The pull's layout, addressed by WCL report code and fight ID: it stays mounted while the reader moves between the
// pull's tabs, and another pull mounts a new one. The query (`?ref=`, `?t=`, `?follow=`, `?full=1`) holds the pull's
// focus (lib/focus.ts). The route shell is pull-route.tsx.

import { Suspense, type ReactNode } from "react";

import { PullRoute, PullRouteSkeleton } from "./pull-route";

export default async function PullLayout({
  params,
  children,
}: {
  params: Promise<{ code: string; fight: string }>;
  children: ReactNode;
}) {
  const { code, fight } = await params;
  return (
    <Suspense fallback={<PullRouteSkeleton />}>
      <PullRoute code={decodeURIComponent(code)} fightParam={fight}>
        {children}
      </PullRoute>
    </Suspense>
  );
}
