// apps/web/src/components/pull/tabs.tsx
//
// The pull's tabs, under its header: a nav of links, the open one with aria-current. A plain click changes the page
// in place (tab-navigation.ts); a modified or middle click, and the link's own menu, are the browser's.

"use client";

import Link from "next/link";

import { useFocusCarried } from "@/lib/focus";
import { PULL_TABS, pullTabPath, type PullTabId } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import { freshenHref, openTab, tabHrefNow, withSearch } from "./tab-navigation";

export function PullTabs({ code, fight, current }: { code: string; fight: number; current: PullTabId | null }) {
  const carried = useFocusCarried();
  return (
    <nav aria-label="Pull pages" data-pull-tabs="" className="-mx-7 flex h-10 items-stretch gap-1 border-b border-line px-7">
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
              "flex items-center border-b-2 px-3 pt-0.5 text-sm font-medium no-underline",
              on ? "border-acc text-ink" : "border-transparent text-mut hover:text-ink",
            )}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
