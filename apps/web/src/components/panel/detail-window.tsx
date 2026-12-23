// apps/web/src/components/panel/detail-window.tsx
//
// The detail window's frame: the title bar (in the movable form a grip first; Back, Forward, the title, the form
// switch, Close), the row with the view switch and the moment, the view, and the footer's ways out of the window.
// What it shows is the caller's (context-panel.tsx); the frame owns its two forms, where it is, and focus. Both forms
// are Radix's Dialog, `modal` on or off:
//
//   dialog     modal, centred over the dimmed page at every width. Escape, Close and a click on the dimmed page close
//              it. "Pop out" turns it into the inspector.
//   inspector  a window 448 px wide beside the live page: a chip, marker or time pressed there opens in it and keeps
//              focus. It opens clear of what was pressed (placement.ts), and moves off a later press only when it
//              covers that and the reader hasn't moved it themselves. The title bar drags it; arrow keys on the grip
//              move it 16 px (64 with Shift). It never leaves the viewport: near the bottom its body shortens to a
//              minimum, then it stops. Where the reader put it is remembered in this browser (window-settings.ts).
//
// Escape closes the inspector from inside it, from the page's body and from any chip or time on the page; a field, a
// menu, the timeline and the replay keep Escape for themselves.
//
// Focus: a window opened on Replay puts it on Pause, one on Evidence on the title bar's first control. When a press
// inside removes the control pressed, focus goes to the selected view's tab. Closing gives it back to the control that
// opened the window (or last changed it from the page), or, when that is gone, to the same kind of control for the
// same record, else to the open tab.

"use client";

import {
  AppWindowIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  GripVerticalIcon,
  PictureInPicture2Icon,
  XIcon,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";

import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

import { windowOpener } from "./open-request";
import { clampPosition, EDGE_PX, GAP_PX, placeWindow, stayPut, toOffsets, type Box, type Placed, type Point } from "./placement";
import type { WindowMode, WindowView } from "./trail";
import { readPlace, savePlace } from "./window-settings";

// ---------------------------------------------------------------------------
// Where it goes
// ---------------------------------------------------------------------------

/** The top bar's height (components/shared/top-bar.tsx), which scrolls away with the page. */
const TOP_BAR_PX = 57;
const WIDTH_PX = 448;
/**
 * The least height each view is useful at, and the height it would like. Replay's least is its bars and two lines of
 * words (198 px) around a 160 px floor; the floor takes whatever more there is, up to 276 px.
 */
const MIN_PX: Record<WindowView, number> = { replay: 358, evidence: 240 };
const WANT_PX: Record<WindowView, number> = { replay: 474, evidence: 640 };
/** How far an arrow key on the grip moves the inspector, and with Shift. */
const STEP_PX = 16;
const BIG_STEP_PX = 64;

const viewport = () => ({ width: window.innerWidth, height: window.innerHeight });
const widthNow = () => Math.min(WIDTH_PX, window.innerWidth - 2 * EDGE_PX);

function boxOf(el: Element | null | undefined): Box | null {
  if (!el?.isConnected) return null;
  const { left, top, right, bottom } = el.getBoundingClientRect();
  return right > left && bottom > top ? { left, top, right, bottom } : null;
}

/** What the window keeps clear of for a control: its row and the chart it is in, as the page marks them. */
function around(opener: HTMLElement | null) {
  return {
    opener: boxOf(opener),
    row: boxOf(opener?.closest("tr, li, [data-keep-clear='row']")),
    chart: boxOf(opener?.closest("[data-keep-clear='chart']")),
  };
}

const covers = (a: Box | null, b: Box | null) =>
  !!a && !!b && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;

function placeFor(view: WindowView, avoid: ReturnType<typeof around>): Placed {
  const vp = viewport();
  const width = widthNow();
  const bar = Math.max(0, TOP_BAR_PX - window.scrollY);
  return placeWindow({
    ...avoid,
    width,
    min: MIN_PX[view],
    want: WANT_PX[view],
    viewport: vp,
    top: Math.max(EDGE_PX, bar + GAP_PX),
    home: { x: vp.width - width - EDGE_PX, y: bar + EDGE_PX },
    remembered: readPlace(),
  });
}

const ARROWS: Record<string, Point> = {
  ArrowLeft: { x: -1, y: 0 },
  ArrowRight: { x: 1, y: 0 },
  ArrowUp: { x: 0, y: -1 },
  ArrowDown: { x: 0, y: 1 },
};

let clearOf: ((el: HTMLElement) => void) | null = null;

/** Move the open inspector off `el`, unless the reader has put it where it is. */
export function placeWindowClearOf(el: HTMLElement): void {
  clearOf?.(el);
}

// ---------------------------------------------------------------------------
// Focus
// ---------------------------------------------------------------------------

const FRAME = "[data-detail-window]";
/** What opens the window, and so closes it with Escape while it has focus. */
const OPENS = "a[data-ref], [data-time-link], [data-marker]";
/** Parts of the page with an Escape of their own, or where one would surprise. */
const KEEPS_ESCAPE = "[data-slot='pull-timeline'], [data-testid='replay']";

function escapeCloses(frame: HTMLElement | null): boolean {
  const active = document.activeElement;
  if (!active || active === document.body || frame?.contains(active)) return true;
  return !!active.closest(OPENS) && !active.closest(KEEPS_ESCAPE);
}

/** Focus the opener, else a control like it for the same record outside the window, else the open tab. */
function restoreFocus(opener: HTMLElement | null, ref: string | null): void {
  if (opener?.isConnected) {
    opener.focus();
    return;
  }
  const time = opener?.dataset.timeLink;
  const outside = (selector: string, is: (el: HTMLElement) => boolean) =>
    Array.from(document.querySelectorAll<HTMLElement>(selector)).find((el) => is(el) && !el.closest(FRAME));
  const like =
    (time !== undefined &&
      outside("[data-time-link]", (el) => el.dataset.timeLink === time && (el.dataset.timeRef ?? null) === ref)) ||
    (ref !== null && outside("a[data-ref], button[data-ref]", (el) => el.dataset.ref === ref)) ||
    null;
  if (like) like.focus();
  else document.querySelector<HTMLElement>('[data-pull-tabs] [aria-current="page"]')?.focus({ preventScroll: true });
}

// ---------------------------------------------------------------------------
// The frame
// ---------------------------------------------------------------------------

const VIEW_LABEL: Record<WindowView, string> = { replay: "Replay", evidence: "Evidence" };

export interface DetailWindowProps {
  open: boolean;
  mode: WindowMode;
  onMode: (mode: WindowMode) => void;
  title: string;
  /** Changes with the place shown. */
  placeKey: string;
  /** The record shown, for giving focus back. */
  evidenceRef: string | null;
  view: WindowView;
  /** The views this place has; the switch shows with two. */
  views: readonly WindowView[];
  onView: (view: WindowView) => void;
  /** The moment, written at the right of the view row. */
  time?: string | null;
  canBack: boolean;
  canForward: boolean;
  onBack: () => void;
  onForward: () => void;
  onClose: () => void;
  footer?: ReactNode;
  children: ReactNode;
}

export function DetailWindow({
  open,
  mode,
  onMode,
  title,
  placeKey,
  evidenceRef,
  view,
  views,
  onView,
  time = null,
  canBack,
  canForward,
  onBack,
  onForward,
  onClose,
  footer,
  children,
}: DetailWindowProps) {
  const contentRef = useRef<HTMLDivElement>(null);
  const inspector = mode === "inspector";
  const ids = useId();

  // ---- Its place ----------------------------------------------------------
  const [at, setAt] = useState<Placed | null>(null);
  if (!open && at) setAt(null);
  /** The reader moved it since it opened: it stays where they put it. */
  const moved = useRef(false);
  /** What it was last placed for. */
  const placedFor = useRef<HTMLElement | null>(null);
  const live = useRef({ view, at });
  useLayoutEffect(() => {
    live.current = { view, at };
  });

  // Placed as it opens and as it pops out; then looked at again after each press on the page, and for a view that
  // needs more height than the last.
  useLayoutEffect(() => {
    if (!open) {
      moved.current = false;
      placedFor.current = null;
      return;
    }
    if (!inspector) return;
    const opener = windowOpener();
    const { at: now } = live.current;
    const min = MIN_PX[view];
    if (now === null) setAt(placeFor(view, around(opener)));
    else {
      const avoid = around(opener);
      const stays = stayPut(now, { ...avoid, width: widthNow(), min, viewport: viewport() });
      // Over its own row already: the reader scrolled it there, so another view or record leaves the window.
      const scrolledOver = opener === placedFor.current && covers(boxOf(contentRef.current), avoid.row ?? avoid.opener);
      if (moved.current || (!stays && scrolledOver)) setAt(clampPosition(now, widthNow(), min, viewport()));
      else setAt(stays ?? placeFor(view, avoid));
    }
    placedFor.current = opener;
  }, [open, inspector, placeKey, view]);

  // The page around what was pressed can still be loading: a row that grows, or that something above it pushes down,
  // moves the window off it. Scrolling the row under the window is the reader's own doing and leaves it.
  useEffect(() => {
    const opener = open && inspector ? windowOpener() : null;
    const row = opener?.closest("tr, li, [data-keep-clear='row']") ?? opener;
    if (!row || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      const { view: shown, at: now } = live.current;
      if (moved.current || !now) return;
      const avoid = around(opener);
      setAt(stayPut(now, { ...avoid, width: widthNow(), min: MIN_PX[shown], viewport: viewport() }) ?? placeFor(shown, avoid));
    });
    for (let el: Element | null = row; el && el !== document.body; el = el.parentElement) {
      observer.observe(el, { box: "border-box" });
      for (let above = el.previousElementSibling; above; above = above.previousElementSibling) observer.observe(above, { box: "border-box" });
    }
    const stop = () => observer.disconnect();
    window.addEventListener("scroll", stop, { once: true, passive: true });
    return () => {
      window.removeEventListener("scroll", stop);
      stop();
    };
  }, [open, inspector, placeKey]);

  useEffect(() => {
    if (!open || !inspector) return;
    const onResize = () => {
      const { view: shown } = live.current;
      if (moved.current) setAt((p) => p && clampPosition(p, widthNow(), MIN_PX[shown], viewport()));
      else setAt(placeFor(shown, around(windowOpener())));
    };
    const clear = (el: HTMLElement) => {
      if (!moved.current) setAt(placeFor(live.current.view, { opener: null, row: null, chart: boxOf(el) }));
    };
    window.addEventListener("resize", onResize);
    clearOf = clear;
    return () => {
      window.removeEventListener("resize", onResize);
      if (clearOf === clear) clearOf = null;
    };
  }, [open, inspector]);

  const moveTo = (to: (from: Point) => Point) => {
    moved.current = true;
    setAt((p) => clampPosition(to(p ?? { x: 0, y: 0 }), widthNow(), MIN_PX[view], viewport()));
  };
  const remember = useCallback(() => {
    const box = contentRef.current?.getBoundingClientRect();
    const { at: now } = live.current;
    if (box && now) savePlace(toOffsets(now, { width: box.width, height: box.height }, viewport()));
  }, []);

  // Dragging by the title bar (its grip or any part that is not a button).
  const drag = useRef<{ dx: number; dy: number; moved: boolean } | null>(null);
  const dragProps = inspector
    ? {
        onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
          if (event.button !== 0 || !at) return;
          const button = (event.target as Element).closest("button");
          if (button && !button.hasAttribute("data-grip")) return;
          drag.current = { dx: event.clientX - at.x, dy: event.clientY - at.y, moved: false };
          event.currentTarget.setPointerCapture?.(event.pointerId);
          event.preventDefault();
        },
        onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
          const grab = drag.current;
          if (!grab) return;
          grab.moved = true;
          moveTo(() => ({ x: event.clientX - grab.dx, y: event.clientY - grab.dy }));
        },
        onPointerUp: (event: PointerEvent<HTMLDivElement>) => {
          if (drag.current?.moved) remember();
          drag.current = null;
          event.currentTarget.releasePointerCapture?.(event.pointerId);
        },
        onPointerCancel: () => {
          drag.current = null;
        },
      }
    : {};

  const onGripKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const arrow = ARROWS[event.key];
    if (!arrow || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    const step = event.shiftKey ? BIG_STEP_PX : STEP_PX;
    moveTo((from) => ({ x: from.x + arrow.x * step, y: from.y + arrow.y * step }));
  };

  // ---- Focus --------------------------------------------------------------
  const isOpen = useRef(open);
  useLayoutEffect(() => {
    isOpen.current = open;
  }, [open]);
  /** Mounted already since it opened: a change of form mounts the content again. */
  const shown = useRef(false);
  /** The form switch was pressed: focus goes to the title bar, as when the window opens. */
  const switched = useRef(false);
  const switchTo = (next: WindowMode) => {
    switched.current = true;
    onMode(next);
  };
  const closing = useRef<string | null>(null);
  useEffect(() => {
    if (open) closing.current = evidenceRef;
  }, [open, evidenceRef]);

  // Whether focus was last inside: a control that goes with its content leaves focus nowhere.
  const inside = useRef(false);
  useEffect(() => {
    if (!open) return;
    const onMove = (event: Event) => {
      inside.current = event.target instanceof Node && !!contentRef.current?.contains(event.target);
    };
    document.addEventListener("focusin", onMove);
    document.addEventListener("pointerdown", onMove, true);
    return () => {
      document.removeEventListener("focusin", onMove);
      document.removeEventListener("pointerdown", onMove, true);
    };
  }, [open]);
  const focusView = useCallback(() => {
    const frame = contentRef.current;
    const target = frame?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]') ?? frame?.querySelector<HTMLElement>("button:enabled");
    target?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    if (!open || !inside.current || switched.current) return;
    const active = document.activeElement;
    if (!active || active === document.body || active === contentRef.current) focusView();
  });

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const by = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!by) return;
    event.preventDefault();
    const next = views[(views.indexOf(view) + by + views.length) % views.length]!;
    document.getElementById(`${ids}-${next}`)?.focus();
    onView(next);
  };

  const placed: CSSProperties | undefined = inspector
    ? { left: at?.x ?? 0, top: at?.y ?? 0, width: `min(${WIDTH_PX}px, calc(100vw - ${2 * EDGE_PX}px))`, maxHeight: at?.maxHeight, visibility: at ? undefined : "hidden" }
    : undefined;
  const switchable = views.length > 1;

  return (
    <Dialog open={open} modal={!inspector} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent
        ref={contentRef}
        data-testid="context-panel"
        data-mode={mode}
        data-view={view}
        data-detail-window=""
        aria-describedby={undefined}
        onOpenAutoFocus={(event) => {
          const again = shown.current;
          shown.current = true;
          if (again && !switched.current) {
            // Another form because of what was pressed inside.
            event.preventDefault();
            focusView();
          } else if (!again && view === "replay") {
            const play = contentRef.current?.querySelector<HTMLElement>("[data-mini-play]");
            if (play) {
              event.preventDefault();
              play.focus({ preventScroll: true });
            }
          }
          switched.current = false;
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (isOpen.current) return;
          shown.current = false;
          restoreFocus(windowOpener(), closing.current);
        }}
        onEscapeKeyDown={(event) => {
          if (inspector && !escapeCloses(contentRef.current)) event.preventDefault();
        }}
        onInteractOutside={(event) => {
          // The page stays live beside the inspector: clicking or tabbing to it never closes the window.
          if (inspector) event.preventDefault();
        }}
        style={placed}
        className={
          inspector
            ? "flex translate-x-0 translate-y-0 flex-col"
            : "flex max-h-[calc(100vh-128px)] w-[min(964px,calc(100vw-64px))] flex-col"
        }
      >
        <div
          {...dragProps}
          className={cn(
            "flex h-10 shrink-0 items-center gap-1 border-b border-line bg-s2 px-1.5",
            inspector && "cursor-move touch-none select-none",
          )}
        >
          {inspector ? (
            <button
              type="button"
              data-grip=""
              aria-label="Move window"
              title="Move window (drag, or arrow keys)"
              onKeyDown={onGripKey}
              onKeyUp={(event) => {
                if (ARROWS[event.key]) remember();
              }}
              className="inline-flex size-8 shrink-0 cursor-move items-center justify-center rounded-sm text-mut hover:bg-s3 hover:text-ink"
            >
              <GripVerticalIcon className="size-4" strokeWidth={2.2} aria-hidden />
            </button>
          ) : null}
          <TitleBarButton label="Back" disabled={!canBack} onClick={onBack}>
            <ChevronLeftIcon className="size-4" strokeWidth={2.2} aria-hidden />
          </TitleBarButton>
          <TitleBarButton label="Forward" disabled={!canForward} onClick={onForward}>
            <ChevronRightIcon className="size-4" strokeWidth={2.2} aria-hidden />
          </TitleBarButton>
          <DialogTitle className="m-0 min-w-0 flex-1 truncate px-1.5 font-sans text-[13px] font-semibold">{title}</DialogTitle>
          {!inspector ? (
            <TitleBarTextButton label="Pop out" onClick={() => switchTo("inspector")}>
              <PictureInPicture2Icon className="size-3.5" strokeWidth={2.2} aria-hidden />
            </TitleBarTextButton>
          ) : view === "evidence" ? (
            <TitleBarTextButton label="Back to dialog" onClick={() => switchTo("dialog")}>
              <AppWindowIcon className="size-3.5" strokeWidth={2.2} aria-hidden />
            </TitleBarTextButton>
          ) : null}
          <TitleBarButton label="Close" onClick={onClose}>
            <XIcon className="size-3.5" strokeWidth={2.4} aria-hidden />
          </TitleBarButton>
        </div>
        {switchable || time ? (
          <div className="flex h-10 shrink-0 items-center justify-between gap-3 border-b border-line px-3.5">
            {switchable ? (
              <div role="tablist" aria-label="View" className="flex gap-0.5 rounded-sm border border-line bg-s2 p-0.5">
                {views.map((v) => (
                  <button
                    key={v}
                    id={`${ids}-${v}`}
                    type="button"
                    role="tab"
                    aria-selected={v === view}
                    aria-controls={v === view ? `${ids}-panel` : undefined}
                    tabIndex={v === view ? 0 : -1}
                    onClick={() => onView(v)}
                    onKeyDown={onTabKey}
                    className={cn(
                      "h-6 cursor-pointer rounded-sm border-b-2 px-3 text-[13px]",
                      v === view ? "border-acc bg-s3 text-ink" : "border-transparent text-mut hover:text-ink",
                    )}
                  >
                    {VIEW_LABEL[v]}
                  </button>
                ))}
              </div>
            ) : (
              <span className="text-[13px] text-mut">{VIEW_LABEL[view]}</span>
            )}
            {time ? <span className="font-mono text-[13px]" data-testid="window-time">{time}</span> : null}
          </div>
        ) : null}
        <div
          id={`${ids}-panel`}
          {...(switchable ? { role: "tabpanel", "aria-labelledby": `${ids}-${view}` } : {})}
          className={cn("@container flex min-h-0 flex-1 flex-col overflow-y-auto", view === "evidence" && "px-[18px] py-4")}
        >
          {children}
        </div>
        {footer ? <div className="flex h-9 shrink-0 items-center gap-[18px] border-t border-line px-3.5 text-[13px]">{footer}</div> : null}
        <span role="status" className="sr-only">
          {[title, VIEW_LABEL[view], time].filter(Boolean).join(", ")}
        </span>
      </DialogContent>
    </Dialog>
  );
}

function TitleBarButton({
  label,
  disabled,
  onClick,
  children,
}: {
  label: string;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="inline-flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-sm text-ink hover:bg-s3 disabled:cursor-default disabled:text-mut disabled:hover:bg-transparent"
    >
      {children}
    </button>
  );
}

/** A title bar button that shows its label beside its icon (the form switches). */
function TitleBarTextButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-sm px-2 text-xs text-ink hover:bg-s3"
    >
      {children}
      {label}
    </button>
  );
}
