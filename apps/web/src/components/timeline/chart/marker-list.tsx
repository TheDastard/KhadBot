// apps/web/src/components/timeline/chart/marker-list.tsx
//
// The chart's markers as a list ("Markers as a list"), in the order the arrow keys follow across every drawn row,
// then every cast the chart doesn't draw: casts of channels turned off, offensives and personals while folded, and
// casts a lane's four rows can't hold at this zoom. Its rows are rendered only while it is open.

"use client";

import { memo, useMemo, useState } from "react";

import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";

import { foldedDeaths, hiddenMarkers } from "../marker-links";
import { orderMarkers, type Marker, type TimelineModel } from "../markers";
import { ACTIVE, SELECTED, useMarkerFlags, type MarkerUiStore } from "../marker-store";

export const MarkerList = memo(function MarkerList({
  ordered,
  model,
  store,
}: {
  ordered: Marker[];
  model: TimelineModel;
  store: MarkerUiStore;
}) {
  const [open, setOpen] = useState(false);
  const hidden = useMemo(
    () => (open ? orderMarkers<Marker>([...hiddenMarkers(model, ordered), ...foldedDeaths(model)]) : []),
    [open, model, ordered],
  );
  return (
    <details className="text-[13px]" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer font-medium text-info">Markers as a list (same order the arrow keys follow)</summary>
      {open && (
        <>
          <ol className="m-0 mt-2 grid list-none grid-cols-2 gap-x-6 gap-y-0.5 p-0">
            {ordered.map((m) => (
              <MarkerListItem key={m.id} m={m} store={store} />
            ))}
          </ol>
          {hidden.length > 0 && (
            <>
              <h3 className="mt-3 mb-1 text-[13px] font-medium">{"Not drawn on the chart (casts past a lane's rows, a folded wipe's deaths)"}</h3>
              <ol className="m-0 grid list-none grid-cols-2 gap-x-6 gap-y-0.5 p-0" data-testid="hidden-casts">
                {hidden.map((m) => (
                  <MarkerListItem key={m.id} m={m} store={store} />
                ))}
              </ol>
            </>
          )}
        </>
      )}
    </details>
  );
});

const MarkerListItem = memo(function MarkerListItem({ m, store }: { m: Marker; store: MarkerUiStore }) {
  const flags = useMarkerFlags(store, m);
  const selected = !!(flags & SELECTED);
  return (
    <li
      aria-current={selected ? "true" : undefined}
      className={cn(
        "grid grid-cols-[56px_minmax(0,1fr)] gap-2 rounded-sm px-1.5 py-0.5",
        selected && "bg-acct",
        flags & ACTIVE && "outline-2 -outline-offset-2 outline-info",
      )}
    >
      <span className="font-mono text-mut">{formatClockTenths(m.tMs)}</span>
      <span>
        {m.listText}
        {selected && <span className="text-mut"> (selected)</span>}
      </span>
    </li>
  );
});
