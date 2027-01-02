// apps/web/src/components/panel/views/cooldown.tsx
//
// A cooldown use: who cast it and when, and the spell's other uses in the pull.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { spellIdOf } from "@/components/pull/names";
import { usePullTimeline } from "@/lib/queries";
import { parseRef } from "@/lib/refs";
import { AlertTriangleIcon } from "lucide-react";
import { Fragment } from "react";

import { Muted, PanelLayout, RecordTime, Row, Rows, type ViewProps } from "../parts";

export function CooldownView({ record: c, evidenceRef, code, fight, names }: ViewProps<"cd">) {
  const parsed = parseRef(evidenceRef);
  const thisUse = parsed?.kind === "cd" ? parsed.n : null;
  const all = (usePullTimeline(code, fight).data?.cooldowns ?? []).filter((u) => u.spell_id === c.spell_id && u.ref !== evidenceRef);
  const verified = names.spellVerified(c.spell_id);
  return (
    <PanelLayout
      kind="cd"
      evidenceRef={evidenceRef}
      title={`${c.spell_name}${thisUse ? ` · use ${thisUse}` : ""}`}
    >
      <Rows>
        <Row label="Caster" strong>
          <PlayerName name={c.caster} code={code} />
        </Row>
        <Row label="Time · phase">
          <RecordTime tMs={c.t_ms} evidenceRef={evidenceRef} />
          {c.phase_id ? ` · ${names.phaseShort(c.phase_id)}` : ""}
        </Row>
        <Row label="Spell">
          <AbilityName spellId={spellIdOf(c.spell_id)} name={c.spell_name} />{" "}
          <span className="font-mono text-[11px] text-mut">{c.spell_id}</span>
        </Row>
      </Rows>
      {verified === false ? (
        <span className="inline-flex items-center gap-1.5 rounded-sm bg-warnt px-2 py-1.5 text-xs text-warn">
          <AlertTriangleIcon className="size-3.5" aria-hidden />
          Registry entry not yet verified
        </span>
      ) : null}
      {all.length ? (
        <Muted>
          Other uses of this spell:{" "}
          {all.map((u, i) => {
            const p = parseRef(u.ref);
            return (
              <Fragment key={u.ref}>
                {i > 0 ? ", " : ""}
                <RecordTime tMs={u.t_ms} evidenceRef={u.ref} />
                {p?.kind === "cd" ? ` (use ${p.n})` : ""}
              </Fragment>
            );
          })}
        </Muted>
      ) : null}
    </PanelLayout>
  );
}
