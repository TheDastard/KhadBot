// apps/web/src/components/shared/boss-art.tsx
//
// Game art served by the KhadBot API (docs/game-art.md): the boss's 2:1 journal portrait and square kill-achievement
// thumbnail, the spell icons, and the attribution line that goes wherever game art is drawn; the pull page's line also
// counts the spell icons (`GET /v1/art/spells`). Every image is a path on the API's origin, made absolute by `artUrl`.
// `useBossArt(encounterId)` finds a boss's URLs in the one cached `GET /v1/art/encounters` listing, by WCL's encounter
// ID; `useSpellIconUrls()` gives the spell icons' URLs by spell ID. Both components are drawn beside the boss's name, so their `alt` is empty. Every image has a fallback: a
// thumbnail is a neutral square and a portrait is nothing, on no URL and on a load error alike.

"use client";

import { useMemo, useState } from "react";

import { apiBase } from "@/lib/api";
import { useEncounterArt, useSpellIcons } from "@/lib/queries";
import { cn } from "@/lib/utils";

// ----------------------------------------------------------------------------------------------------------------
// Lookup
// ----------------------------------------------------------------------------------------------------------------

export interface BossArt {
  /** Absolute URL of the 128 by 64 journal portrait, or undefined until it is uploaded. */
  portraitSrc: string | undefined;
  /** Absolute URL of the 64 by 64 kill-achievement icon, or undefined until it is uploaded. */
  thumbnailSrc: string | undefined;
}

const NO_ART: BossArt = { portraitSrc: undefined, thumbnailSrc: undefined };

/** The API serves every image as a path on its own origin; the browser needs the whole address. */
export function artUrl(path: string | null | undefined, base: string): string | undefined {
  return path ? new URL(path, base).toString() : undefined;
}

/** One boss's art from the listing, by WCL encounter ID; nothing for an unknown boss or an unread listing. */
export function useBossArt(encounterId: number | null | undefined): BossArt {
  const art = useEncounterArt();
  const found = encounterId == null ? undefined : art.data?.encounters.find((e) => e.encounter_id === encounterId);
  if (!found) return NO_ART;
  const base = apiBase();
  return { portraitSrc: artUrl(found.portrait_url, base), thumbnailSrc: artUrl(found.thumbnail_url, base) };
}

/**
 * Absolute icon URLs by spell ID (as a string) from the one cached `GET /v1/art/spells` listing; undefined until it
 * is read. A spell missing from it keeps its fallback. `enabled` false skips the request.
 */
export function useSpellIconUrls(enabled = true): Record<string, string> | undefined {
  const icons = useSpellIcons(enabled).data?.icons;
  return useMemo(() => {
    if (!icons) return undefined;
    const base = apiBase();
    const out: Record<string, string> = {};
    for (const [spell, path] of Object.entries(icons)) {
      const url = artUrl(path, base);
      if (url) out[spell] = url;
    }
    return out;
  }, [icons]);
}

// ----------------------------------------------------------------------------------------------------------------
// Images
// ----------------------------------------------------------------------------------------------------------------

/** True once `src` failed to load; a new `src` starts afresh. */
export function useImageFailed(src: string | undefined): [boolean, () => void] {
  const [failed, setFailed] = useState<string | null>(null);
  return [failed !== null && failed === src, () => setFailed(src ?? null)];
}

/**
 * The boss's square thumbnail, `size` px (or filling its parent with `size="fill"`). The neutral square (surface 2)
 * stands in on no URL or a load error.
 */
export function BossThumbnail({
  src,
  size,
  className,
}: {
  src?: string | undefined;
  size: number | "fill";
  className?: string;
}) {
  const [failed, onError] = useImageFailed(src);
  const box = size === "fill" ? { width: "100%", height: "100%" } : { width: size, height: size };
  return (
    <span
      data-testid="boss-thumbnail"
      data-art={src && !failed ? "image" : "fallback"}
      className={cn("block flex-none overflow-hidden rounded-sm bg-s2", className)}
      style={box}
    >
      {src && !failed ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" width={56} height={56} onError={onError} className="block size-full object-cover" />
      ) : null}
    </span>
  );
}

/** The boss's journal portrait, 2:1 and `width` px wide, contained. Nothing on no URL or a load error. */
export function BossPortrait({
  src,
  width,
  className,
}: {
  src?: string | undefined;
  width: number;
  className?: string;
}) {
  const [failed, onError] = useImageFailed(src);
  if (!src || failed) return null;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      data-testid="boss-portrait"
      src={src}
      alt=""
      width={width}
      height={width / 2}
      onError={onError}
      className={cn("flex-none object-contain", className)}
      style={{ width, height: width / 2 }}
    />
  );
}

// ----------------------------------------------------------------------------------------------------------------
// Attribution
// ----------------------------------------------------------------------------------------------------------------

/** The attribution line, small and muted. Draws nothing without text. */
export function ArtAttributionLine({ text, className }: { text: string | null | undefined; className?: string }) {
  if (!text) return null;
  return (
    <p data-testid="art-attribution" className={cn("m-0 text-xs text-mut", className)}>
      {text}
    </p>
  );
}

/**
 * The attribution line, once the boss art listing holds any art (or, with `spells`, the spell icon listing holds any
 * icon); for the screens that draw art through the hooks above and the timeline's cooldown icons.
 */
export function useArtAttribution({ spells = false }: { spells?: boolean } = {}): string | null {
  const art = useEncounterArt();
  const icons = useSpellIcons(spells);
  if (art.data?.encounters.some((e) => e.portrait_url || e.thumbnail_url)) return art.data.attribution;
  if (spells && icons.data && Object.keys(icons.data.icons).length > 0) return icons.data.attribution;
  return null;
}

/** The footer line of a screen that shows game art; `spells` for a screen that also draws cooldown icons. */
export function ArtFooter({ className, spells = false }: { className?: string; spells?: boolean }) {
  return <ArtAttributionLine text={useArtAttribution({ spells })} className={className} />;
}
