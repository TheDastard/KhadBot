// apps/web/src/components/raids/character/encounter-select.tsx
//
// The character search's Encounter field: a select-only combobox (ARIA's pattern: a button names the choice and keeps
// focus, aria-activedescendant names the active option) over "Any encounter" and the sections `encounterSections`
// builds. Each season is a heading with its expansion ("Midnight: Season 2"); under it each raid the game lists, a lair
// tagged "Lair", with its bosses in Dungeon Journal order. A native select can't nest headings, hence the custom list.
// Arrow keys, Home and End move; Enter or Space chooses; Escape closes; typing jumps to the next name that starts so.

"use client";

import { CheckIcon, ChevronDownIcon } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { cn } from "@/lib/utils";

import { encounterSections, useEncounterList, type KnownEncounter } from "./encounters";

interface EncounterSelectProps {
  id: string;
  value: string;
  onChange: (value: string) => void;
  /** The encounters seen in this visit's searches. */
  known: KnownEncounter[];
  /** The encounter the URL names, offered even when nothing else does. */
  selected: number | null;
}

interface Choice {
  value: string;
  name: string;
}

const ANY: Choice = { value: "", name: "Any encounter" };
const TYPEAHEAD_RESET_MS = 700;

export function EncounterSelect({ id, value, onChange, known, selected }: EncounterSelectProps) {
  const list = useEncounterList();
  const sections = useMemo(() => encounterSections(list.data, known, selected), [list.data, known, selected]);
  const choices = useMemo<Choice[]>(
    () => [ANY, ...sections.flatMap((s) => s.raids.flatMap((r) => r.encounters.map((e) => ({ value: String(e.id), name: e.name }))))],
    [sections],
  );
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const typed = useRef({ text: "", at: 0 });
  const chosen = Math.max(
    0,
    choices.findIndex((c) => c.value === value),
  );
  const optionId = (index: number) => `${id}-opt-${index}`;

  useEffect(() => {
    if (!open) return;
    document.getElementById(optionId(active))?.scrollIntoView?.({ block: "nearest" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, open]);

  function show() {
    setActive(chosen);
    setOpen(true);
  }

  function pick(index: number) {
    const choice = choices[index];
    if (choice) onChange(choice.value);
    setOpen(false);
  }

  function jumpTo(key: string) {
    const now = Date.now();
    const text = (now - typed.current.at > TYPEAHEAD_RESET_MS ? "" : typed.current.text) + key.toLowerCase();
    typed.current = { text, at: now };
    const from = open ? active : chosen;
    // One letter, or the same letter again, steps to the next name that starts with it; other letters narrow from the
    // current one.
    const cycling = [...text].every((c) => c === text[0]);
    const prefix = cycling ? text[0]! : text;
    const step = cycling ? 1 : 0;
    for (let i = 0; i < choices.length; i++) {
      const at = (from + step + i) % choices.length;
      if (choices[at]!.name.toLowerCase().startsWith(prefix)) {
        setActive(at);
        if (!open) setOpen(true);
        return;
      }
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const last = choices.length - 1;
    const move = (to: number) => {
      event.preventDefault();
      if (!open) show();
      else setActive(Math.min(Math.max(to, 0), last));
    };
    switch (event.key) {
      case "ArrowDown":
        return move(active + 1);
      case "ArrowUp":
        return move(active - 1);
      case "Home":
        return move(0);
      case "End":
        return move(last);
      case "Enter":
      case " ":
        event.preventDefault();
        if (open) pick(active);
        else show();
        return;
      case "Escape":
        if (open) {
          event.preventDefault();
          setOpen(false);
        }
        return;
      case "Tab":
        setOpen(false);
        return;
      default:
        if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
          event.preventDefault();
          jumpTo(event.key);
        }
    }
  }

  let at = 0; // the running option index while the sections render
  const option = (choice: Choice, indent: boolean) => {
    const index = at++;
    const isActive = open && index === active;
    const isChosen = index === chosen;
    return (
      <div
        key={choice.value || "any"}
        id={optionId(index)}
        role="option"
        aria-selected={isChosen}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => pick(index)}
        onMouseMove={() => setActive(index)}
        className={cn(
          "flex min-h-9 cursor-pointer items-center justify-between gap-2 py-2 pr-3",
          indent ? "pl-6" : "pl-3",
          isActive && "bg-infot shadow-[inset_3px_0_0_var(--info)]",
        )}
      >
        <span className={cn(isChosen && "font-semibold")}>{choice.name}</span>
        {isChosen ? <CheckIcon className="size-4 shrink-0 text-info" aria-hidden /> : null}
      </div>
    );
  };

  return (
    <div className="relative">
      <button
        id={id}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={open ? optionId(active) : undefined}
        aria-busy={list.isPending ? true : undefined}
        onClick={() => (open ? setOpen(false) : show())}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
        className={cn(
          "flex min-h-10 w-full cursor-pointer items-center justify-between gap-2 rounded-sm border bg-s2 py-2 pr-2.5 pl-3 text-left text-sm text-ink",
          open ? "border-info" : "border-line",
        )}
      >
        <span className="truncate">{choices[chosen]?.name ?? ANY.name}</span>
        <ChevronDownIcon className="size-4 shrink-0 text-mut" aria-hidden />
      </button>
      <div
        id={listId}
        role="listbox"
        aria-label="Encounters"
        hidden={!open}
        data-testid="encounter-listbox"
        className="absolute top-full right-0 left-0 z-20 mt-1 max-h-[360px] min-w-[280px] overflow-y-auto rounded-sm border border-line bg-s1 py-1 text-sm shadow-[0_8px_24px_rgba(0,0,0,0.22)]"
      >
        {option(ANY, false)}
        {sections.map((section, si) => (
          <div key={section.heading ?? `loose-${si}`} role="presentation">
            {section.heading ? (
              <div
                role="presentation"
                className="mt-1 border-t border-line px-3 pt-2 pb-1 text-[11px] leading-tight font-semibold tracking-[0.06em] text-mut uppercase"
              >
                {section.heading}
              </div>
            ) : null}
            {section.raids.map((raid, ri) => {
              const label = [section.heading, raid.name].filter(Boolean).join(", ") || "Encounters";
              return (
                <div key={raid.name ?? `raid-${ri}`} role="group" aria-label={label}>
                  {raid.name ? (
                    <div role="presentation" className="flex items-center gap-2 px-3 pt-1.5 pb-0.5 font-medium text-ink">
                      <span>{raid.name}</span>
                      {raid.lair ? (
                        <span className="rounded-sm bg-infot px-1.5 text-[11px] font-medium text-info">Lair</span>
                      ) : null}
                    </div>
                  ) : null}
                  {raid.encounters.map((e) => option({ value: String(e.id), name: e.name }, raid.name !== null))}
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
