// apps/web/src/components/timeline/marker-tip.tsx
//
// What a marker's tooltip says (hover and keyboard focus). A cooldown's tooltip is the spell tooltip: the spell as an
// AbilityName (Wowhead's script adds the icon and its own spell tooltip when it has loaded; until then a neutral
// square and the name and spell ID), then this use: caster (and `→ recipient` for an external, a battle rez or Power
// Infusion), "use n of m", when it was cast and when its effect ended with how long it lasted ("end unknown" when the
// payload has no end), and which lane it is in; in a lane that says what its casts met, all of that too. A mechanic marker's tooltip is
// KhadBot's card for the mechanic (icon, name, kind and severity, its description) above this occurrence; without a
// description it is the compact ink tooltip with the occurrence only. The occurrence is the time and phase, hits and
// failures, "Cluster n of m", the damage taken in the cluster and who failed in it, who died inside the cluster's
// window, and "Click to open"; a failure outside clusters says who it is charged to ("by <player>", or "on <target>"
// when the rule charges no one) instead. A cluster of a `per_cluster` mechanic adds where the charged player was at
// its first hit ("At the first hit: Beyond reach"), the payload's `blame_state` in the mechanic card's words. Who
// failed comes from the timeline payload; the damage from the mechanic's evidence record (useEvidence on the
// mechanic's ref): only the one shown tooltip asks, once per mechanic, cached, which also warms the click; until it
// arrives, or if it fails, that line is left out (and who failed, when the payload has nobody). The deaths are the
// timeline's own death markers.
//
// A dispel's tooltip is the compact ink one: the dispel spell, then "Aura on Player for n.n s, removed by Dispeller
// (Spell) · m:ss" (no "for" without an application).
//
// A damage window, a death or a burn window with availability lines (ready and not used, held, spent before) gets the
// light card too: the window's span (first hit to last), phase and coverage (with any late raid defensive), then each
// list grouped by spell, at most four spells a list and "and n more" (the detail window lists every item). `prompt`
// items go last,
// under "To check", each asked as a question in muted text (shared/availability.tsx); they are never counted with
// the findings. A burn window's card says its stakes; offensives held through an optimal window are questions too,
// muted under "To check". A window or death with nothing to list keeps the compact ink tooltip.
//
// Player names take their class colour only on the light card (cooldowns, described mechanics, availability). The
// compact ink tooltip (deaths, windows, mechanics without a description) inverts the theme, and the class colours,
// tuned for the page's background, fall under 4.5:1 on it in both themes, so names there stay in the tooltip's text
// colour.

"use client";

import { AbilityName, IconFallback } from "@/components/shared/ability-name";
import {
  AskMark,
  KNOWN_BY_TEXT,
  ReadyMark,
  STAKES_TEXT,
  STAKES_WHY,
  bySpell,
  exactSpent,
  heldIsFinding,
  promptSpent,
  secondsBefore,
} from "@/components/shared/availability";
import { BLAME_STATE, MechanicIcon, type MechanicFacts } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { StatusBadge } from "@/components/shared/status-badge";
import { useWowheadReady } from "@/components/shared/wowhead";
import { useEvidence } from "@/components/pull/queries";
import { formatClockTenths, formatNumber } from "@/lib/format";

import {
  dispelText,
  looseText,
  type BurnMark,
  type CooldownMark,
  type DeathMark,
  type Marker,
  type MechanicMark,
  type PlayerReady,
  type Spent,
  type WindowMark,
} from "./markers";

/**
 * What a marker's tooltip may add from outside the marker: the mechanic's facts, the marker's phase and the
 * timeline's deaths (for who died inside a mechanic cluster).
 */
export interface MarkerContext {
  mechanic?: MechanicFacts;
  phase?: string | null;
  deaths?: readonly DeathMark[];
  /** A cooldown spell's name by ID (for a window's late raid defensives). */
  spellName?: (id: number) => string;
}

/** Whether a marker's tooltip is the light card rather than the compact ink one. */
export function tipIsCard(m: Marker, mechanic?: MechanicFacts): boolean {
  switch (m.lane) {
    case "cooldown":
    case "burn":
      return true;
    case "mechanic":
      return mechanicCard(mechanic);
    case "window":
      return m.readyUnused.length > 0 || m.spentBefore.length > 0;
    case "death":
      return m.personalsReady.length > 0;
    case "dispel":
    case "hold":
    case "hit":
      return false;
  }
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
      {m.loose ? (
        <span data-loose-line>
          Failure {looseText(m.loose) || "charged to no one"} · outside its clusters
        </span>
      ) : (
        <span>
          {m.hits} hit{m.hits === 1 ? "" : "s"} ·{" "}
          {m.failures === 0 ? "no failures" : `${m.failures} failure${m.failures === 1 ? "" : "s"}`}
        </span>
      )}
    </>
  );
}

/**
 * This cluster beyond the marker's own counts: its place among the mechanic's clusters, the damage taken and who
 * failed (from the mechanic's evidence, once it has arrived), where the charged player was at the first hit (from
 * the marker), who died in its window, and how to open it.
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
  const row = m.loose
    ? undefined
    : (record?.cluster_rows.find((c) => c.t_ms === m.tMs) ?? record?.cluster_rows.find((c) => c.cluster === m.clusterN));
  const died = m.loose ? [] : deathsInCluster(m, deaths);
  // Who failed: the payload's names, at once; the evidence's while a payload has none.
  const failed = m.loose ? [] : m.failedPlayers.length ? m.failedPlayers : (row?.failed_players ?? []);
  return (
    <>
      {m.loose ? null : (
        <span data-cluster-line>
          Cluster {m.clusterN} of {m.clusterOf}
          {row ? ` · ${formatNumber(row.damage)} damage taken` : ""}
        </span>
      )}
      {failed.length ? (
        <span data-failed-line>
          Failed:{" "}
          {failed.map((p, i) => (
            <span key={p}>
              {i > 0 ? ", " : ""}
              {code ? <PlayerName name={p} code={code} /> : p}
            </span>
          ))}
        </span>
      ) : null}
      {m.blameState ? <span data-blame-line>At the first hit: {BLAME_STATE[m.blameState].label}</span> : null}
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

/** Most spells a tooltip list names before "and n more". */
const TIP_SPELLS = 4;

/** A list's heading: its mark, its words and its count. */
function TipHeading({ mark, children }: { mark?: React.ReactNode; children: React.ReactNode }) {
  return <span className="flex items-center gap-1.5 text-mut">{mark}{children}</span>;
}

function More({ groups }: { groups: number }) {
  return groups > TIP_SPELLS ? <span className="text-mut">and {groups - TIP_SPELLS} more</span> : null;
}

/** "Darkness · Hugedonut, Dean" lines, one per spell. */
function ReadyLines({ items, code }: { items: readonly PlayerReady[]; code?: string }) {
  const groups = bySpell(items);
  return (
    <>
      {groups.slice(0, TIP_SPELLS).map(([spell, xs]) => (
        <span key={spell}>
          {spell} ·{" "}
          {xs.map((x, i) => (
            <span key={x.player}>
              {i ? ", " : ""}
              <PlayerName name={x.player} code={code} />
            </span>
          ))}
        </span>
      ))}
      <More groups={groups.length} />
    </>
  );
}

/** The spent-before lists: the proven ones, then the questions under "To check". */
function SpentLines({ items, what, code }: { items: readonly Spent[]; what: string; code?: string }) {
  const exact = bySpell(exactSpent(items));
  const prompt = bySpell(promptSpent(items));
  return (
    <>
      {exact.length ? (
        <span className="flex flex-col gap-0.5 border-t border-line pt-1.5" data-tip-section="spent-before">
          <TipHeading>On cooldown from a cast before · {exactSpent(items).length}</TipHeading>
          {exact.slice(0, TIP_SPELLS).map(([spell, xs]) => (
            <span key={spell}>
              {spell} ·{" "}
              {xs.map((x, i) => (
                <span key={x.cast_ref}>
                  {i ? ", " : ""}
                  <PlayerName name={x.player} code={code} /> <span className="text-mut">{secondsBefore(x.before_ms)}</span>
                </span>
              ))}
            </span>
          ))}
          <More groups={exact.length} />
        </span>
      ) : null}
      {prompt.length ? (
        <span className="flex flex-col gap-0.5 border-t border-line pt-1.5 text-mut" data-tip-section="to-check">
          <TipHeading mark={<AskMark />}>To check · {promptSpent(items).length}</TipHeading>
          {prompt.slice(0, TIP_SPELLS).map(([spell, xs]) => (
            <span key={spell}>
              Was {spell} back {what}?{" "}
              {xs.map((x, i) => (
                <span key={x.cast_ref}>
                  {i ? "; " : ""}
                  <PlayerName name={x.player} code={code} /> cast it {secondsBefore(x.before_ms)}
                </span>
              ))}
            </span>
          ))}
          <More groups={prompt.length} />
        </span>
      ) : null}
    </>
  );
}

function WindowCard({ m, code, context }: { m: WindowMark; code?: string; context?: MarkerContext }) {
  const name = context?.spellName ?? ((id: number) => `Spell ${id}`);
  return (
    <div className="flex flex-col gap-[7px] text-[13px]" data-window-tip={m.id}>
      <span className="flex items-center gap-1.5 font-semibold">
        <IconFallback size={16} />
        {m.name} {m.occurrence}
      </span>
      <span className="flex flex-col gap-0.5 text-xs">
        <span className="font-mono">
          {formatClockTenths(m.tMs)}
          {m.endMs > m.tMs ? ` – ${formatClockTenths(m.endMs)}` : ""}
          {context?.phase ? ` · ${context.phase}` : ""}
        </span>
        <span className="flex flex-wrap items-center gap-1.5">
          <StatusBadge status={m.covered ? "covered" : "missed"} />
          {m.defensiveActive.length
            ? `Active: ${m.defensiveActive.map(name).join(", ")}`
            : "No raid defensive active"}
        </span>
        {m.late.map((l) => (
          <span key={l.spellId}>
            {name(l.spellId)} came {(l.lateMs / 1000).toFixed(1)} s after its first hit
          </span>
        ))}
      </span>
      {m.readyUnused.length ? (
        <span className="flex flex-col gap-0.5 border-t border-line pt-1.5 text-xs" data-tip-section="ready-unused">
          <TipHeading mark={<ReadyMark />}>Ready, not used · {m.readyUnused.length}</TipHeading>
          <ReadyLines items={m.readyUnused} code={code} />
        </span>
      ) : null}
      <span className="flex flex-col gap-[7px] text-xs">
        <SpentLines items={m.spentBefore} what="for it" code={code} />
      </span>
      <span className="text-xs text-mut">Click to open</span>
    </div>
  );
}

function DeathCard({ m, code }: { m: DeathMark; code?: string }) {
  return (
    <div className="flex flex-col gap-[7px] text-[13px]" data-death-tip={m.id}>
      <span className="font-semibold">
        Death {m.n} · <PlayerName name={m.player} code={code} />
      </span>
      <span className="text-xs">
        <span className="font-mono">{formatClockTenths(m.tMs)}</span> · {m.afterCutoff ? "after cutoff" : "before cutoff"}
      </span>
      <span className="flex flex-col gap-0.5 border-t border-line pt-1.5 text-xs" data-tip-section="personals-ready">
        <TipHeading mark={<ReadyMark />}>
          {m.personalsReady.length === 1 ? "Personal ready, not used" : `Personals ready, not used · ${m.personalsReady.length}`}
        </TipHeading>
        {m.personalsReady.map((r) => (
          <span key={r.spell_id}>
            {r.spell_name} <span className="text-mut">· {KNOWN_BY_TEXT[r.known_by]}</span>
          </span>
        ))}
      </span>
      <span className="text-xs text-mut">Enter opens the death moment</span>
    </div>
  );
}

function BurnCard({ m, code, context }: { m: BurnMark; code?: string; context?: MarkerContext }) {
  return (
    <div className="flex flex-col gap-[7px] text-[13px]" data-burn-tip={m.id}>
      <span className="font-semibold">
        {m.name} {m.occurrence}
      </span>
      <span className="flex flex-col gap-0.5 text-xs">
        <span className="font-mono">
          {formatClockTenths(m.tMs)} – {formatClockTenths(m.endMs)} · {((m.endMs - m.tMs) / 1000).toFixed(1)} s
          {context?.phase ? ` · ${context.phase}` : ""}
        </span>
        <span data-tip-stakes={m.stakes}>
          {STAKES_TEXT[m.stakes]} window: <span className="text-mut">{STAKES_WHY[m.stakes]}</span>
        </span>
        <span>
          {m.used.length} offensive cooldown{m.used.length === 1 ? "" : "s"} used in it
        </span>
      </span>
      {m.held.length && heldIsFinding(m.stakes) ? (
        <span className="flex flex-col gap-0.5 border-t border-line pt-1.5 text-xs" data-tip-section="held">
          <TipHeading mark={<ReadyMark />}>Held, ready the whole window · {m.held.length}</TipHeading>
          <ReadyLines items={m.held} code={code} />
        </span>
      ) : m.held.length ? (
        <span className="flex flex-col gap-0.5 border-t border-line pt-1.5 text-xs text-mut" data-tip-section="held-to-check">
          <TipHeading mark={<AskMark />}>To check: held, ready the whole window · {m.held.length}</TipHeading>
          <ReadyLines items={m.held} code={code} />
        </span>
      ) : (
        <span className="border-t border-line pt-1.5 text-xs">No offensive held through it</span>
      )}
      <span className="flex flex-col gap-[7px] text-xs">
        <SpentLines items={m.spentBefore} what="when it opened" code={code} />
      </span>
      <span className="text-xs text-mut">Click to open</span>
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
  buff: "Offensive cooldown on another player",
  raid: "Raid defensive",
  healer: "Healer's raid cooldown",
  external: "External defensive",
  rez: "Battle resurrection",
  offensive: "Offensive cooldown",
  personal: "Personal defensive",
  utility: "Utility cooldown",
};

export function MarkerTip({ marker: m, code, context }: { marker: Marker; code?: string; context?: MarkerContext }) {
  switch (m.lane) {
    case "death":
      if (m.personalsReady.length) return <DeathCard m={m} code={code} />;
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
            <span className="text-mut">
              {GROUP_TEXT[m.group === "healer" && m.casterRole !== "healer" ? "raid" : m.group]}
            </span>
          </span>
          {m.note?.more.length ? (
            <span className="flex flex-col gap-0.5 border-t border-line pt-1.5 text-xs" data-tip-section="met">
              {m.note.more.map((line) => (
                <span key={line}>{line}</span>
              ))}
            </span>
          ) : null}
        </div>
      );
    }
    case "burn":
      return <BurnCard m={m} code={code} context={context} />;
    case "hold":
      return (
        <div className="flex flex-col gap-0.5">
          <b className="font-semibold">
            {m.player} held {m.npc}
          </b>
          <span>
            {formatClockTenths(m.tMs)} – {formatClockTenths(m.endMs)} · {m.swings} swing{m.swings === 1 ? "" : "s"}
          </span>
          <span className="opacity-75">Began with {m.start === "taunt" ? "a taunt" : "a swing at them"}</span>
        </div>
      );
    case "hit":
      return (
        <div className="flex flex-col gap-0.5">
          <b className="font-semibold">
            {m.name} · {m.player}
          </b>
          <span>
            {formatClockTenths(m.tMs)} · {m.stacks} stack{m.stacks === 1 ? "" : "s"}
            {m.past ? " · past the limit" : ""}
          </span>
          <span className="opacity-75">{m.up.length ? `Up: ${m.up.join(", ")}` : "No defensive was up"}</span>
        </div>
      );
    case "dispel":
      return (
        <div className="flex flex-col gap-0.5">
          <b className="font-semibold">Dispel · {m.spell}</b>
          <span>{dispelText(m)}</span>
        </div>
      );
    case "window":
      if (tipIsCard(m)) return <WindowCard m={m} code={code} context={context} />;
      return (
        <div className="flex flex-col gap-0.5">
          <b className="font-semibold">
            {m.name} {m.occurrence}
          </b>
          <span>
            {formatClockTenths(m.tMs)}
            {m.endMs > m.tMs ? ` – ${formatClockTenths(m.endMs)}` : ""} · {m.covered ? "Covered" : "Missed"}
          </span>
        </div>
      );
  }
}
