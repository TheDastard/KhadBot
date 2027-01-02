// apps/web/src/components/timeline/rows/marker-button.tsx
//
// What every marker button shares, whichever channel draws it: the props (`MarkerProps`: the marker, its top within
// its row, the percentage scale, the shared actions), the roving tabindex, name, selection and handlers
// (`useMarkerButton`), the rings, the spell icon box (`MarkerIcon`, the Dispels channel's too), and the cast button used
// by every cast row (raid defensives, healer cooldowns, externals, raid buffs, utility, offensives per caster,
// personals): its spell's icon from `GET /v1/art/spells` (the initials without one, or when it fails to load), a tail as
// long as the effect lasted, and a text after it when given.

"use client";

import { memo } from "react";

import { useImageFailed } from "@/components/shared/boss-art";
import { cn } from "@/lib/utils";

import { castText } from "../marker-packing";
import type { CastGroup, CooldownMark, Marker } from "../markers";
import { SELECTED, TABBABLE, LINKED, useMarkerFlags, type MarkerActions } from "../marker-store";
import { MARKER_MOTION, atY } from "../motion";
import type { TimeScale } from "../scale";

export interface MarkerProps<M extends Marker> {
  m: M;
  /** From the top of the marker's row, px. */
  top: number;
  scale: TimeScale;
  actions: MarkerActions;
}

export const RING = "shadow-[0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]";
export const FOCUS_RING = "focus-visible:outline-2 focus-visible:outline-offset-[3px] focus-visible:outline-info";

export function pct(scale: TimeScale, ms: number): string {
  return `${scale.toPct(ms)}%`;
}

/** A span's width on the percentage scale, clipped to the pull. */
export function spanPct(scale: TimeScale, startMs: number, endMs: number): number {
  return +(scale.toPct(Math.min(endMs, scale.durationMs)) - scale.toPct(startMs)).toFixed(3);
}

/** The props every marker button shares: its name, roving tabindex, selection and the shared handlers. */
export function useMarkerButton(m: Marker, actions: MarkerActions, lane: Marker["lane"]) {
  const flags = useMarkerFlags(actions.store, m);
  const selected = !!(flags & SELECTED);
  return {
    selected,
    button: {
      type: "button" as const,
      tabIndex: flags & TABBABLE ? 0 : -1,
      "aria-label": m.label,
      // One that opens a window is no toggle: the ringed one is the page's own subject.
      ...(actions.opensWindow
        ? { "aria-haspopup": "dialog" as const, "aria-current": selected || undefined }
        : { "aria-pressed": selected }),
      "data-marker": m.id,
      "data-lane": lane,
      "data-dim": "",
      "data-linked": flags & LINKED ? "" : undefined,
      onClick: () => actions.select(m),
      onFocus: (e: React.FocusEvent<HTMLButtonElement>) => actions.focus(m, e.currentTarget),
      onBlur: () => actions.blur(m),
      onPointerEnter: (e: React.PointerEvent<HTMLButtonElement>) => actions.hover(m, e.currentTarget),
      onPointerLeave: () => actions.leave(m),
    },
  };
}

export function initials(spell: string): string {
  const words = spell.split(/[\s'-]+/).filter(Boolean);
  return (words.length > 1 ? words[0]!.charAt(0) + words[1]!.charAt(0) : spell.slice(0, 2)).toUpperCase();
}

/** A cast icon's size, px. */
export const CAST_ICON = 20;

/** Each cast group's tone: the tail's fill and the icon's border. */
const CAST_TONE: Record<CastGroup, { tail: string; icon: string }> = {
  band: { tail: "bg-acc/15", icon: "border-acc" },
  buff: { tail: "bg-acc/25", icon: "border-acc" },
  raid: { tail: "bg-info/25", icon: "border-info" },
  healer: { tail: "bg-mut/25", icon: "border-mut" },
  external: { tail: "bg-q-epic/25", icon: "border-q-epic" },
  rez: { tail: "bg-ok/25", icon: "border-ok" },
  offensive: { tail: "bg-acc/25", icon: "border-acc" },
  personal: { tail: "bg-warn/30", icon: "border-warn" },
  utility: { tail: "bg-line", icon: "border-line" },
};

/** A cast that was up as a damage window hit, in a lane that says so in words. */
const UP_TONE = { tail: "bg-ok/30", icon: "border-ok" };

/**
 * A marker's spell icon in its box, or the spell's initials without `src`. The button around it is the `group` the box
 * takes hover and focus from; `className` places the box and colours its border.
 */
export function MarkerIcon({ src, spell, selected, onError, className }: {
  src: string | undefined;
  spell: string;
  selected: boolean;
  onError: () => void;
  className: string;
}) {
  return (
    <span
      data-initials={src ? undefined : initials(spell)}
      className={cn(
        "flex size-5 items-center justify-center overflow-hidden rounded-sm border bg-s3",
        "font-mono text-[9px] font-semibold text-mut group-hover:border-ink",
        className,
        !src && "before:content-[attr(data-initials)]",
        "group-focus-visible:outline-2 group-focus-visible:outline-offset-[3px] group-focus-visible:outline-info",
        selected && RING,
      )}
    >
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" width={18} height={18} onError={onError} className="block size-[18px]" />
      ) : null}
    </span>
  );
}

/**
 * A cast: its spell's icon at the cast time, a tail to the end of its effect (none when the end is unknown) and,
 * when given, a text after the tail (the caster, or the spell in a player's own row), or before the icon where a
 * lane's note only has room there.
 */
export const CastButton = memo(function CastButton({
  m,
  top,
  scale,
  actions,
  icon,
  text,
}: MarkerProps<CooldownMark> & { icon: string | undefined; text?: string }) {
  const { selected, button } = useMarkerButton(m, actions, "cooldown");
  const [failed, onError] = useImageFailed(icon);
  const drawn = !!icon && !failed;
  const tone = m.note?.up ? UP_TONE : CAST_TONE[m.group];
  const tailPct = spanPct(scale, m.tMs, m.endMs);
  return (
    <button
      {...button}
      data-group={m.group}
      data-row={m.row}
      data-initials={drawn ? undefined : initials(m.spell)}
      data-art={drawn ? "image" : "fallback"}
      className={cn("group pointer-events-auto absolute flex h-5 items-center border-0 bg-transparent p-0 outline-none", MARKER_MOTION)}
      style={{ ...atY(top), left: pct(scale, m.tMs), width: m.hasEnd ? `max(${CAST_ICON}px, ${tailPct}%)` : CAST_ICON }}
    >
      {m.hasEnd && <span aria-hidden data-tail="" className={cn("absolute inset-x-0 inset-y-[3px] rounded-sm", tone.tail)} />}
      <MarkerIcon
        src={drawn ? icon : undefined}
        spell={m.spell}
        selected={selected}
        onError={onError}
        className={cn("relative shrink-0", tone.icon)}
      />
      {text ? (
        <span
          aria-hidden
          data-text={text}
          className={cn(
            "absolute whitespace-nowrap text-[11px] leading-5 after:content-[attr(data-text)]",
            m.note?.side === "before" ? "right-[calc(100%+4px)]" : "left-[calc(100%+4px)]",
            m.note?.up ? "text-ok" : "text-ink",
          )}
        />
      ) : null}
    </button>
  );
});

/** The text a packed cast lane draws after a cast, when it has room (`showText`). */
export function packedText(m: CooldownMark): string | undefined {
  return m.showText ? castText(m) : undefined;
}
