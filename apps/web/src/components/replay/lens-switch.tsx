// apps/web/src/components/replay/lens-switch.tsx
//
// The lens switch in the replay's header: one pressed button per lens (lenses.ts), in a labelled group, so Tab reaches
// it and Enter or Space picks a lens. When the chosen lens has nothing to keep (no moment selected, nobody followed),
// a short note says why nobody is dimmed.

"use client";

import { cn } from "@/lib/utils";

import { LENSES, lensById, type LensId } from "./lenses";

export function LensSwitch({ lens, idle, onLens }: { lens: LensId; idle: boolean; onLens: (lens: LensId) => void }) {
  const note = idle ? lensById(lens).idleNote : null;
  return (
    <div className="flex items-center gap-2" data-testid="replay-lens">
      {note && (
        <span className="text-xs text-mut" data-testid="replay-lens-note">
          {note}
        </span>
      )}
      <span className="text-xs text-mut" id="replay-lens-label">
        Lens
      </span>
      <div role="group" aria-labelledby="replay-lens-label" className="flex gap-0.5 rounded-sm border border-line bg-s2 p-0.5">
        {LENSES.map((l) => (
          <button
            key={l.id}
            type="button"
            aria-pressed={lens === l.id}
            onClick={() => onLens(l.id)}
            className={cn(
              "rounded-sm px-2 py-1.5 text-xs",
              lens === l.id ? "bg-s3 text-ink" : "text-mut hover:text-ink",
            )}
          >
            {l.label}
          </button>
        ))}
      </div>
    </div>
  );
}
