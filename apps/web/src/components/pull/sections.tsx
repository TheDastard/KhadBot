// apps/web/src/components/pull/sections.tsx
//
// The main column's table sections, as the canvas's "Pull investigation" artboard draws them: Damage windows
// and Cooldown uses. Each row ends in an evidence chip that opens its record in the context panel.
// The focus player's rows have an accent bar at the left (focus-player.tsx), and no row is ever hidden for them.
// The Deaths pages are components/deaths/ and the Mechanics pages components/mechanics/.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { StatusBadge } from "@/components/shared/status-badge";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusName } from "./focus-player";
import type { PullDigestData } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { allCooldownUses } from "./logic";
import type { Names } from "./names";
import { spellIdOf } from "./names";
import { RefChip } from "./ref-chip";
import { SectionCard } from "./section-card";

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
