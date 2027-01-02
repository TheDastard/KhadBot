// apps/web/src/components/replay/side-panel.tsx
//
// The panel beside the floor, with three tabs:
//   Moments  opens on Key, the pull's key moments (key-list.tsx, passed in as `keyList`); the other filters show
//            failures, deaths, findings and enemy casts in one list. A row selects its moment (the playhead moves to
//            it and its ref is selected), the row at or before the playhead is marked current and the selected one
//            pressed. The selected moment's card is beside the floor (replay-view.tsx);
//   Raid     the raid frames (raid-frames.tsx, passed in as `raid`): each player's health, role and encounter
//            debuffs at the playhead, a click following them;
//   Layers   the drawing toggles (settings.ts), remembered in this browser.
// In the Beside layout (layout.tsx) the panel sits under the floor with the Raid frames and Layers tabs only, and the
// same Moments list is rendered under the timeline, into the layout's slot, with its heading and the card under it.
// The tab is the panel's own state, never the URL's. Rows that depend on the playhead re-render at most four times a
// second (`usePlayhead(250)`).

"use client";

import { memo, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { formatClock } from "@/lib/format";
import { usePlayhead } from "@/lib/playhead";
import { cn } from "@/lib/utils";

import { useReplayLayout } from "./layout";
import { currentMoment, momentMatches, type Moment, type MomentFilter, type MomentKind } from "./moments/marks";
import { LAYER_GROUPS, type LayerId, type Layers } from "./settings";
import { useLayerNotes } from "./use-scene";

type TabId = "moments" | "raid" | "layers";
const TABS: ReadonlyArray<{ id: TabId; label: string }> = [
  { id: "moments", label: "Moments" },
  { id: "raid", label: "Raid" },
  { id: "layers", label: "Layers" },
];
// Beside: the Moments list is under the timeline.
const BESIDE_TABS: ReadonlyArray<{ id: TabId; label: string }> = [
  { id: "raid", label: "Raid frames" },
  { id: "layers", label: "Layers" },
];

/** What the Moments list shows: the key moments, or every moment of a kind. */
export type PanelFilter = "key" | MomentFilter;

const FILTERS: ReadonlyArray<{ id: MomentFilter; label: string }> = [
  { id: "all", label: "All" },
  { id: "failures", label: "Failures" },
  { id: "deaths", label: "Deaths" },
  { id: "findings", label: "Findings" },
  { id: "casts", label: "Casts" },
];

export const KIND_LABEL: Record<MomentKind, string> = { failure: "Failure", death: "Death", finding: "Finding", cast: "Cast" };

const KIND_TAG: Record<MomentKind, string> = {
  failure: "bg-badt text-bad",
  death: "border border-line text-ink",
  finding: "bg-infot text-info",
  cast: "bg-warnt text-warn",
};

export interface SidePanelProps {
  moments: readonly Moment[];
  filter: PanelFilter;
  onFilter: (filter: PanelFilter) => void;
  /** The Key filter's list, and how many it has; null while they are read. */
  keyList: ReactNode;
  keyCount: number | null;
  onMoment: (moment: Moment) => void;
  /** The Raid tab's content: the raid frames. */
  raid: ReactNode;
  layers: Layers;
  onToggleLayer: (id: LayerId) => void;
  /** The selected moment's row (`?ref`), marked selected. */
  selectedMomentId?: string | null;
  /** The selected moment's card, under the list in Beside. */
  momentCard?: ReactNode;
  /** Changes when a selection on the floor should bring the Moments tab forward. */
  showMoments?: number;
}

/** Stacked: beside the floor, at its left where the selected moment's card has its own column (replay-view.tsx). */
const SIDE = "flex-[1_1_340px] @[1500px]/replay:order-first @[1500px]/replay:border-r @[1500px]/replay:border-line";
/** The list's height: short where the selected moment's card follows it beside the floor, so both are in view. */
export const LIST_HEIGHT = "max-h-[360px] @[900px]/replay:max-h-[240px] @[1500px]/replay:max-h-[430px]";

/** Memoized: the replay around it renders for things that change nothing here. */
export const ReplaySidePanel = memo(function ReplaySidePanel(props: SidePanelProps) {
  const { layout, momentsSlot } = useReplayLayout();
  const beside = layout === "beside";
  const tabs = beside ? BESIDE_TABS : TABS;
  const [chosen, setTab] = useState<TabId>("moments");
  // A selection on the floor brings Moments forward (in Beside it is always shown, under the timeline).
  const [shown, setShown] = useState(props.showMoments);
  if (shown !== props.showMoments) {
    setShown(props.showMoments);
    setTab("moments");
  }
  const tab = beside && chosen === "moments" ? "raid" : chosen;
  const id = useId();
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const onTabKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = tabs.findIndex((t) => t.id === tab);
    const next = e.key === "ArrowRight" ? (i + 1) % tabs.length : e.key === "ArrowLeft" ? (i + tabs.length - 1) % tabs.length : -1;
    if (next < 0) return;
    e.preventDefault();
    e.stopPropagation();
    setTab(tabs[next]!.id);
    tabRefs.current[tabs[next]!.id]?.focus();
  };
  return (
    <div
      className={cn("flex min-w-[300px] flex-col bg-s1", beside ? "basis-full border-t border-line" : SIDE)}
      data-testid="replay-side"
    >
      {beside && momentsSlot && createPortal(<MomentsSection {...props} />, momentsSlot)}
      <div role="tablist" aria-label="Replay panel" className="flex gap-4.5 border-b border-line px-4" onKeyDown={onTabKey}>
        {tabs.map((t) => (
          <button
            key={t.id}
            ref={(el) => {
              tabRefs.current[t.id] = el;
            }}
            type="button"
            role="tab"
            id={`${id}-tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`${id}-panel-${t.id}`}
            tabIndex={tab === t.id ? 0 : -1}
            onClick={() => setTab(t.id)}
            className={cn(
              "border-b-2 px-1 pt-3 pb-2.5 text-[13px] font-medium",
              tab === t.id ? "border-acc text-ink" : "border-transparent text-mut hover:text-ink",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${id}-panel-${tab}`} aria-labelledby={`${id}-tab-${tab}`} className="flex min-h-0 flex-1 flex-col">
        {tab === "moments" && <MomentsTab {...props} />}
        {tab === "raid" && props.raid}
        {tab === "layers" && <LayersTab {...props} />}
      </div>
    </div>
  );
});

function MomentsTab({ moments, filter, onFilter, keyList, keyCount, onMoment, selectedMomentId }: SidePanelProps) {
  const playhead = usePlayhead(250) ?? 0;
  const shown = useMemo(() => (filter === "key" ? [] : moments.filter((m) => momentMatches(m, filter))), [moments, filter]);
  const current = currentMoment(shown, playhead);
  const counts = useMemo(
    () => new Map(FILTERS.map((f) => [f.id, moments.filter((m) => momentMatches(m, f.id)).length])),
    [moments],
  );
  return (
    <>
      <div role="group" aria-label="Show moments" className="flex flex-wrap gap-1.5 px-3 pt-2.5">
        <FilterButton on={filter === "key"} onPress={() => onFilter("key")}>
          Key {keyCount}
        </FilterButton>
        {FILTERS.map((f) => (
          <FilterButton key={f.id} on={filter === f.id} onPress={() => onFilter(f.id)}>
            {f.label} {counts.get(f.id)}
          </FilterButton>
        ))}
      </div>
      {filter === "key" ? (
        keyList
      ) : shown.length === 0 ? (
        <p className="m-0 px-4 py-3 text-[13px] text-mut">Nothing of this kind on this pull.</p>
      ) : (
        <ul className={cn("m-0 flex-1 list-none overflow-auto p-1.5", LIST_HEIGHT)} aria-label="Moments" data-testid="replay-moments">
          {shown.map((m) => (
            <li key={m.id}>
              <button
                type="button"
                aria-current={current?.id === m.id ? "true" : undefined}
                aria-pressed={selectedMomentId === m.id}
                onClick={() => onMoment(m)}
                className={cn(
                  "grid w-full grid-cols-[48px_minmax(0,1fr)] gap-2.5 rounded-sm px-2.5 py-2 text-left text-[13px] hover:bg-s2",
                  current?.id === m.id && "bg-s2",
                  selectedMomentId === m.id && "bg-s2 shadow-[inset_3px_0_0_var(--acc)]",
                )}
              >
                <span className="pt-px font-mono text-xs text-mut">{formatClock(m.tMs)}</span>
                <span className="min-w-0">
                  <span className={cn("mr-1.5 rounded-sm px-1.5 py-px font-mono text-[11px]", KIND_TAG[m.kind])}>
                    {KIND_LABEL[m.kind]}
                  </span>
                  <span className="break-words">{m.title}</span>
                  <span className="block truncate text-xs text-mut">{m.sub}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function FilterButton({ on, onPress, children }: { on: boolean; onPress: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onPress}
      className={cn("rounded-sm border border-line px-2 py-1.5 text-xs", on ? "bg-s3 text-ink" : "text-mut hover:text-ink")}
    >
      {children}
    </button>
  );
}

/** Beside: the Moments list under the timeline, in its own card with a heading. */
function MomentsSection(props: SidePanelProps) {
  return (
    <section
      aria-labelledby="moments-heading"
      className="flex min-w-0 flex-col rounded-sm border border-line bg-s1 pb-1.5"
      data-testid="moments-beside"
    >
      <div className="flex flex-wrap items-baseline gap-2.5 px-3.5 pt-2.5">
        <h2 id="moments-heading" className="m-0 text-base leading-[1.3]">
          Moments
        </h2>
        <span className="text-xs text-mut">Previous and next moment step through these</span>
      </div>
      <MomentsTab {...props} />
      {props.momentCard ? <div className="mt-1.5 border-t border-line">{props.momentCard}</div> : null}
    </section>
  );
}

function LayersTab({ layers, onToggleLayer }: SidePanelProps) {
  const notes = useLayerNotes();
  return (
    <div className="px-4 pt-1 pb-3.5">
      {LAYER_GROUPS.map((g) => (
        <fieldset key={g.label} className="m-0 border-0 p-0">
          <legend className="mt-3 mb-1 font-mono text-[11px] tracking-[0.08em] text-mut uppercase">{g.label}</legend>
          {g.layers.map((l) => (
            <label key={l.id} className="flex cursor-pointer items-start gap-2.5 py-1.5 text-[13px]">
              <input
                type="checkbox"
                checked={layers[l.id]}
                onChange={() => onToggleLayer(l.id)}
                className="mt-0.5 accent-acc"
              />
              <span>
                {l.label}
                <small className="block text-xs text-mut">{notes[l.id] ?? l.note}</small>
              </span>
            </label>
          ))}
        </fieldset>
      ))}
      <p className="m-0 mt-3.5 text-xs text-mut">
        Remembered in this browser, like the timeline&apos;s channels. The time and the followed player go in the link;
        the speed and the layers don&apos;t.
      </p>
    </div>
  );
}
