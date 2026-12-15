// apps/web/src/components/timeline/channel-dispels.tsx
//
// The Dispels channel: a cast lane like the raid defensives. Each dispel is the dispel spell's icon at the dispel time
// (from `GET /v1/art/spells`, the initials without one), with a tail back to when the debuff landed on the player (none
// when the log has no application), packed into at most four rows (markers.ts, `packDispels`). Dispels the rows can't
// hold are not drawn: the label says "+N more · zoom in" and the marker list names them. Dispels have no evidence
// record, so selecting one opens nothing; the arrow keys reach them and their tooltip says what was removed from whom.

"use client";

import { memo } from "react";

import { useImageFailed } from "@/components/shared/boss-art";
import { cn } from "@/lib/utils";

import { CHANNEL_BY_ID } from "./channels";
import { CAST_PAD, H_CAST_ROW } from "./channel-layout";
import { moreText } from "./channel-casts";
import { CAST_ICON, RING, initials, pct, spanPct, useMarkerButton, type MarkerProps } from "./marker-button";
import type { MarkerActions } from "./marker-store";
import type { DispelMark, TimelineModel } from "./markers";
import { MARKER_MOTION, atY } from "./motion";
import type { TimeScale } from "./scale";

type Icons = Record<string, string> | undefined;

/** The dispels in their rows; a dispel past the last row (row -1) isn't drawn. */
export const DispelsMarkers = memo(function DispelsMarkers({
  model,
  scale,
  actions,
  icons,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
  icons: Icons;
}) {
  return (
    <>
      {model.dispels.map((m) =>
        m.row < 0 ? null : (
          <DispelButton
            key={m.id}
            m={m}
            top={CAST_PAD + m.row * H_CAST_ROW + 1}
            scale={scale}
            actions={actions}
            icon={icons?.[String(m.spellId)]}
          />
        ),
      )}
    </>
  );
});

/** A dispel: a tail from the debuff's application to the dispel, then the dispel spell's icon. */
const DispelButton = memo(function DispelButton({
  m,
  top,
  scale,
  actions,
  icon,
}: MarkerProps<DispelMark> & { icon: string | undefined }) {
  const { selected, button } = useMarkerButton(m, actions, "dispel");
  const [failed, onError] = useImageFailed(icon);
  const drawn = !!icon && !failed;
  const start = m.appliedMs ?? m.tMs;
  const tail = m.appliedMs === null ? 0 : spanPct(scale, m.appliedMs, m.tMs);
  return (
    <button
      {...button}
      aria-pressed={undefined}
      data-row={m.row}
      data-art={drawn ? "image" : "fallback"}
      data-tail-pct={tail}
      className={cn("group pointer-events-auto absolute flex h-5 items-center border-0 bg-transparent p-0 outline-none", MARKER_MOTION)}
      style={{ ...atY(top), left: pct(scale, start), width: `calc(${tail}% + ${CAST_ICON}px)` }}
    >
      {m.appliedMs !== null && (
        <span
          aria-hidden
          data-tail=""
          className="absolute left-0 inset-y-[3px] rounded-l-sm bg-info/25"
          style={{ right: CAST_ICON }}
        />
      )}
      <span
        data-initials={drawn ? undefined : initials(m.spell)}
        className={cn(
          "absolute right-0 flex size-5 items-center justify-center overflow-hidden rounded-sm border border-info bg-s3",
          "font-mono text-[9px] font-semibold text-mut group-hover:border-ink",
          !drawn && "before:content-[attr(data-initials)]",
          "group-focus-visible:outline-2 group-focus-visible:outline-offset-[3px] group-focus-visible:outline-info",
          selected && RING,
        )}
      >
        {drawn ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={icon} alt="" width={18} height={18} onError={onError} className="block size-[18px]" />
        ) : null}
      </span>
    </button>
  );
});

/** The channel's label: its name, and "+N more · zoom in" when its rows can't hold every dispel. */
export function DispelsLabel({ model }: { model: TimelineModel }) {
  const more = moreText(model.dispelHidden);
  return (
    <span className="flex h-full min-w-0 flex-col justify-center text-xs">
      <span className="truncate text-mut">{CHANNEL_BY_ID.dispels.name}</span>
      {more ? (
        <span data-more={model.dispelHidden} className="truncate text-[11px] text-mut">
          {more}
        </span>
      ) : null}
    </span>
  );
}
