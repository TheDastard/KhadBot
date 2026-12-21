// apps/web/src/components/replay/side-panel.tsx
//
// The panel beside the floor, with three tabs:
//   Moments  failures, deaths, findings and enemy casts in one list, with filters; a row selects its moment (the
//            playhead moves to it and its ref is selected), the row at or before the playhead is marked current
//            and the selected one pressed, and the selected moment's card sits under the list;
//   Raid     the players, each a button that follows them, with their health at the playhead or "Dead";
//   Layers   the drawing toggles (settings.ts), remembered in this browser.
// The tab is the panel's own state, never the URL's. Rows that depend on the playhead re-render at most four times a
// second (`usePlayhead(250)`).

"use client";

import { useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { classTextClass } from "@/lib/classes";
import { formatClock } from "@/lib/format";
import { usePlayhead } from "@/lib/playhead";
import { cn } from "@/lib/utils";

import { currentMoment, momentMatches, type Moment, type MomentFilter, type MomentKind } from "./marks";
import { LAYER_GROUPS, type LayerId, type Layers } from "./settings";
import { healthAt, playerAt, type Unit } from "./tracks";

type TabId = "moments" | "raid" | "layers";
const TABS: ReadonlyArray<{ id: TabId; label: string }> = [
  { id: "moments", label: "Moments" },
  { id: "raid", label: "Raid" },
  { id: "layers", label: "Layers" },
];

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
  filter: MomentFilter;
  onFilter: (filter: MomentFilter) => void;
  onMoment: (moment: Moment) => void;
  players: readonly Unit[];
  followKey: string | null;
  onFollow: (unit: Unit) => void;
  layers: Layers;
  onToggleLayer: (id: LayerId) => void;
  /** The selected moment's row (`?ref`), marked selected. */
  selectedMomentId?: string | null;
  /** The selected moment's card (moment-card.tsx), under the list. */
  momentCard?: ReactNode;
  /** Changes when a selection on the floor should bring the Moments tab forward. */
  showMoments?: number;
}

export function ReplaySidePanel(props: SidePanelProps) {
  const [tab, setTab] = useState<TabId>("moments");
  const [shown, setShown] = useState(props.showMoments);
  if (shown !== props.showMoments) {
    setShown(props.showMoments);
    setTab("moments");
  }
  const id = useId();
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const onTabKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = TABS.findIndex((t) => t.id === tab);
    const next = e.key === "ArrowRight" ? (i + 1) % TABS.length : e.key === "ArrowLeft" ? (i + TABS.length - 1) % TABS.length : -1;
    if (next < 0) return;
    e.preventDefault();
    e.stopPropagation();
    setTab(TABS[next]!.id);
    tabRefs.current[TABS[next]!.id]?.focus();
  };
  return (
    <div className="flex min-w-[300px] flex-[1_1_340px] flex-col bg-s1" data-testid="replay-side">
      <div role="tablist" aria-label="Replay panel" className="flex gap-4.5 border-b border-line px-4" onKeyDown={onTabKey}>
        {TABS.map((t) => (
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
        {tab === "raid" && <RaidTab {...props} />}
        {tab === "layers" && <LayersTab {...props} />}
      </div>
    </div>
  );
}

function MomentsTab({ moments, filter, onFilter, onMoment, selectedMomentId, momentCard }: SidePanelProps) {
  const playhead = usePlayhead(250) ?? 0;
  const shown = useMemo(() => moments.filter((m) => momentMatches(m, filter)), [moments, filter]);
  const current = currentMoment(shown, playhead);
  return (
    <>
      <div role="group" aria-label="Show moments" className="flex flex-wrap gap-1.5 px-3 pt-2.5">
        {FILTERS.map((f) => (
          <button
            key={f.id}
            type="button"
            aria-pressed={filter === f.id}
            onClick={() => onFilter(f.id)}
            className={cn(
              "rounded-sm border border-line px-2 py-1.5 text-xs",
              filter === f.id ? "bg-s3 text-ink" : "text-mut hover:text-ink",
            )}
          >
            {f.label} {moments.filter((m) => momentMatches(m, f.id)).length}
          </button>
        ))}
      </div>
      {shown.length === 0 ? (
        <p className="m-0 px-4 py-3 text-[13px] text-mut">Nothing of this kind on this pull.</p>
      ) : (
        <ul className="m-0 max-h-[360px] flex-1 list-none overflow-auto p-1.5" aria-label="Moments" data-testid="replay-moments">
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
      {momentCard}
    </>
  );
}

function RaidTab({ players, followKey, onFollow }: SidePanelProps) {
  const playhead = usePlayhead(250) ?? 0;
  return (
    <>
      <p className="m-0 px-3 pt-2.5 pb-1.5 text-xs text-mut">
        The raid at {formatClock(playhead)}. Pick a player to follow them.
      </p>
      <ul className="m-0 max-h-[400px] list-none overflow-auto p-1.5" aria-label="Players" data-testid="replay-roster">
        {players.map((u) => {
          const at = playerAt(u, playhead);
          const hp = healthAt(u, playhead);
          const dead = at?.dead ?? false;
          const on = followKey === u.key;
          return (
            <li key={u.key}>
              <button
                type="button"
                aria-pressed={on}
                onClick={() => onFollow(u)}
                className={cn(
                  "flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-[13px] hover:bg-s2",
                  on && "bg-s2 outline-2 -outline-offset-2 outline-acc",
                )}
              >
                <span className={cn("min-w-0 flex-1 truncate font-medium", classTextClass(u.className))}>{u.name}</span>
                <span className="font-mono text-xs text-mut">
                  {dead ? "Dead" : !at ? "Not seen yet" : hp === null ? "—" : `${Math.round(hp)}%`}
                </span>
                <span className="sr-only">{on ? ", followed" : ", follow"}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </>
  );
}

function LayersTab({ layers, onToggleLayer }: SidePanelProps) {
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
                <small className="block text-xs text-mut">{l.note}</small>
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
