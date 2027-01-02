// apps/web/src/components/replay/floor/portraits.ts
//
// The boss and minion portraits the replay's markers are drawn with (`GET /v1/art/npcs`, docs/npc-portraits.md).
// `useNpcPortraits` loads the image of every NPC in the pull that has one and gives it by unit key, with the radius
// the game gives the creature; the floor
// (stage.tsx) hands the map to draw.ts. An NPC without a portrait, or whose image fails or is still loading, is
// missing from the map and keeps its plain marker.

"use client";

import { useEffect, useMemo, useState } from "react";

import { useNpcPortraitList } from "../queries";
import type { Unit } from "../tracks";

/** The portrait URL of each NPC unit that has one, by unit key. */
export function portraitUrls(
  units: readonly Pick<Unit, "key" | "kind" | "gameId">[],
  portraits: Readonly<Record<string, string>> | undefined,
): Map<string, string> {
  const out = new Map<string, string>();
  for (const u of units) {
    const url = u.kind === "npc" && u.gameId != null ? portraits?.[u.gameId] : undefined;
    if (url) out.set(u.key, url);
  }
  return out;
}

/** A portrait to draw: its loaded image, and the creature's radius in yards when the game client sets one. */
export interface NpcPortrait {
  image: HTMLImageElement;
  radiusYd?: number;
}

/** The loaded portrait of each NPC unit that has one, by unit key; the same map until another image loads. */
export function useNpcPortraits(units: readonly Unit[]): ReadonlyMap<string, NpcPortrait> {
  const list = useNpcPortraitList();
  const urls = useMemo(() => portraitUrls(units, list?.portraits), [units, list]);
  const [images, setImages] = useState<Readonly<Record<string, HTMLImageElement>>>({});
  useEffect(() => {
    let live = true;
    for (const url of new Set(urls.values())) {
      const img = new Image();
      img.onload = () => live && setImages((m) => ({ ...m, [url]: img }));
      img.src = url;
    }
    return () => {
      live = false;
    };
  }, [urls]);
  return useMemo(() => {
    const out = new Map<string, NpcPortrait>();
    for (const u of units) {
      const image = images[urls.get(u.key) ?? ""];
      if (image) out.set(u.key, { image, radiusYd: list?.radii?.[u.gameId!] });
    }
    return out;
  }, [units, list, urls, images]);
}
