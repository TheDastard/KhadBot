// apps/web/src/components/timeline/marker-tip.tsx
//
// What a marker's tooltip says (hover and keyboard focus). A cooldown's tooltip is the spell tooltip: the spell as an
// AbilityName (Wowhead's script adds the icon and its own spell tooltip when it has loaded; until then a neutral
// square and the name and spell ID), then this use: caster (and `→ recipient` for an external, a battle rez or Power
// Infusion), "use n of m", when it was cast and when its effect ended with how long it lasted ("end unknown" when the
// payload has no end), and which lane it is in. A mechanic marker's tooltip is
// KhadBot's card for the mechanic (icon, name, kind and severity, its description) above this occurrence; without a
// description it is the compact ink tooltip with the occurrence only. The occurrence is the time and phase, hits and
// failures, "Cluster n of m", the damage taken in the cluster and who failed in it, who died inside the cluster's
// window, and "Click to open". Damage and who failed come from the mechanic's evidence record (useEvidence on the
// mechanic's ref): only the one shown tooltip asks, once per mechanic, cached, which also warms the click; until it
// arrives, or if it fails, those two lines are left out. The deaths are the timeline's own death markers.
//
// Player names take their class colour only on the light card (cooldowns, described mechanics). The compact ink
// tooltip (deaths, windows, mechanics without a description) inverts the theme, and the class colours, tuned for the
// page's background, fall under 4.5:1 on it in both themes, so names there stay in the tooltip's text colour.

"use client";

import { AbilityName, IconFallback } from "@/components/shared/ability-name";
import { MechanicIcon, type MechanicFacts } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { useWowheadReady } from "@/components/shared/wowhead";
import { useEvidence } from "@/components/pull/queries";
import { formatClockTenths, formatNumber } from "@/lib/format";

import type { CooldownMark, DeathMark, Marker, MechanicMark } from "./markers";

/**
 * What a marker's tooltip may add from outside the marker: the mechanic's facts, the marker's phase and the
 * timeline's deaths (for who died inside a mechanic cluster).
 */
export interface MarkerContext {
  mechanic?: MechanicFacts;
  phase?: string | null;
  deaths?: readonly DeathMark[];
}

/** The deaths inside a mechanic cluster's window, `[tMs, endMs]`, in time order. */
export function deathsInCluster(m: MechanicMark, deaths: readonly DeathMark[] | undefined): DeathMark[] {
  return (deaths ?? []).filter((d) => d.tMs >= m.tMs && d.tMs <= m.endMs).sort((a, b) => a.tMs - b.tMs || a.n - b.n);
}

/** True when a mechanic marker gets the card (it has a description to show). */
export function mechanicCard(mechanic: MechanicFacts | undefined): mechanic is MechanicFacts {
  return !!mechanic?.description;
}

const KIND: Record<string, string> = {
  avoidable: "Avoidable",
  soak: "Soak",
  interrupt: "Interrupt",
  dispel: "Dispel",
  debuff: "Debuff",
  unavoidable: "Unavoidable",
};

function Occurrence({ m, phase }: { m: MechanicMark; phase?: string | null }) {
  return (
    <>
      <span className="font-mono">
        {formatClockTenths(m.tMs)}
        {m.endMs > m.tMs ? ` – ${formatClockTenths(m.endMs)}` : ""}
        {phase ? ` · ${phase}` : ""}
      </span>
      <span>
        {m.hits} hit{m.hits === 1 ? "" : "s"} ·{" "}
        {m.failures === 0 ? "no failures" : `${m.failures} failure${m.failures === 1 ? "" : "s"}`}
      </span>
    </>
  );
}

/**
 * This cluster beyond the marker's own counts: its place among the mechanic's clusters, the damage taken and who
 * failed (from the mechanic's evidence, once it has arrived), who died in its window, and how to open it.
 */
function ClusterDetail({
  m,
  code,
  deaths,
  muted,
}: {
  m: MechanicMark;
  /** The report, for class colours on player names; leave it out on the ink tooltip. */
  code?: string;
  deaths?: readonly DeathMark[];
  muted: string;
}) {
  const evidence = useEvidence(m.ref);
  const record = evidence.data?.kind === "mech" ? evidence.data.record : undefined;
  const row =
    record?.cluster_rows.find((c) => c.t_ms === m.tMs) ?? record?.cluster_rows.find((c) => c.cluster === m.clusterN);
  const died = deathsInCluster(m, deaths);
  return (
    <>
      <span data-cluster-line>
        Cluster {m.clusterN} of {m.clusterOf}
        {row ? ` · ${formatNumber(row.damage)} damage taken` : ""}
      </span>
      {row && row.failed_players.length ? (
        <span data-failed-line>
          Failed:{" "}
          {row.failed_players.map((p, i) => (
            <span key={p}>
              {i > 0 ? ", " : ""}
              {code ? <PlayerName name={p} code={code} /> : p}
            </span>
          ))}
        </span>
      ) : null}
      {died.length ? (
        <span data-died-line>Died: {died.map((d) => `${d.player} (death ${d.n})`).join(", ")}</span>
      ) : null}
      <span className={muted}>Click to open</span>
    </>
  );
}

const TAG = "rounded-sm border border-line bg-s2 px-2 text-xs";

function MechanicCard({
  m,
  mechanic,
  code,
  context,
}: {
  m: MechanicMark;
  mechanic: MechanicFacts;
  code?: string;
  context?: MarkerContext;
}) {
  return (
    <div className="flex flex-col gap-[7px] text-[13px]" data-mechanic-tip={mechanic.id}>
      <span className="flex items-center gap-1.5 font-semibold">
        <MechanicIcon facts={mechanic} />
        {mechanic.name}
      </span>
      {mechanic.kind || mechanic.severity ? (
        <span className="flex flex-wrap gap-1">
          {mechanic.kind ? <span className={TAG}>{KIND[mechanic.kind] ?? mechanic.kind}</span> : null}
          {mechanic.severity ? (
            <span className={mechanic.severity === "high" ? "rounded-sm bg-warnt px-2 text-xs font-medium text-warn" : TAG}>
              Severity {mechanic.severity}
            </span>
          ) : null}
        </span>
      ) : null}
      <span className="leading-snug">{mechanic.description}</span>
      <span className="flex flex-col gap-0.5 border-t border-line pt-[7px] text-xs">
        <Occurrence m={m} phase={context?.phase} />
        <ClusterDetail m={m} code={code} deaths={context?.deaths} muted="text-mut" />
      </span>
    </div>
  );
}

function SpellLine({ m }: { m: CooldownMark }) {
  const ready = useWowheadReady();
  if (ready) return <AbilityName spellId={m.spellId} name={m.spell} />;
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <IconFallback size={16} />
      <b className="font-semibold">{m.spell}</b>
      <span className="font-mono text-[11px] opacity-70">{m.spellId}</span>
    </span>
  );
}

/** A cast's time, and its end and duration when known: "0:27.0 – 0:37.0 · 10.0 s", or "0:27.0 · end unknown". */
export function castSpan(m: CooldownMark): string {
  if (!m.hasEnd) return `${formatClockTenths(m.tMs)} · end unknown`;
  return `${formatClockTenths(m.tMs)} – ${formatClockTenths(m.endMs)} · ${((m.endMs - m.tMs) / 1000).toFixed(1)} s`;
}

const GROUP_TEXT: Record<CooldownMark["group"], string> = {
  band: "Raid-wide offensive cooldown",
  raid: "Raid defensive",
  external: "External defensive",
  rez: "Battle resurrection",
  offensive: "Offensive cooldown",
  personal: "Personal defensive",
  utility: "Utility cooldown",
};

export function MarkerTip({ marker: m, code, context }: { marker: Marker; code?: string; context?: MarkerContext }) {
  switch (m.lane) {
    case "death":
      return (
        <div className="flex flex-col gap-0.5">
          <b className="font-semibold">
            Death {m.n} · {m.player}
          </b>
          <span>
            {formatClockTenths(m.tMs)} · {m.afterCutoff ? "after cutoff" : "before cutoff"}
          </span>
          <span className="opacity-75">Enter opens the death moment</span>
        </div>
      );
    case "mechanic":
      if (mechanicCard(context?.mechanic))
        return <MechanicCard m={m} mechanic={context.mechanic} code={code} context={context} />;
      return (
        <div className="flex flex-col gap-0.5">
          <b className="font-semibold">{m.name}</b>
          <Occurrence m={m} phase={context?.phase} />
          <ClusterDetail m={m} deaths={context?.deaths} muted="opacity-75" />
        </div>
      );
    case "cooldown": {
      const name = (p: string) => (code ? <PlayerName name={p} code={code} /> : p);
      const on = m.recipient && m.recipient !== m.caster ? m.recipient : null;
      return (
        <div className="flex flex-col gap-2 text-[13px]">
          <SpellLine m={m} />
          <span className="flex flex-col gap-0.5 border-t border-line pt-1.5 text-xs">
            <span data-cast-line>
              {name(m.caster)}
              {on ? <> → {name(on)}</> : null} · use {m.useN}
              {m.useOf ? ` of ${m.useOf}` : ""}
            </span>
            <span className="font-mono" data-span-line>
              {castSpan(m)}
            </span>
            <span className="text-mut">{GROUP_TEXT[m.group]}</span>
          </span>
        </div>
      );
    }
    case "window":
      return (
        <div className="flex flex-col gap-0.5">
          <b className="font-semibold">
            {m.name} {m.occurrence}
          </b>
          <span>
            {formatClockTenths(m.tMs)} · {m.covered ? "Covered" : "Missed"}
          </span>
        </div>
      );
  }
}
