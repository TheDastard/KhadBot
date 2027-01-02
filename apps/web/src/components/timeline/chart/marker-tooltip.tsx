// apps/web/src/components/timeline/chart/marker-tooltip.tsx
//
// The one tooltip every marker shares, whichever row it is in: the marker under the pointer or with keyboard focus,
// above it (below when there is no room), in a portal. It names itself on the marker with aria-describedby while it
// is open, as Radix's does, and follows the marker when the page or the chart scrolls. Its content is marker-tip.tsx.

"use client";

import { useLayoutEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { cn } from "@/lib/utils";

import type { Phase } from "./chart-svg";
import { MarkerTip, tipIsCard } from "./marker-tip";
import type { MarkerUiStore } from "../marker-store";
import type { TimelineModel } from "../markers";

/** "Stage One: Fury of the Serpent Mother" -> "Stage One", as the names route's short_name does. */
function shortPhase(name: string | null | undefined): string | null {
  if (!name) return null;
  const head = name.split(": ")[0];
  return head || name;
}

const TIP_ID = "timeline-marker-tip";
const TIP_GAP = 6;

export function MarkerTooltip({
  store,
  model,
  code,
  phases,
  mechanics,
}: {
  store: MarkerUiStore;
  model: TimelineModel;
  code: string;
  phases: readonly Phase[];
  mechanics?: (id: string) => MechanicFacts;
}) {
  const tip = useSyncExternalStore(store.subscribe, () => store.get().tip, () => null);
  const byId = useMemo(() => new Map(model.ordered.map((m) => [m.id, m])), [model]);
  const marker = tip ? byId.get(tip.id) : undefined;
  const spellName = useMemo(() => {
    const byId = new Map(model.cooldowns.map((c) => [c.spellId, c.spell]));
    return (id: number) => byId.get(id) ?? `Spell ${id}`;
  }, [model]);
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!tip || !marker) return;
    const anchor = tip.anchor;
    anchor.setAttribute("aria-describedby", TIP_ID);
    const place = () => {
      const el = ref.current;
      if (!el) return;
      const a = anchor.getBoundingClientRect();
      const h = el.offsetHeight;
      const w = el.offsetWidth;
      const above = a.top - TIP_GAP - h >= 0;
      const left = Math.min(Math.max(4, a.left + a.width / 2 - w / 2), window.innerWidth - w - 4);
      el.style.left = `${left}px`;
      el.style.top = `${above ? a.top - TIP_GAP - h : a.bottom + TIP_GAP}px`;
      el.style.visibility = "visible";
    };
    place();
    // A scroll (the page, or the chart's own box) moves the marker: follow it.
    let frame = 0;
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(place);
    };
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    // A mechanic's tooltip grows when its evidence arrives: place it again.
    const resize = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    if (ref.current) resize?.observe(ref.current);
    return () => {
      resize?.disconnect();
      cancelAnimationFrame(frame);
      anchor.removeAttribute("aria-describedby");
      window.removeEventListener("scroll", onScroll, { capture: true });
    };
  }, [tip, marker, store]);

  if (!tip || !marker) return null;
  const mechanic = marker.lane === "mechanic" ? mechanics?.(marker.mechanicId) : undefined;
  const phase =
    marker.lane === "mechanic" || marker.lane === "window" || marker.lane === "burn"
      ? shortPhase(phases.find((p) => marker.tMs >= p.start_ms && marker.tMs < p.end_ms)?.name)
      : null;
  const wide = tipIsCard(marker, mechanic);
  return createPortal(
    <div
      ref={ref}
      id={TIP_ID}
      role="tooltip"
      data-slot="tooltip-content"
      style={{ position: "fixed", left: 0, top: 0, visibility: "hidden" }}
      className={cn(
        "pointer-events-none z-50 max-w-80 rounded-sm px-2.5 py-1.5 text-xs leading-snug",
        wide ? "w-72 max-w-72 border border-line bg-s1 p-3 text-ink shadow-lg" : "bg-ink text-bg",
      )}
    >
      <MarkerTip marker={marker} code={code} context={{ mechanic, phase, deaths: model.deaths, spellName }} />
    </div>,
    document.body,
  );
}
