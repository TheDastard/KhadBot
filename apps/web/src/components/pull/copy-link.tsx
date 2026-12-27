// apps/web/src/components/pull/copy-link.tsx
//
// Copies the page's address, at the playhead: the address holds the pull, the page and the focus (lib/focus.ts).

"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

import { settlePlayhead } from "./tab-navigation";

export function CopyLinkButton() {
  const [result, setResult] = useState<"copied" | "failed" | null>(null);
  useEffect(() => {
    if (!result) return;
    const timer = window.setTimeout(() => setResult(null), 2000);
    return () => window.clearTimeout(timer);
  }, [result]);
  const copy = async () => {
    settlePlayhead();
    try {
      await navigator.clipboard.writeText(window.location.href);
      setResult("copied");
    } catch {
      setResult("failed");
    }
  };
  return (
    <span className="relative inline-flex">
      {/* The width holds through "Copied", so nothing beside it moves. */}
      <Button variant="outline" size="sm" className="min-w-[78px]" onClick={copy}>
        {result === "copied" ? "Copied" : result === "failed" ? "Not copied" : "Copy link"}
      </Button>
      <span role="status" className="sr-only">
        {result === "copied" ? "Link copied" : result === "failed" ? "The link could not be copied" : ""}
      </span>
    </span>
  );
}
