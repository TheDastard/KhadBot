// apps/web/src/components/throughput/fold.tsx
//
// Rows a page keeps out of the way, one press from view, under a line that says what they are. `startOpen` follows
// "Include after the wipe" until the reader presses the line themselves.

"use client";

import { ChevronRightIcon } from "lucide-react";
import { useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

export function Fold({ label, startOpen = false, children }: { label: ReactNode; startOpen?: boolean; children: ReactNode }) {
  const [pressed, setPressed] = useState<boolean | null>(null);
  const open = pressed ?? startOpen;
  return (
    <div className="border-t border-line pt-2">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setPressed(!open)}
        className="flex min-h-[26px] cursor-pointer items-center gap-2 rounded-sm text-left text-[13px] hover:text-info"
      >
        <ChevronRightIcon className={cn("size-3 shrink-0 text-mut", open && "rotate-90")} aria-hidden />
        <span>{label}</span>
      </button>
      {open ? children : null}
    </div>
  );
}
