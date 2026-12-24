// apps/web/src/components/pull/tab-link.tsx
//
// A name that opens its page on another tab of the pull on screen: a real link (it can be opened in a new tab or
// copied, with the playhead in it), whose plain click changes the page in place like the tabs do (tab-navigation.ts).
// Other props pass through, so it can be a tooltip's trigger.

"use client";

import Link from "next/link";
import type { ComponentProps } from "react";

import { useFocusCarried } from "@/lib/focus";
import { pullTabPath, type PullTabId } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import { freshenHref, openTab, tabHrefNow, withSearch } from "./tab-navigation";

export function TabLink({
  code,
  fight,
  tab,
  subject = null,
  className,
  onPointerDown,
  onFocus,
  ...rest
}: Omit<ComponentProps<typeof Link>, "href"> & {
  code: string;
  fight: number;
  tab: PullTabId;
  /** The mechanic, death or damage window whose page it is, on a tab that has them. */
  subject?: string | null;
}) {
  const carried = useFocusCarried();
  const path = pullTabPath(code, fight, tab, subject);
  const fresh = freshenHref(() => tabHrefNow(path));
  return (
    <Link
      {...rest}
      href={withSearch(path, carried)}
      prefetch={false}
      scroll={false}
      onPointerDown={(event) => {
        fresh.onPointerDown(event);
        onPointerDown?.(event);
      }}
      onFocus={(event) => {
        fresh.onFocus(event);
        onFocus?.(event);
      }}
      onNavigate={(event) => {
        event.preventDefault();
        openTab(tab, {}, subject);
      }}
      className={cn("text-info underline decoration-transparent underline-offset-2 hover:decoration-current", className)}
    />
  );
}
