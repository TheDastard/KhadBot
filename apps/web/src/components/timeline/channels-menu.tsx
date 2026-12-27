// apps/web/src/components/timeline/channels-menu.tsx
//
// The timeline's channel controls: the preset buttons (Mechanics, Survival, Damage, Everything, Custom) and the
// Channels list, beside the chart where there is room for it and in a popover where there isn't: every channel top to bottom with a drag handle, a checkbox, its name and a one-line
// note (pull-specific counts from the chart, a fixed fallback otherwise), and up and down buttons. Rows reorder by
// dragging the handle (native pointer events) or by keyboard: the buttons, or Alt+↑ / Alt+↓ on a row's checkbox.
// The settings live in channels.ts and use-timeline-layout.ts; these components only show them and call the actions.

"use client";

import { ChevronDownIcon, ChevronUpIcon, GripVerticalIcon, SlidersHorizontalIcon, XIcon } from "lucide-react";
import {
  memo,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

import {
  CHANNEL_BY_ID,
  PRESET_BY_ID,
  PRESET_CHOICES,
  DEFAULT_PRESET,
  SELECTABLE_CHANNELS,
  isLocked,
  type ChannelActions,
  type ChannelId,
  type ChannelSettings,
  type PresetId,
} from "./channels";

/** One-line notes per channel for this pull ("19 casts", "11 players"); a channel without one shows its fallback. */
export type ChannelNotes = Partial<Record<ChannelId, string>>;

/** The note a row shows: a locked channel always says why it is locked. */
export function channelNote(id: ChannelId, notes?: ChannelNotes): string {
  const channel = CHANNEL_BY_ID[id];
  if (channel.locked) return channel.note;
  return notes?.[id] ?? channel.note;
}

// ---------------------------------------------------------------------------------------------------------------------
// Preset buttons
// ---------------------------------------------------------------------------------------------------------------------

export function PresetButtons({ preset, onPick }: { preset: PresetId; onPick: (id: PresetId) => void }) {
  return (
    <div role="group" aria-label="Channel preset" className="flex flex-wrap gap-0.5 rounded-sm border border-line bg-s1 p-[3px]">
      {PRESET_CHOICES.map((choice) => {
        const pressed = choice.id === preset;
        return (
          <button
            key={choice.id}
            type="button"
            aria-pressed={pressed}
            title={choice.description}
            onClick={() => onPick(choice.id)}
            className={cn(
              "cursor-pointer rounded-sm px-2.5 py-1 text-xs transition-colors",
              pressed ? "bg-s3 text-ink" : "text-mut hover:bg-s2 hover:text-ink",
            )}
          >
            {choice.name}
          </button>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------------------------------------------------
// The channel list (the panel's and the popover's body)
// ---------------------------------------------------------------------------------------------------------------------

type Drag = { id: ChannelId; target: number };
type FocusTarget = { id: ChannelId; part: "up" | "down" | "check" };

/** Where a dragged row lands: after every other row whose middle is above the pointer. */
export function dropIndex(middles: readonly number[], from: number, pointerY: number): number {
  return middles.filter((middle, index) => index !== from && middle < pointerY).length;
}

function previewOrder(order: readonly ChannelId[], drag: Drag | null): readonly ChannelId[] {
  if (!drag) return order;
  const rest = order.filter((id) => id !== drag.id);
  rest.splice(drag.target, 0, drag.id);
  return rest;
}

export function ChannelList({
  settings,
  actions,
  notes,
  saved = true,
}: {
  settings: ChannelSettings;
  actions: Pick<ChannelActions, "toggle" | "move" | "moveTo" | "reset">;
  notes?: ChannelNotes;
  /** Whether changes are saved as they are made; not while a link's preset is shown. */
  saved?: boolean;
}) {
  const listRef = useRef<HTMLUListElement>(null);
  const middles = useRef<number[]>([]);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const focusAfter = useRef<FocusTarget | null>(null);
  const order = previewOrder(settings.order, drag);
  const total = settings.order.length;

  // A moved row's control keeps focus; at the top or bottom, where its button turns off, the other button takes it.
  useLayoutEffect(() => {
    const target = focusAfter.current;
    if (!target) return;
    focusAfter.current = null;
    const row = listRef.current?.querySelector<HTMLElement>(`[data-channel="${target.id}"]`);
    const pick = (part: FocusTarget["part"]) => row?.querySelector<HTMLElement>(`[data-part="${part}"]`);
    let el = pick(target.part);
    if (el instanceof HTMLButtonElement && el.disabled) el = pick(target.part === "up" ? "down" : "up");
    el?.focus();
  }, [settings.order]);

  const announce = (id: ChannelId, index: number) =>
    setAnnouncement(`${CHANNEL_BY_ID[id].name} moved to ${index + 1} of ${total}`);

  const moveBy = (id: ChannelId, delta: -1 | 1, part: FocusTarget["part"]) => {
    const index = settings.order.indexOf(id) + delta;
    if (index < 0 || index >= total) return;
    focusAfter.current = { id, part };
    actions.move(id, delta);
    announce(id, index);
  };

  const onHandleDown = (id: ChannelId) => (event: ReactPointerEvent<HTMLElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    const rows = settings.order.map((rowId) =>
      listRef.current?.querySelector<HTMLElement>(`[data-channel="${rowId}"]`)?.getBoundingClientRect(),
    );
    middles.current = rows.map((rect) => (rect ? rect.top + rect.height / 2 : 0));
    setDrag({ id, target: settings.order.indexOf(id) });
  };

  const onHandleMove = (event: ReactPointerEvent<HTMLElement>) => {
    if (!drag) return;
    const target = dropIndex(middles.current, settings.order.indexOf(drag.id), event.clientY);
    if (target !== drag.target) setDrag({ ...drag, target });
  };

  const onHandleUp = () => {
    if (!drag) return;
    setDrag(null);
    if (drag.target !== settings.order.indexOf(drag.id)) {
      actions.moveTo(drag.id, drag.target);
      announce(drag.id, drag.target);
    }
  };

  const onListKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (drag && event.key === "Escape") {
      event.stopPropagation();
      setDrag(null);
    }
  };

  return (
    <div className="w-full py-2" onKeyDown={onListKeyDown}>
      <div
        id="channel-list-heading"
        className="px-3.5 pt-1.5 pb-2 font-mono text-[10.5px] leading-none font-medium tracking-[.08em] text-mut uppercase"
      >
        Rows, top to bottom
      </div>
      <ul ref={listRef} aria-labelledby="channel-list-heading" className="m-0 list-none p-0">
        {order.map((id, index) => {
          const channel = CHANNEL_BY_ID[id];
          const locked = isLocked(id);
          const checkId = `channel-${id}`;
          const dragging = drag?.id === id;
          return (
            <li
              key={id}
              data-channel={id}
              data-dragging={dragging ? "" : undefined}
              className={cn(
                "flex items-center gap-2 border-t border-line py-1 pr-2.5 pl-2",
                dragging && "relative z-10 bg-s2 shadow-[0_8px_20px_rgba(0,0,0,.28)]",
              )}
            >
              <span
                aria-hidden
                data-part="handle"
                onPointerDown={onHandleDown(id)}
                onPointerMove={onHandleMove}
                onPointerUp={onHandleUp}
                onPointerCancel={() => setDrag(null)}
                className={cn("flex shrink-0 touch-none text-mut", dragging ? "cursor-grabbing" : "cursor-grab")}
              >
                <GripVerticalIcon className="size-4" />
              </span>
              <input
                id={checkId}
                type="checkbox"
                data-part="check"
                checked={settings.enabled.includes(id)}
                disabled={locked}
                onChange={() => actions.toggle(id)}
                onKeyDown={(event) => {
                  if (!event.altKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) return;
                  event.preventDefault();
                  moveBy(id, event.key === "ArrowUp" ? -1 : 1, "check");
                }}
                className="m-0 size-3.5 shrink-0 cursor-pointer accent-acc disabled:cursor-not-allowed"
              />
              <label
                htmlFor={checkId}
                className={cn("min-w-0 flex-1 text-[13px]", locked ? "text-mut" : "cursor-pointer text-ink")}
              >
                {channel.name}
                <span className="block truncate text-[11px] text-mut">{channelNote(id, notes)}</span>
              </label>
              <MoveButton
                part="up"
                label={`Move ${channel.name} up`}
                disabled={!drag && index === 0}
                onClick={() => moveBy(id, -1, "up")}
              />
              <MoveButton
                part="down"
                label={`Move ${channel.name} down`}
                disabled={!drag && index === order.length - 1}
                onClick={() => moveBy(id, 1, "down")}
              />
            </li>
          );
        })}
      </ul>
      <div className="flex items-center justify-between border-t border-line px-3.5 pt-2.5 pb-1 text-xs text-mut">
        <span>{saved ? "Saved in this browser" : "Not saved unless you keep this layout"}</span>
        <Button type="button" variant="link" className="min-h-0 p-0 text-xs" onClick={actions.reset}>
          Reset to {PRESET_BY_ID[DEFAULT_PRESET].name}
        </Button>
      </div>
      <div role="status" aria-live="polite" className="sr-only">
        {announcement}
      </div>
    </div>
  );
}

function MoveButton({
  part,
  label,
  disabled,
  onClick,
}: {
  part: "up" | "down";
  label: string;
  disabled: boolean;
  onClick: () => void;
}) {
  const Icon = part === "up" ? ChevronUpIcon : ChevronDownIcon;
  return (
    <button
      type="button"
      data-part={part}
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="flex size-6 shrink-0 cursor-pointer items-center justify-center rounded-sm text-mut hover:bg-s3 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
    >
      <Icon className="size-3.5" aria-hidden />
    </button>
  );
}

// ---------------------------------------------------------------------------------------------------------------------
// The controls the chart mounts
// ---------------------------------------------------------------------------------------------------------------------

/** The panel's width, and the gap between it and the chart, px. */
export const PANEL_PX = 300;
export const PANEL_GAP_PX = 16;
const PANEL_ID = "timeline-channels";

/**
 * The preset buttons and the Channels button, which opens the list beside the chart (`ChannelsPanel`, drawn by the
 * chart) or, with no room for that, in a popover. Picking Custom opens it.
 */
export const ChannelControls = memo(function ChannelControls({
  settings,
  actions,
  notes,
  saved = true,
  open,
  onOpenChange,
  beside,
}: {
  settings: ChannelSettings;
  actions: ChannelActions;
  notes?: ChannelNotes;
  saved?: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Whether the chart has room for the list beside it. */
  beside: boolean;
}) {
  const label = (
    <>
      <SlidersHorizontalIcon className="size-3.5 text-mut" aria-hidden />
      Channels
      <span className="font-mono text-[11px] text-mut">
        {settings.enabled.length} of {SELECTABLE_CHANNELS.length}
      </span>
    </>
  );
  return (
    <div className="flex flex-wrap items-center gap-2">
      <PresetButtons
        preset={settings.preset}
        onPick={(id) => {
          actions.pickPreset(id);
          if (id === "custom") onOpenChange(true);
        }}
      />
      {beside ? (
        <Button
          type="button"
          variant="secondary"
          size="sm"
          aria-expanded={open}
          aria-controls={open ? PANEL_ID : undefined}
          data-channels-button=""
          onClick={() => onOpenChange(!open)}
        >
          {label}
        </Button>
      ) : (
        <Popover open={open} onOpenChange={onOpenChange}>
          <PopoverTrigger asChild>
            <Button type="button" variant="secondary" size="sm">
              {label}
            </Button>
          </PopoverTrigger>
          {/* As tall as the window leaves it: the button can sit halfway down the screen. */}
          <PopoverContent
            align="start"
            aria-label="Channels"
            className="max-h-(--radix-popover-content-available-height) w-[360px] overflow-y-auto p-0"
          >
            <ChannelList settings={settings} actions={actions} notes={notes} saved={saved} />
          </PopoverContent>
        </Popover>
      )}
    </div>
  );
});

/**
 * The channel list beside the chart, so the rows it changes stay in sight. It takes focus as it opens; Escape and Close
 * give it back to the Channels button.
 */
export function ChannelsPanel({ onClose, ...list }: ComponentProps<typeof ChannelList> & { onClose: () => void }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("input:enabled")?.focus({ preventScroll: true });
  }, []);
  const close = () => {
    onClose();
    document.querySelector<HTMLElement>("[data-channels-button]")?.focus({ preventScroll: true });
  };
  return (
    <section
      ref={ref}
      id={PANEL_ID}
      aria-label="Channels"
      onKeyDown={(event) => {
        if (event.key === "Escape") close();
      }}
      className="sticky top-4 shrink-0 self-start rounded-sm border border-line bg-s1"
      style={{ width: PANEL_PX }}
    >
      <button
        type="button"
        aria-label="Close channels"
        onClick={close}
        className="absolute top-1.5 right-2.5 z-10 flex size-6 cursor-pointer items-center justify-center rounded-sm text-mut hover:bg-s3 hover:text-ink"
      >
        <XIcon className="size-3.5" aria-hidden />
      </button>
      <ChannelList {...list} />
    </section>
  );
}
