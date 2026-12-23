// apps/web/src/components/pull/focus-player.tsx
//
// The focus player: the header's picker over the report's players, and the name the pages highlight rows by. The
// player is `?follow` (lib/focus.ts), which the replay follows too, and is remembered per report. It never hides
// anyone.

"use client";

import { ChevronDownIcon } from "lucide-react";

import { PlayerName } from "@/components/shared/player-name";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useFocusActions, useFocusFollow } from "@/lib/focus";
import { usePlayers } from "@/lib/queries";

/** The focus player's name, or null without one (or when the report has no such player). */
export function useFocusName(code: string): string | null {
  const follow = useFocusFollow();
  const players = usePlayers(code).data?.players;
  return follow === null ? null : (players?.find((p) => p.id === follow)?.name ?? null);
}

export function FocusPlayer({ code }: { code: string }) {
  const follow = useFocusFollow();
  const { setFollow } = useFocusActions();
  const players = [...(usePlayers(code).data?.players ?? [])].sort((a, b) => a.name.localeCompare(b.name));
  const chosen = players.find((p) => p.id === follow) ?? null;
  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" data-testid="focus-player">
          <span className="text-mut">Focus</span>
          {chosen ? (
            <PlayerName name={chosen.name} playerClass={chosen.class_name} />
          ) : (
            <span className="font-medium">Nobody</span>
          )}
          <ChevronDownIcon className="size-3 text-mut" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-[min(60vh,480px)] overflow-y-auto">
        <DropdownMenuRadioGroup
          aria-label="Focus player"
          value={chosen ? String(chosen.id) : ""}
          onValueChange={(value) => setFollow(value ? Number(value) : null)}
        >
          <DropdownMenuRadioItem value="">Nobody</DropdownMenuRadioItem>
          {players.map((p) => (
            <DropdownMenuRadioItem key={p.id} value={String(p.id)}>
              <PlayerName name={p.name} playerClass={p.class_name} />
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
