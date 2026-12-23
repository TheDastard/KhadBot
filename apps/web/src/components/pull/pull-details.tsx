// apps/web/src/components/pull/pull-details.tsx
//
// Pull details, the header's menu: the smaller facts (fight ID, boss health left, phase reached, coverage, where the
// analysis stops), the anomalies (one folded line per kind) and the damage no encounter-file entry claims.

"use client";

import type { ReactNode } from "react";

import { AbilityName } from "@/components/shared/ability-name";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useFocusFull } from "@/lib/focus";
import { formatClock, formatNumber, formatPct } from "@/lib/format";
import type { PullDigestData } from "@/lib/queries";

import { cutoffSentence, cutoffTail, describeAnomaly, foldAnomalies } from "./logic";
import type { Names } from "./names";
import { spellIdOf } from "./names";
import { Mono } from "./section-card";

const COVERAGE = {
  full: "Full",
  partial: "Partial: some damage is claimed by no encounter-file entry, listed below.",
  none: "None: no encounter file for this boss and difficulty, so its mechanics aren't checked.",
} as const;

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-mut">{label}</dt>
      <dd className="m-0">{children}</dd>
    </>
  );
}

export function PullDetails({
  fight,
  digest,
  names,
  total,
  before,
  open,
  onOpenChange,
  children,
}: {
  fight: number;
  digest: PullDigestData;
  names: Names;
  total: number;
  /** Deaths before the cutoff; null on a kill or without one. */
  before: number | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The trigger button. */
  children: ReactNode;
}) {
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>{children}</PopoverTrigger>
      <PopoverContent
        aria-label="Pull details"
        data-testid="pull-details"
        className="flex max-h-[calc(100vh-160px)] w-[440px] max-w-[calc(100vw-32px)] flex-col gap-4 overflow-y-auto p-4 text-[13px]"
      >
        <Facts fight={fight} digest={digest} names={names} total={total} before={before} />
        <Anomalies digest={digest} names={names} />
        <Unregistered digest={digest} />
      </PopoverContent>
    </Popover>
  );
}

function Facts({
  fight,
  digest,
  names,
  total,
  before,
}: {
  fight: number;
  digest: PullDigestData;
  names: Names;
  total: number;
  before: number | null;
}) {
  const full = useFocusFull();
  const kill = digest.outcome === "kill";
  return (
    <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
      <Fact label="Fight ID">
        <Mono>{fight}</Mono>
      </Fact>
      <Fact label="Length">{formatClock(digest.duration_ms)}</Fact>
      <Fact label="Fight % left">{digest.boss_pct === null ? "Unknown" : formatPct(digest.boss_pct)}</Fact>
      <Fact label="Boss health left">
        {digest.boss_hp_pct === null || digest.boss_hp_pct === undefined ? "Unknown" : formatPct(digest.boss_hp_pct)}
      </Fact>
      <Fact label="Phase reached">{names.phase(digest.phase_reached) ?? "Unknown"}</Fact>
      <Fact label="Coverage">{COVERAGE[digest.coverage]}</Fact>
      <Fact label="Analysis">
        <span data-testid="cutoff-note">
          {digest.cutoff_ms !== null && !kill
            ? `${cutoffSentence(before, digest.cutoff_ms)} ${cutoffTail(total, before, full)}`
            : "This pull has no death cutoff: every death is analysed."}
        </span>
      </Fact>
    </dl>
  );
}

function Heading({ children }: { children: ReactNode }) {
  return <h2 className="m-0 font-display text-sm font-semibold">{children}</h2>;
}

function Anomalies({ digest, names }: { digest: PullDigestData; names: Names }) {
  const groups = foldAnomalies(digest.anomalies);
  const spellNames: Record<number, string> = {};
  for (const c of [...digest.defensive_cooldowns, ...(digest.offensive_cooldowns ?? []), ...(digest.utility_cooldowns ?? [])]) {
    spellNames[c.spell_id] = c.spell_name;
  }
  const spellName = (arg: string) => {
    const id = Number(arg);
    if (!Number.isFinite(id)) return arg;
    const name = names.spell(id) !== `Spell ${id}` ? names.spell(id) : (spellNames[id] ?? `Spell ${id}`);
    return `${name} (${id})`;
  };
  return (
    <section data-testid="section-anomalies" className="flex flex-col gap-1">
      <Heading>Anomalies</Heading>
      {groups.length === 0 ? (
        <p className="m-0 text-mut">None: this pull&apos;s data looks complete.</p>
      ) : (
        groups.map((g) => {
          const text = describeAnomaly(g);
          return (
            <details key={g.kind} data-anomaly={g.kind}>
              <summary className="cursor-pointer">
                <b className="font-semibold">{text.title}</b> <Mono className="text-xs text-mut">{g.kind}</Mono>
              </summary>
              <p className="mt-1.5 mb-0 text-mut">
                {text.body}
                {text.spells ? ` ${g.args.map(spellName).join(", ")}.` : ""}
              </p>
            </details>
          );
        })
      )}
    </section>
  );
}

function Unregistered({ digest }: { digest: PullDigestData }) {
  return (
    <section data-testid="section-unregistered" className="flex flex-col gap-1">
      <Heading>Unregistered abilities</Heading>
      <span className="text-xs text-mut">Damage taken that no encounter-file entry claims</span>
      {digest.unregistered.length === 0 ? (
        <p className="m-0 text-mut">Nothing: every damage source on this pull is claimed.</p>
      ) : (
        digest.unregistered.map((u) => (
          <div key={u.ability_id} className="grid grid-cols-[minmax(0,1fr)_auto_52px] gap-2 border-t border-line py-1">
            <span>
              <AbilityName spellId={spellIdOf(u.ability_id)} name={u.name ?? "Unknown ability"} />{" "}
              <Mono className="text-[11px] text-mut">{u.ability_id}</Mono>
            </span>
            <span className="text-right">{formatNumber(u.damage)}</span>
            <span className="text-right text-mut">{formatPct(u.share_pct)}</span>
          </div>
        ))
      )}
    </section>
  );
}
