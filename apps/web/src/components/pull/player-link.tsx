// apps/web/src/components/pull/player-link.tsx
//
// A player's name that opens their page of this pull, for records that carry the name alone. The report's players give
// the ID; a name two of them share, or none has (an NPC in a list of sources), stays plain text. Words and rows that
// carry the ID link by it themselves. Never inside another link or a button.

"use client";

import { PlayerName } from "@/components/shared/player-name";
import { usePlayers } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { usePull } from "./pull-context";
import { TabLink } from "./tab-link";

export function PlayerLink({ name, className, nameClass }: { name: string; className?: string; nameClass?: string }) {
  const { code, fight } = usePull();
  const found = usePlayers(code).data?.players.filter((p) => p.name === name) ?? [];
  if (found.length !== 1) return <PlayerName name={name} code={code} className={cn(className, nameClass)} />;
  return (
    <TabLink code={code} fight={fight} tab="players" subject={String(found[0]!.id)} className={cn("text-inherit", className)}>
      <PlayerName name={name} playerClass={found[0]!.class_name} className={nameClass} />
    </TabLink>
  );
}
