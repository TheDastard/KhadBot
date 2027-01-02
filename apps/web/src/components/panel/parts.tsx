// apps/web/src/components/panel/parts.tsx
//
// The pieces every panel view is built from. A view takes the record and what ViewProps adds (the ref, the pull and
// its names) and renders a PanelLayout (the kind label, a title and the full ref) around its rows, and nothing in a
// view knows its frame: the detail window (context-panel.tsx) is a modal dialog today, and the phone follow-up can put
// the same views in a bottom sheet. The frame owns Close. The views, one per evidence kind in views/, follow the
// canvas's "Context panel, every ref kind" artboard. A time that isn't part of a chip is a time link
// (`RecordTime`), which shows its moment on the replay. A spell that belongs to a mechanic stays an AbilityName with
// the mechanic's chip beside it (`AbilityWithMechanic`).

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import { TimeLink } from "@/components/shared/time-link";
import { spellIdOf, type Names } from "@/components/pull/names";
import { type EvidenceData } from "@/components/pull/queries";
import { MechanicChip } from "@/components/pull/ref-chip";
import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ReactNode } from "react";

import { useFrame } from "./frame";

export type EvidenceKindName = EvidenceData["kind"];
export type RecordOf<K extends EvidenceKindName> = Extract<EvidenceData, { kind: K }>["record"];

/** What every renderer receives besides its record. */
export interface ViewProps<K extends EvidenceKindName> {
  record: RecordOf<K>;
  evidenceRef: string;
  /** The report and fight the ref belongs to. */
  code: string;
  fight: number;
  names: Names;
}

/** A time of the record as a link to its moment; plain text in another pull's record, which has no replay here. */
export function RecordTime({
  tMs,
  evidenceRef,
  caption,
  text = formatClockTenths(tMs),
}: {
  tMs: number;
  evidenceRef: string | null;
  caption?: string;
  text?: string;
}) {
  const { ofThisPull } = useFrame();
  if (!ofThisPull) return <span className="font-mono">{text}</span>;
  return <TimeLink tMs={tMs} evidenceRef={evidenceRef} caption={caption} text={text} />;
}

export function Ability({ id, name }: { id: number | null | undefined; name: string | null | undefined }) {
  return name ? <AbilityName spellId={spellIdOf(id)} name={name} /> : <span>Unknown ability</span>;
}

export function MechChip({ code, fight, id, names }: { code: string; fight: number; id: string; names: Names }) {
  return <MechanicChip code={code} fight={fight} facts={names.mechanicFacts(id)} />;
}

/** A spell as a Wowhead link and, when it belongs to a mechanic, that mechanic's chip beside it. */
export function AbilityWithMechanic({
  id,
  name,
  mechanicId,
  code,
  fight,
  names,
}: {
  id: number | null | undefined;
  name: string | null | undefined;
  /** The mechanic the record names; otherwise the one the ability belongs to. */
  mechanicId?: string | null;
  code: string;
  fight: number;
  names: Names;
}) {
  const mech = mechanicId ?? names.mechanicOfAbility(spellIdOf(id));
  return (
    <span className="inline-flex flex-wrap items-center justify-end gap-x-2 gap-y-1">
      <Ability id={id} name={name} />
      {mech ? <MechChip code={code} fight={fight} id={mech} names={names} /> : null}
    </span>
  );
}

export function PanelLayout({
  kind,
  title,
  evidenceRef,
  children,
}: {
  /** The ref kind in small mono capitals: "death", "mech", "cd", "win", "burn", "event", "pull", "plan", "error", "loading". */
  kind: string;
  title?: ReactNode;
  /** The full ref, shown under the title. */
  evidenceRef?: string;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3" data-panel-kind={kind}>
      <div className="flex min-w-0 flex-col gap-1">
        <span className="font-mono text-[11px] leading-snug font-medium tracking-[0.06em] text-acc uppercase">{kind}</span>
        {title ? <h2 className="m-0 font-display text-[19px] leading-tight font-semibold">{title}</h2> : null}
      </div>
      {evidenceRef ? (
        <code className="font-mono text-[11px] leading-snug break-words text-mut [overflow-wrap:anywhere]">{evidenceRef}</code>
      ) : null}
      {children}
    </div>
  );
}

/** Label and value rows in a two-column list (value right-aligned). */
export function Rows({ children }: { children: ReactNode }) {
  return <dl className="m-0 grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1.5 text-[13px]">{children}</dl>;
}

export function Row({ label, children, strong }: { label: string; children: ReactNode; strong?: boolean }) {
  return (
    <>
      <dt className="text-mut">{label}</dt>
      <dd className={cn("m-0 text-right", strong && "font-semibold")}>{children}</dd>
    </>
  );
}

export function Tag({ children, tone = "plain" }: { children: ReactNode; tone?: "plain" | "bad" | "warn" }) {
  return (
    <span
      className={cn(
        "rounded-sm px-2 text-xs",
        tone === "plain" && "border border-line bg-s2",
        tone === "bad" && "bg-badt font-medium text-bad",
        tone === "warn" && "bg-warnt font-medium text-warn",
      )}
    >
      {children}
    </span>
  );
}

export function Muted({ children }: { children: ReactNode }) {
  return <span className="text-xs text-mut">{children}</span>;
}

/**
 * A titled list in a view: an optional mark before the title, the item count after it, a muted line saying what the
 * list holds, then its rows. Renders nothing when `count` is 0.
 */
export function ListSection({
  title,
  count,
  why,
  mark,
  name,
  children,
}: {
  title: string;
  count: number;
  why?: ReactNode;
  mark?: ReactNode;
  /** `data-section`, for tests and the e2e suite. */
  name: string;
  children: ReactNode;
}) {
  if (count === 0) return null;
  return (
    <section className="flex flex-col gap-1" data-section={name} aria-label={title}>
      <h3 className="m-0 flex items-center gap-1.5 font-sans text-[13px] font-semibold">
        {mark}
        {title}
        <span className="font-medium text-mut">{count}</span>
      </h3>
      {why ? <span className="text-xs text-mut">{why}</span> : null}
      <div className="flex flex-col">{children}</div>
    </section>
  );
}

/** One row of a ListSection: cells on a grid (`columns`, a grid-template-columns value), divided by a top rule. */
export function ListRow({ columns, muted, children }: { columns: string; muted?: boolean; children: ReactNode }) {
  return (
    <div
      className={cn("grid items-center gap-2 border-t border-line py-1 text-[13px]", muted && "items-start text-mut")}
      style={{ gridTemplateColumns: columns }}
    >
      {children}
    </div>
  );
}
