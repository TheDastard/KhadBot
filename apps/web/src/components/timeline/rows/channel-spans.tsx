// apps/web/src/components/timeline/rows/channel-spans.tsx
//
// The Damage windows and Burn windows channels: each occurrence a block spanning exactly its first hit to its last
// (a one-hit window is a hairline, at least 2 px), packed into rows on the block or its label, whichever reaches
// further (marker-packing.ts). The label sits inside the block when it fits, after it otherwise (before it at the pull's end):
// the window's name on its first occurrence, the number alone after that, with its status.
//
// - A damage window: "✓"/"✗" covered or missed (ok or bad tone), then a muted "· n ready" (raid and external
//   defensives ready and not used).
// - A burn window: "· n held", warn-toned, when an offensive was held through a critical window; "· n to check",
//   muted, through an optimal one, where a hold is a question; "· none held", ok-toned.
//
// Each occurrence's shading across every drawn row is in chart-svg.tsx.

"use client";

import { memo } from "react";

import { heldIsFinding } from "@/components/shared/availability";
import { cn } from "@/lib/utils";

import { H_SPAN_ROW, SPAN_PAD } from "./channel-layout";
import { HAIRLINE_PX, spanText } from "../marker-packing";
import { pct, spanPct, useMarkerButton, type MarkerProps } from "./marker-button";
import type { MarkerActions } from "../marker-store";
import type { BurnMark, LabelSide, TimelineModel, WindowMark } from "../markers";
import { MARKER_MOTION, atY } from "../motion";
import type { TimeScale } from "../scale";

type Tone = "ok" | "bad" | "warn" | "mut";

const TONE: Record<Tone, { block: string; ring: string; text: string }> = {
  ok: {
    block: "bg-okt shadow-[inset_0_0_0_1px_var(--ok)]",
    ring: "shadow-[inset_0_0_0_1px_var(--ok),0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]",
    text: "text-ok",
  },
  bad: {
    block: "bg-badt shadow-[inset_0_0_0_1px_var(--bad)]",
    ring: "shadow-[inset_0_0_0_1px_var(--bad),0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]",
    text: "text-bad",
  },
  warn: {
    block: "bg-warnt shadow-[inset_0_0_0_1px_var(--warn)]",
    ring: "shadow-[inset_0_0_0_1px_var(--warn),0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]",
    text: "text-warn",
  },
  mut: {
    block: "bg-s2 shadow-[inset_0_0_0_1px_var(--line)]",
    ring: "shadow-[inset_0_0_0_1px_var(--line),0_0_0_3px_var(--acc),0_0_0_7px_var(--acct)]",
    text: "text-mut",
  },
};

const SIDE: Record<LabelSide, string> = {
  inside: "left-1.5",
  after: "left-[calc(100%+4px)]",
  before: "right-[calc(100%+4px)]",
};

/** A span's top within its channel. */
const rowTop = (row: number) => SPAN_PAD + row * H_SPAN_ROW + 2;

export const WindowsMarkers = memo(function WindowsMarkers({
  model,
  scale,
  actions,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
}) {
  return (
    <>
      {model.windows.map((m) => (
        <WindowButton key={m.id} m={m} top={rowTop(m.row)} scale={scale} actions={actions} />
      ))}
    </>
  );
});

export const BurnsMarkers = memo(function BurnsMarkers({
  model,
  scale,
  actions,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
}) {
  return (
    <>
      {model.burns.map((m) => (
        <BurnButton key={m.id} m={m} top={rowTop(m.row)} scale={scale} actions={actions} />
      ))}
    </>
  );
});

/** The block and its label; the button is the block, and the label (inside, after or before it) is part of it. */
function Span({
  m,
  top,
  scale,
  tone,
  button,
  selected,
  suffix,
  attrs,
}: MarkerProps<WindowMark | BurnMark> & {
  tone: Tone;
  button: ReturnType<typeof useMarkerButton>["button"];
  selected: boolean;
  suffix: React.ReactNode;
  attrs?: Record<string, string | number | undefined>;
}) {
  const t = TONE[tone];
  return (
    <button
      {...button}
      {...attrs}
      data-row={m.row}
      data-label-side={m.labelSide}
      data-label-text={spanText(m)}
      className={cn(
        "group pointer-events-auto absolute h-[18px] border-0 bg-transparent p-0 outline-none",
        MARKER_MOTION,
        "text-[11px] font-semibold",
        t.text,
      )}
      style={{ ...atY(top), left: pct(scale, m.tMs), width: `max(${HAIRLINE_PX}px, ${spanPct(scale, m.tMs, m.endMs)}%)` }}
    >
      <span
        aria-hidden
        data-block=""
        className={cn(
          "absolute inset-0 rounded-[3px]",
          selected ? t.ring : t.block,
          "group-focus-visible:outline-2 group-focus-visible:outline-offset-[3px] group-focus-visible:outline-info",
        )}
      />
      <span
        aria-hidden
        data-label=""
        className={cn("absolute top-0 flex items-center gap-1 whitespace-nowrap leading-[18px]", SIDE[m.labelSide])}
      >
        <span data-text={m.text} className="after:content-[attr(data-text)]" />
        {suffix}
      </span>
    </button>
  );
}

const WindowButton = memo(function WindowButton({ m, top, scale, actions }: MarkerProps<WindowMark>) {
  const { selected, button } = useMarkerButton(m, actions, "window");
  const ready = m.readyUnused.length;
  return (
    <Span
      m={m}
      top={top}
      scale={scale}
      actions={actions}
      tone={m.covered ? "ok" : "bad"}
      button={button}
      selected={selected}
      attrs={{ "data-covered": m.covered ? "true" : "false" }}
      suffix={
        ready ? (
          <span data-ready={ready} data-text={m.suffix} className="font-medium text-mut after:content-[attr(data-text)]" />
        ) : null
      }
    />
  );
});

const BurnButton = memo(function BurnButton({ m, top, scale, actions }: MarkerProps<BurnMark>) {
  const { selected, button } = useMarkerButton(m, actions, "burn");
  const count = m.held.length;
  const held = heldIsFinding(m.stakes) ? count : 0;
  return (
    <Span
      m={m}
      top={top}
      scale={scale}
      actions={actions}
      tone={held ? "warn" : count ? "mut" : "ok"}
      button={button}
      selected={selected}
      attrs={{ "data-held": held, "data-stakes": m.stakes }}
      suffix={<span data-suffix={m.suffix} className="font-medium after:content-[attr(data-suffix)]" />}
    />
  );
});
