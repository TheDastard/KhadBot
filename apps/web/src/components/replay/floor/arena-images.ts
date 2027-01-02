// apps/web/src/components/replay/floor/arena-images.ts
//
// The arena backgrounds a floor (stage.tsx) draws, ready before they are needed. An image element decodes itself the
// first time it is drawn, which for a background of 5000 px a side stops the page for about 150 ms, in the middle of
// a scrub or a change of phase. Here each file is decoded off the page's thread instead, then kept only as large as
// the floor shows it (`artWidthPx`), because a decoded pixel takes 4 bytes: 113 MB for the largest file. One at a time,
// so the full-size copies are never in memory together.
//
// A background that can't be fetched or decoded is `failed`, and the floor falls back to the next best (floor-geometry.ts).

"use client";

import { useEffect, useRef, useState } from "react";

import { artRect, makeView, type Bounds, type FloorSource } from "../floor-geometry";

type Arena = Extract<FloorSource, { url: string }>;

/** Widths are asked for in steps, so dragging a window's edge doesn't decode the image again and again. */
const WIDTH_STEP_PX = 512;

/** How wide `source` is drawn at `zoom`, in device pixels, on a floor of `width` x `height` css pixels showing `bounds`. */
export function artWidthPx(source: Pick<Arena, "bounds">, bounds: Bounds, width: number, height: number, dpr: number, zoom: number): number {
  const { w } = artRect(source.bounds, makeView(bounds, width, height));
  return Math.ceil((w * zoom * dpr) / WIDTH_STEP_PX) * WIDTH_STEP_PX;
}

export interface WantedArena {
  url: string;
  widthPx: number;
}

/** A background ready to draw, and whether it is the whole file (nothing sharper to load). */
export interface ArenaImage {
  image: HTMLCanvasElement;
  whole: boolean;
}

export type ArenaImages = Readonly<Record<string, ArenaImage | "failed">>;

/**
 * What has to be loaded: of each phase's backgrounds, best first, the first that hasn't failed, unless it is already
 * here, or asked for, as large as this screen needs.
 */
export function missingArenas(wanted: readonly (readonly WantedArena[])[], have: ArenaImages, asked: ReadonlyMap<string, number>): WantedArena[] {
  const out = new Map<string, WantedArena>();
  for (const ranked of wanted) {
    const best = ranked.find((a) => have[a.url] !== "failed");
    if (!best || (asked.get(best.url) ?? 0) >= best.widthPx) continue;
    const got = have[best.url];
    if (got && got !== "failed" && (got.whole || got.image.width >= best.widthPx)) continue;
    out.set(best.url, best);
  }
  return [...out.values()];
}

async function load({ url, widthPx }: WantedArena): Promise<ArenaImage> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  const full = await createImageBitmap(await response.blob());
  try {
    const whole = full.width <= widthPx;
    const canvas = document.createElement("canvas");
    canvas.width = whole ? full.width : widthPx;
    canvas.height = Math.max(1, Math.round((full.height * canvas.width) / full.width));
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("no 2d context");
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(full, 0, 0, canvas.width, canvas.height);
    return { image: canvas, whole };
  } finally {
    full.close();
  }
}

/** The last load asked for by any floor: each waits for the one before it. */
let queue: Promise<unknown> = Promise.resolve();

/** The backgrounds each phase wants (best first), by URL, once ready; one stays until a larger one replaces it. */
export function useArenaImages(wanted: readonly (readonly WantedArena[])[]): ArenaImages {
  const [images, setImages] = useState<ArenaImages>({});
  const asked = useRef(new Map<string, number>());
  useEffect(() => {
    for (const next of missingArenas(wanted, images, asked.current)) {
      asked.current.set(next.url, next.widthPx);
      queue = queue.then(async () => {
        if (asked.current.get(next.url) !== next.widthPx) return; // a larger one has been asked for since
        const got = await load(next).catch(() => "failed" as const);
        setImages((m) => (got === "failed" && m[next.url] ? m : { ...m, [next.url]: got }));
      });
    }
  }, [wanted, images]);
  return images;
}
