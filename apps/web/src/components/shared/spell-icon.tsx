// apps/web/src/components/shared/spell-icon.tsx
//
// A spell's icon as a plain image, never a Wowhead link: the PNG the KhadBot API serves for it (`GET /v1/art/spells`,
// read once per session through `useSpellIconUrls`). The neutral square (`IconFallback`) stands in while the listing
// is unread, when the spell has no icon, and after a load error. The image has `alt=""`: a name is always beside it.
// Marked with the spell ID it stands for (`data-icon-ability-id`) and whether the image is drawn (`data-art`).

"use client";

import { cn } from "@/lib/utils";

import { IconFallback } from "./ability-name";
import { useImageFailed, useSpellIconUrls } from "./boss-art";

export function SpellIcon({
  spellId,
  size = 16,
  className,
}: {
  spellId: number | null | undefined;
  size?: 16 | 22;
  className?: string;
}) {
  const icons = useSpellIconUrls();
  const src = spellId == null ? undefined : icons?.[String(spellId)];
  const [failed, onError] = useImageFailed(src);
  const drawn = !!src && !failed;
  return (
    <span
      className={cn("inline-flex shrink-0", className)}
      data-icon-ability-id={spellId ?? undefined}
      data-art={drawn ? "image" : "fallback"}
    >
      {drawn ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt=""
          width={size}
          height={size}
          onError={onError}
          className="block rounded-sm align-[-3px]"
          style={{ width: size, height: size }}
        />
      ) : (
        <IconFallback size={size} />
      )}
    </span>
  );
}
