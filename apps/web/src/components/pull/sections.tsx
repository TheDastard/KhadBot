// apps/web/src/components/pull/sections.tsx
//
// The main column's table sections, as the canvas's "Pull investigation" artboard draws them: Deaths, Mechanics,
// Damage windows and Cooldown uses. Each row ends in an evidence chip that opens its record in the context panel.
// Rows after the death cutoff are muted; the selected row has the accent tint; the focus player's rows have an accent
// bar at the left (focus-player.tsx), and no row is ever hidden for them. Mechanic names and `mech` chips carry
// KhadBot's description tooltip; a killing blow stays a Wowhead link, with its mechanic's chip beside it.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import { MechanicName } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { StatusBadge } from "@/components/shared/status-badge";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusName } from "./focus-player";
import { UnverifiedTag } from "./unverified-tag";
import { useIsFocusedRef } from "@/lib/focus";
import { formatNumber } from "@/lib/format";
import type { PullDigestData } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { allCooldownUses, deathNumber, topCharged } from "./logic";
import type { Names } from "./names";
import { spellIdOf } from "./names";
import { MechanicChip, RefChip } from "./ref-chip";
import { SectionCard, TableBox, Th } from "./section-card";

interface SectionProps {
  code: string;
  fight: number;
  digest: PullDigestData;
  names: Names;
}

/** The focus player's rows: an accent bar, clear of the selected row's tint. */
export const FOCUS_BAR = "shadow-[inset_3px_0_0_var(--acc)]";

/** The bar, in words, for a screen reader. */
export function FocusNote() {
  return <span className="sr-only"> (your focus player)</span>;
}

// ---------------------------------------------------------------------------
// Deaths
// ---------------------------------------------------------------------------

export function DeathsSection({
  code,
  fight,
  digest,
  names,
  total,
  before,
  full,
}: SectionProps & { total: number | null; before: number | null; full: boolean }) {
  const shown = digest.deaths.length;
  const note =
    total === null
      ? `${shown} shown`
      : full
        ? `${total}${before !== null ? ` · ${before} before the cutoff` : ""}`
        : shown < total
          ? `${shown} of ${total} · before the cutoff first`
          : `${total}`;
  return (
    <SectionCard title="Deaths" note={note} testId="section-deaths">
      <TableBox minWidth={560} label="Deaths">
        <thead>
          <tr>
            <Th>#</Th>
            <Th>Time</Th>
            <Th>Player</Th>
            <Th>Killed by</Th>
            <Th>Mechanics in the last 10 s</Th>
            <Th hidden>Evidence</Th>
          </tr>
        </thead>
        <tbody>
          {digest.deaths.map((d) => (
            <DeathRow key={d.ref} code={code} fight={fight} death={d} names={names} />
          ))}
        </tbody>
      </TableBox>
    </SectionCard>
  );
}

/** One death; only this row re-renders when the selection moves to or from it. */
function DeathRow({
  code,
  fight,
  death: d,
  names,
}: {
  code: string;
  fight: number;
  death: PullDigestData["deaths"][number];
  names: Names;
}) {
  const isSelected = useIsFocusedRef(d.ref);
  const focused = useFocusName(code) === d.name;
  const killedBy = names.mechanicOfAbility(spellIdOf(d.killing_ability_id));
  return (
    <tr
      data-after-cutoff={d.after_cutoff || undefined}
      data-focus-player={focused || undefined}
      aria-selected={isSelected || undefined}
      className={cn("border-t border-line align-top", d.after_cutoff && "text-mut", isSelected && "bg-acct")}
    >
      <td className={cn("px-2 py-1.5 font-mono text-mut", focused && FOCUS_BAR)}>{deathNumber(d.ref) ?? ""}</td>
      <td className="px-2 py-1.5">
        <TimeLink tMs={d.t_ms} evidenceRef={d.ref} />
      </td>
      <td className="px-2 py-1.5 font-medium">
        <PlayerName name={d.name} code={code} />
        {focused ? <FocusNote /> : null}
      </td>
      <td className="px-2 py-1.5">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {d.killing_ability_name ? (
            <AbilityName spellId={spellIdOf(d.killing_ability_id)} name={d.killing_ability_name} />
          ) : (
            "Unknown"
          )}
          {killedBy ? <MechanicChip code={code} fight={fight} facts={names.mechanicFacts(killedBy)} /> : null}
        </span>
        <span className="block text-xs text-mut">{d.killer_name ?? ""}</span>
      </td>
      <td className="px-2 py-1.5 text-mut">
        {d.mechanic_ids.length ? d.mechanic_ids.map((m) => names.mechanic(m)).join(", ") : "—"}
      </td>
      <td className="px-2 py-1.5 text-right">
        <RefChip evidenceRef={d.ref} label="death" />
      </td>
    </tr>
  );
}

// ---------------------------------------------------------------------------
// Mechanics
// ---------------------------------------------------------------------------

export function MechanicsSection({ code, digest, names }: SectionProps) {
  const focusName = useFocusName(code);
  const active = digest.mechanics.filter((m) => m.hits > 0 || m.failures > 0);
  const note = `${active.length}${names.mechanicCount !== null ? ` of ${names.mechanicCount}` : ""} active · by failures, then damage`;
  return (
    <SectionCard title="Mechanics" note={note} testId="section-mechanics">
      <TableBox minWidth={620} label="Mechanics">
        <thead>
          <tr>
            <Th>Mechanic</Th>
            <Th right>Failures</Th>
            <Th right>Hits</Th>
            <Th right>Damage</Th>
            <Th>Most charged</Th>
            <Th hidden>Evidence</Th>
          </tr>
        </thead>
        <tbody>
          {active.map((m) => {
            const top = topCharged(m.failures_by_player);
            const facts = names.mechanicFacts(m.mechanic_id);
            const mine = focusName ? (m.failures_by_player[focusName] ?? 0) : 0;
            return (
              <tr key={m.ref} data-focus-player={mine > 0 || undefined} className="border-t border-line">
                <th scope="row" className={cn("px-2 py-1.5 text-left font-medium", mine > 0 && FOCUS_BAR)}>
                  <MechanicName facts={facts} />
                  <UnverifiedTag verified={names.mechanicVerified(m.mechanic_id)} />
                </th>
                <td className={cn("px-2 py-1.5 text-right font-semibold", m.failures > 0 ? "text-bad" : "text-mut")}>
                  {m.failures}
                </td>
                <td className="px-2 py-1.5 text-right">{m.hits}</td>
                <td className="px-2 py-1.5 text-right">{formatNumber(m.damage_taken)}</td>
                <td className="px-2 py-1.5 text-mut">
                  {top ? (
                    <>
                      <PlayerName name={top.name} code={code} /> {top.failures}
                    </>
                  ) : (
                    "—"
                  )}
                  {focusName && mine > 0 && top?.name !== focusName ? (
                    <span className="block">
                      <PlayerName name={focusName} code={code} /> {mine}
                    </span>
                  ) : null}
                </td>
                <td className="px-2 py-1.5 text-right">
                  <RefChip evidenceRef={m.ref} label="mech" mechanic={facts} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </TableBox>
      {active.length === 0 ? <p className="m-0 text-[13px] text-mut">No mechanic was hit on this pull.</p> : null}
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// Damage windows
// ---------------------------------------------------------------------------

export function WindowsSection({ digest, names }: SectionProps) {
  return (
    <SectionCard title="Damage windows" testId="section-windows">
      {digest.coverage_windows.length === 0 ? (
        <p className="m-0 text-[13px] text-mut">This pull has no damage windows in the encounter file.</p>
      ) : (
        <ul className="m-0 flex list-none flex-col p-0">
          {digest.coverage_windows.map((w) => {
            const active = w.defensive_cooldowns_active.map((id) => names.spell(id));
            const late = (w.defensive_cooldowns_late ?? []).map(
              (l) => `${names.spell(l.spell_id)} was ${(l.late_ms / 1000).toFixed(1)} s late`,
            );
            const detail = [
              active.length ? `${active.join(", ")} active` : "No raid cooldown active",
              `expected ${w.expected_defensive_cooldowns}`,
              ...late,
            ].join(" · ");
            return (
              <li key={w.ref} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-t border-line py-2">
                <span className="w-[68px]">
                  <TimeLink tMs={w.t_ms} evidenceRef={w.ref} />
                </span>
                <span className="min-w-[180px] flex-1 basis-[180px] font-medium">
                  {names.window(w.window_id)} #{w.occurrence}
                </span>
                <StatusBadge status={w.covered ? "covered" : "missed"} />
                <span className="min-w-[180px] flex-1 basis-[180px] text-[13px] text-mut">{detail}</span>
                <RefChip evidenceRef={w.ref} label="window" />
              </li>
            );
          })}
        </ul>
      )}
    </SectionCard>
  );
}

// ---------------------------------------------------------------------------
// Cooldown uses
// ---------------------------------------------------------------------------

export function CooldownsSection({ code, digest }: SectionProps) {
  const focusName = useFocusName(code);
  const uses = allCooldownUses(digest);
  return (
    <SectionCard title="Cooldown uses" note={`${uses.length} · registry spells only`} testId="section-cooldowns">
      {uses.length === 0 ? (
        <p className="m-0 text-[13px] text-mut">No registry cooldown was used on this pull.</p>
      ) : (
        <div className="@container">
          <ul className="m-0 grid list-none grid-cols-1 gap-x-6 p-0 @[560px]:grid-cols-2">
            {uses.map((c) => (
              <li
                key={c.ref}
                data-focus-player={c.caster === focusName || undefined}
                className={cn(
                  "grid grid-cols-[68px_minmax(0,1fr)_auto] items-center gap-2 border-t border-line py-1.5 text-[13px]",
                  c.caster === focusName && cn(FOCUS_BAR, "pl-2"),
                )}
              >
                <span>
                  <TimeLink tMs={c.t_ms} evidenceRef={c.ref} />
                </span>
                <span className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
                  <AbilityName spellId={spellIdOf(c.spell_id)} name={c.spell_name} className="font-medium" />
                  <PlayerName name={c.caster} code={code} />
                  {c.caster === focusName ? <FocusNote /> : null}
                </span>
                <RefChip evidenceRef={c.ref} label="cd" />
              </li>
            ))}
          </ul>
        </div>
      )}
    </SectionCard>
  );
}
