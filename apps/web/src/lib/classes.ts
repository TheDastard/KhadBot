// apps/web/src/lib/classes.ts
//
// Player classes as the players route names them (`Player.class_name`, from the report actors' subType): the one list
// of them, each with its colour token (--cls-<class> in styles/globals.css) as the DOM's class names and the canvas's
// token name, and the class in words. An unknown or missing class has no colour: the caller's own shows. The class
// names are written out whole, since Tailwind only builds the ones it can read in the source.

import type { Schema } from "@khadbot/api-client";

export type PlayerClass = NonNullable<Schema<"Player">["class_name"]>;

const COLOURS: Record<PlayerClass, { text: string; fill: string }> = {
  DeathKnight: { text: "text-cls-deathknight", fill: "bg-cls-deathknight" },
  DemonHunter: { text: "text-cls-demonhunter", fill: "bg-cls-demonhunter" },
  Druid: { text: "text-cls-druid", fill: "bg-cls-druid" },
  Evoker: { text: "text-cls-evoker", fill: "bg-cls-evoker" },
  Hunter: { text: "text-cls-hunter", fill: "bg-cls-hunter" },
  Mage: { text: "text-cls-mage", fill: "bg-cls-mage" },
  Monk: { text: "text-cls-monk", fill: "bg-cls-monk" },
  Paladin: { text: "text-cls-paladin", fill: "bg-cls-paladin" },
  Priest: { text: "text-cls-priest", fill: "bg-cls-priest" },
  Rogue: { text: "text-cls-rogue", fill: "bg-cls-rogue" },
  Shaman: { text: "text-cls-shaman", fill: "bg-cls-shaman" },
  Warlock: { text: "text-cls-warlock", fill: "bg-cls-warlock" },
  Warrior: { text: "text-cls-warrior", fill: "bg-cls-warrior" },
};

export const PLAYER_CLASSES = Object.keys(COLOURS) as PlayerClass[];

function colours(playerClass: string | null | undefined) {
  return playerClass ? (COLOURS as Record<string, (typeof COLOURS)[PlayerClass] | undefined>)[playerClass] : undefined;
}

/** The text colour class of a player class, or "" when the class is unknown. */
export function classTextClass(playerClass: string | null | undefined): string {
  return colours(playerClass)?.text ?? "";
}

/** The background colour class of a player class, or "" when the class is unknown. */
export function classFillClass(playerClass: string | null | undefined): string {
  return colours(playerClass)?.fill ?? "";
}

/** The colour token's name, without the dashes ("cls-deathknight"), for a style or the canvas's palette. */
export function classToken(playerClass: string): string {
  return `cls-${playerClass.toLowerCase()}`;
}

/** "DeathKnight" -> "Death Knight"; null without a class. */
export function classWords(playerClass: string | null): string | null {
  return playerClass ? playerClass.replace(/([a-z])([A-Z])/g, "$1 $2") : null;
}
