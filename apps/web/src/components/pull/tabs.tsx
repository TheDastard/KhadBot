// apps/web/src/components/pull/tabs.tsx
//
// The pull's tabs, under its header: a nav of links, the open one with aria-current. A plain click changes the page
// in place (tab-navigation.ts); a modified or middle click, and the link's own menu, are the browser's. A tab can
// carry a number, "things worth a look" (never a total); none is drawn for zero or without one. At the row's right
// end is "Include after the wipe", on a pull that has a death cutoff. Where the row is too narrow for every tab it
// scrolls, and shows the open one.

"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";

import { useFocusActions, useFocusCarried, useFocusFull } from "@/lib/focus";
import { PULL_TABS, pullTabPath, type PullTabId } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import { AfterWipeSwitch } from "./after-wipe-switch";
import { freshenHref, openTab, tabHrefNow, withSearch } from "./tab-navigation";

/** The number on each tab that has one. */
export type TabNumbers = Partial<Record<PullTabId, number>>;

export function PullTabs({
  code,
  fight,
  current,
  numbers = {},
  hasCutoff = false,
}: {
  code: string;
  fight: number;
  current: PullTabId | null;
  numbers?: TabNumbers;
  /** Whether the pull has a death cutoff for the switch to lift (a kill has none). */
  hasCutoff?: boolean;
}) {
  const carried = useFocusCarried();
  const full = useFocusFull();
  const { setFull } = useFocusActions();
  const nav = useRef<HTMLElement>(null);
  // The numbers come after the tabs and widen them.
  const widened = Object.values(numbers).filter(Boolean).length;
  // After the paint, so reading the row's size never holds up the page the tab opens. The row alone scrolls.
  useEffect(() => {
    const row = nav.current;
    const open = row?.querySelector<HTMLElement>("[aria-current]");
    if (!row || !open || row.scrollWidth <= row.clientWidth) return;
    row.scrollLeft = open.offsetLeft - (row.clientWidth - open.offsetWidth) / 2;
  }, [current, widened]);
  return (
    <div className="flex flex-wrap items-stretch justify-between gap-x-4 border-b border-line px-4 md:px-7">
    {/* `relative`, so the numbers' words for screen readers scroll with their tabs and don't widen a narrow page. */}
    <nav ref={nav} aria-label="Pull pages" data-pull-tabs="" className="relative flex h-10 max-w-full items-stretch gap-1 overflow-x-auto overflow-y-hidden">
      {PULL_TABS.map((tab) => {
        const path = pullTabPath(code, fight, tab.id);
        const on = tab.id === current;
        return (
          <Link
            key={tab.id}
            href={withSearch(path, carried)}
            prefetch={false}
            scroll={false}
            {...freshenHref(() => tabHrefNow(path))}
            onNavigate={(event) => {
              event.preventDefault();
              openTab(tab.id);
            }}
            aria-current={on ? "page" : undefined}
            data-tab={tab.id}
            className={cn(
              "flex items-center gap-2 border-b-2 px-3 pt-0.5 text-sm font-medium no-underline",
              on ? "border-acc text-ink" : "border-transparent text-mut hover:text-ink",
            )}
          >
            {tab.label}
            {numbers[tab.id] ? (
              <>
                <span aria-hidden data-tab-number="" className="rounded-sm bg-s2 px-1.5 font-mono text-xs text-ink">
                  {numbers[tab.id]}
                </span>
                <span className="sr-only">, {numbers[tab.id]} to look at</span>
              </>
            ) : null}
          </Link>
        );
      })}
    </nav>
      {hasCutoff ? <AfterWipeSwitch checked={full} onChange={setFull} /> : null}
    </div>
  );
}
