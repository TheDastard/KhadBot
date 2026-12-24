// apps/web/src/components/deaths/parts.tsx
//
// Names both Deaths pages draw: what struck the killing blow, and a player linked to the page of one of their deaths.

"use client";

import type { ComponentProps } from "react";

import { deathNumber } from "@/components/pull/logic";
import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { PlayerName } from "@/components/shared/player-name";
import type { Sentence, StoryPart } from "@/components/summary/queries";
import { Words } from "@/components/summary/words";
import { cn } from "@/lib/utils";

import type { DeathData } from "./queries";

/** The killer as a part of a sentence, so it links where a story's names do. */
export function Killer({ death }: { death: DeathData }) {
  if (death.killer_name === null) return <span className="text-mut">Unknown</span>;
  const part = {
    text: death.killer_name,
    kind: (death.killer?.kind ?? "text") as StoryPart["kind"],
    id: death.killer?.id ?? null,
    t_ms: null,
    value: null,
  } satisfies StoryPart;
  return <Words sentence={{ parts: [part], refs: [] } satisfies Sentence} />;
}

export function DeathLink({
  death,
  className,
  children,
  ...rest
}: Omit<ComponentProps<typeof TabLink>, "code" | "fight" | "tab" | "subject"> & { death: DeathData }) {
  const { code, fight } = usePull();
  return (
    <TabLink
      {...rest}
      data-death-ref={death.ref}
      code={code}
      fight={fight}
      tab="deaths"
      subject={String(deathNumber(death.ref))}
      className={cn("text-inherit decoration-line hover:decoration-info", className)}
    >
      {children ?? <PlayerName name={death.player.name} code={code} />}
    </TabLink>
  );
}
