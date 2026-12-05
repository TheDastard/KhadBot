// apps/web/src/app/page.tsx
//
// The home page: Raids, the first screen for everyone, signed in or not.
//
// Slot: raids-page, filled by the Raids page (components/raids/: its "Raids" heading, the search and the results).
// It reads `features.report_lookup` itself: with lookup off it shows the "Not available on this server yet" notice.

"use client";

import { RaidsPage } from "@/components/raids";
import { PageColumn, TopBar } from "@/components/shared/top-bar";

export default function HomePage() {
  return (
    <>
      <TopBar />
      <PageColumn>
        <RaidsPage />
      </PageColumn>
    </>
  );
}
