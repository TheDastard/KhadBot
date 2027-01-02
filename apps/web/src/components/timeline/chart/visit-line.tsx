// apps/web/src/components/timeline/chart/visit-line.tsx
//
// The line above the chart while a link's preset is shown in place of the reader's own layout (visit.ts): what is
// shown and where the reader came from, that their layout is untouched, and the ways out. The line goes with the
// visit, so what it said last is read out, and focus moves to the presets, which show what is drawn now.

"use client";

import { useEffect, useRef, useState, type RefObject } from "react";

import { openTab } from "@/components/pull/tab-navigation";
import { Button } from "@/components/ui/button";
import { PULL_TABS } from "@/lib/pull-route";

import { PRESET_BY_ID } from "../channels";
import type { OpenVisit } from "./use-timeline-layout";

const LINK = "cursor-pointer text-info hover:underline";

export function VisitLine({ visit, controls }: { visit: OpenVisit | null; controls: RefObject<HTMLElement | null> }) {
  const [said, setSaid] = useState("");
  const ended = useRef(false);
  useEffect(() => {
    if (visit || !ended.current) return;
    ended.current = false;
    controls.current?.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus({ preventScroll: true });
  }, [visit, controls]);
  const end = (how: () => void, words: string) => () => {
    ended.current = true;
    setSaid(words);
    how();
  };
  const from = PULL_TABS.find((t) => t.id === visit?.from)?.label;
  return (
    <>
      {visit && (
        <div
          data-testid="timeline-visit"
          className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-sm border border-info/45 bg-infot px-3.5 py-2 text-[13px]"
        >
          <p role="status" className="m-0">
            <b className="font-semibold">
              Showing {PRESET_BY_ID[visit.preset].name}
              {from && `, from ${from}`}
              {visit.changed && ", with your changes"}.
            </b>{" "}
            Your own layout is untouched.
          </p>
          <button type="button" className={LINK} onClick={end(visit.leave, "Back to your own layout")}>
            Back to my layout
          </button>
          {from && (
            <button type="button" className={LINK} onClick={() => openTab(visit.from!)}>
              Back to {from}
            </button>
          )}
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="ml-auto"
            onClick={end(visit.keep, "Saved as your own layout")}
          >
            Keep this layout
          </Button>
        </div>
      )}
      <span role="status" className="sr-only">
        {visit ? "" : said}
      </span>
    </>
  );
}
