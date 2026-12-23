// apps/web/src/components/pull/rail.tsx
//
// The pull rail: the report's pulls grouped under their encounter and difficulty, kills first, a divider, then wipes
// in pull order. Each row is a link to the pull on the tab the reader is on, and on the same subject when the tab's
// subjects mean the same on every pull (a mechanic; pages.tsx shows the list when the pull lacks it). It opens with no
// ref selected, so switching pulls never opens the detail window, and keeps the moment, `follow` and `full`
// (lib/pull-route.ts). The open pull has aria-current. A group header is the boss's 28 px thumbnail (a
// neutral square without one), framed by a 1 px line as the canvas draws it, and name. A row's second line says what
// ended the pull, as its story does (cause.ts), or that this isn't worked out.
//
// Open, the rail is 240 px. Collapsed (the toggle at its top, or "[", rail-state.ts) it is a 52 px strip that keeps
// every pull: its label, a check for a kill, and a 3 px fight % bar, each row's full description in its tooltip and
// accessible name, so the reader can still switch pulls without opening it. The pull page sets the column's width.
// In the Beside layout the pull page folds the rail to the strip with no toggle (`onToggle` null): a note under the
// toggle's place says why.

"use client";

import { CheckIcon, PanelLeftCloseIcon, PanelLeftOpenIcon } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback } from "react";

import { BossThumbnail, useBossArt } from "@/components/shared/boss-art";
import { FightPct, FightPctBar } from "@/components/shared/fight-pct";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useFocusCarried } from "@/lib/focus";
import { parsePullPath, PULL_TABS, pullTabPath } from "@/lib/pull-route";
import { fightPctDescription } from "@/lib/quality";
import { cn } from "@/lib/utils";

import { endedLine } from "./cause";
import { CoverageBadge } from "./coverage-badge";
import { splitKillsAndWipes } from "./logic";
import { useReportDetail, type ReportDetailData } from "./queries";
import { RAIL_SHORTCUT } from "./rail-state";
import { freshenHref, pullHrefNow, settlePlayhead, withSearch } from "./tab-navigation";

type Group = ReportDetailData["groups"][number];
type PullSummary = Group["pulls"][number];

const DIFFICULTY: Record<string, string> = { lfr: "LFR", normal: "Normal", heroic: "Heroic", mythic: "Mythic" };

export function difficultyLabel(group: Pick<Group, "difficulty" | "difficulty_name">): string {
  if (group.difficulty_name) return DIFFICULTY[group.difficulty_name] ?? group.difficulty_name;
  return group.difficulty === null ? "" : `Difficulty ${group.difficulty}`;
}

/** A collapsed row's tooltip and accessible name: "P7 · Wipe with 21.0% of the fight left · Malignance". */
export function compactRowLabel(
  pull: Pick<PullSummary, "label" | "boss_pct" | "outcome" | "duration_ms" | "cause" | "cause_state">,
): string {
  const kill = pull.outcome === "kill";
  const label = `${pull.label} · ${fightPctDescription(pull.boss_pct ?? 100, kill)}`;
  return kill ? label : `${label} · ${endedLine(pull).text}`;
}

interface RowProps {
  code: string;
  pull: PullSummary;
  current: boolean;
  /** The pull's page to open. */
  path: string;
  /** The query every row is drawn with (`useFocusCarried`). */
  carried: string;
  open: (href: string) => void;
}

function rowLinkProps({ pull, current, path, carried, open }: RowProps) {
  const hrefNow = () => pullHrefNow(path, pull.duration_ms);
  return {
    href: withSearch(path, carried),
    scroll: false,
    ...freshenHref(hrefNow),
    onNavigate: (event: { preventDefault: () => void }) => {
      event.preventDefault();
      settlePlayhead();
      open(hrefNow());
    },
    "aria-current": current ? ("page" as const) : undefined,
    "data-fight": pull.fight,
    // Closing the detail window on this pull's summary falls back to this row when its opener is gone.
    "data-ref": pull.ref,
  };
}

function Row(props: RowProps) {
  const { code, pull, current } = props;
  const kill = pull.outcome === "kill";
  const ended = endedLine(pull);
  return (
    <Link
      {...rowLinkProps(props)}
      className={cn(
        "grid min-h-11 grid-cols-[30px_minmax(0,1fr)_50px] items-center gap-x-2 gap-y-1 rounded-sm p-2 text-ink no-underline hover:bg-s2",
        current && "bg-s2 shadow-[inset_3px_0_0_var(--acc)]",
      )}
    >
      <span className="font-mono text-[13px] leading-none font-semibold text-mut">{pull.label}</span>
      <FightPctBar pct={pull.boss_pct ?? 100} kill={kill} height={8} decorative />
      <span className="text-right text-[13px]">
        <FightPct pct={pull.boss_pct ?? 100} kill={kill} />
      </span>
      <span className="col-span-2 col-start-2 flex items-center justify-between gap-1.5 text-xs leading-tight">
        <span
          data-ended={ended.state}
          title={ended.why}
          className={cn("min-w-0", current && ended.state === "known" ? "text-ink" : "text-mut")}
        >
          {ended.text}
        </span>
        {pull.coverage === "full" ? null : <CoverageBadge code={code} fight={pull.fight} coverage={pull.coverage} />}
      </span>
    </Link>
  );
}

function CompactRow(props: RowProps) {
  const { pull, current } = props;
  const kill = pull.outcome === "kill";
  const label = compactRowLabel(pull);
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Link
          {...rowLinkProps(props)}
          aria-label={label}
          className={cn(
            "flex w-10 flex-col items-center gap-1 rounded-sm px-0.5 pt-1.5 pb-1 no-underline hover:bg-s2",
            current && "bg-s2 shadow-[inset_3px_0_0_var(--acc)]",
          )}
        >
          <span
            className={cn(
              "inline-flex items-center gap-px font-mono text-xs leading-none font-semibold",
              current ? "text-ink" : kill ? "text-ok" : "text-mut",
            )}
          >
            {pull.label}
            {kill ? <CheckIcon aria-hidden className="size-2.5 shrink-0" strokeWidth={3} /> : null}
          </span>
          <FightPctBar pct={pull.boss_pct ?? 100} kill={kill} height={3} decorative className="w-[26px]" />
        </Link>
      </TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

function GroupHeader({ group, compact }: { group: Group; compact: boolean }) {
  const { thumbnailSrc } = useBossArt(group.encounter_id);
  const difficulty = difficultyLabel(group);
  if (compact) {
    const name = [group.encounter_name, difficulty].filter(Boolean).join(" · ");
    return (
      <div className="mb-1 flex justify-center border-t border-line pt-2.5" title={name}>
        <BossThumbnail src={thumbnailSrc} size={28} className="border border-line" />
        <span className="sr-only">{name}</span>
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2 border-b border-line px-2 pb-1.5">
      <BossThumbnail src={thumbnailSrc} size={28} className="border border-line" />
      <span className="min-w-0 flex-1 text-[13px] leading-tight font-semibold">{group.encounter_name}</span>
      <span className="text-xs text-mut">{difficulty}</span>
    </div>
  );
}

function RailToggle({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const Icon = collapsed ? PanelLeftOpenIcon : PanelLeftCloseIcon;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={!collapsed}
          aria-label={collapsed ? "Expand the pull list" : "Collapse the pull list"}
          aria-keyshortcuts={RAIL_SHORTCUT}
          data-testid="rail-toggle"
          className="inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-sm text-mut hover:bg-s3 hover:text-ink"
        >
          <Icon aria-hidden className="size-[18px]" />
        </button>
      </TooltipTrigger>
      <TooltipContent side="right">
        {collapsed ? "Expand pulls" : "Collapse pulls"}{" "}
        <kbd className="ml-1 rounded-sm border border-current/40 px-1 font-mono">{RAIL_SHORTCUT}</kbd>
      </TooltipContent>
    </Tooltip>
  );
}

export function PullRail({
  code,
  fight,
  collapsed,
  onToggle,
  heldNote = "Folded beside",
}: {
  code: string;
  fight: number;
  collapsed: boolean;
  /** Null while the rail is held folded (the Beside layout, a phone-wide window). */
  onToggle: (() => void) | null;
  /** Said in the toggle's place while it is held; null says nothing. */
  heldNote?: string | null;
}) {
  const detail = useReportDetail(code);
  const carried = useFocusCarried();
  const router = useRouter();
  const open = useCallback((href: string) => router.push(href, { scroll: false }), [router]);
  const address = parsePullPath(usePathname());
  const tab = PULL_TABS.find((t) => t.id === address?.tab);
  const subject = tab?.subject === "carries" ? (address?.subject ?? null) : null;
  const row = (p: PullSummary) => ({
    code,
    pull: p,
    current: p.fight === fight,
    path: pullTabPath(code, p.fight, tab?.id ?? "summary", subject),
    carried,
    open,
  });
  const RowFor = collapsed ? CompactRow : Row;
  return (
    <aside
      id="pull-list"
      aria-label="Pulls"
      data-collapsed={collapsed || undefined}
      className={cn(
        "flex min-w-0 flex-col overflow-hidden border-r border-line bg-s1 pb-5",
        collapsed ? "items-center gap-2 px-1.5 pt-3.5" : "gap-[18px] px-3 pt-3.5",
      )}
    >
      <div className={cn("flex items-center", collapsed ? "justify-center" : "justify-end")}>
        {onToggle ? (
          <RailToggle collapsed={collapsed} onToggle={onToggle} />
        ) : heldNote === null ? null : (
          <span className="px-0.5 text-center text-[10px] leading-tight text-mut" data-testid="rail-folded">
            {heldNote}
          </span>
        )}
      </div>
      {detail.isPending ? (
        Array.from({ length: 5 }, (_, i) => (
          <SkeletonBlock key={i} height={collapsed ? 28 : 44} width={collapsed ? 40 : "100%"} />
        ))
      ) : detail.isError ? (
        collapsed ? null : (
          <p className="m-0 px-2 text-[13px] text-mut">The report&apos;s pulls couldn&apos;t be listed.</p>
        )
      ) : (
        detail.data.groups.map((group) => {
          const { kills, wipes } = splitKillsAndWipes(group.pulls);
          return (
            <div
              key={`${group.encounter_id}-${group.difficulty}`}
              className={cn("flex flex-col", collapsed ? "items-center gap-0.5" : "gap-1")}
              data-group={group.encounter_id}
            >
              <GroupHeader group={group} compact={collapsed} />
              {kills.map((p) => (
                <RowFor key={p.fight} {...row(p)} />
              ))}
              {kills.length > 0 && wipes.length > 0 ? (
                <hr aria-hidden className={cn("my-1 border-0 border-t border-line", collapsed ? "w-6" : "mx-2")} />
              ) : null}
              {wipes.map((p) => (
                <RowFor key={p.fight} {...row(p)} />
              ))}
              {group.truncated ? (
                collapsed ? (
                  <span className="text-xs text-mut" title={`Showing ${group.pulls.length} of ${group.total} pulls.`}>
                    +{group.total - group.pulls.length}
                  </span>
                ) : (
                  <p className="m-0 px-2 text-xs text-mut">
                    Showing {group.pulls.length} of {group.total} pulls.
                  </p>
                )
              ) : null}
            </div>
          );
        })
      )}
    </aside>
  );
}
