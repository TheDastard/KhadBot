// apps/web/src/components/panel/context-panel.tsx
//
// The detail window, which shows the focused ref (`?ref=` in the URL) and is open while a ref is set, except a ref the
// replay selected quietly (open-request.ts), which stays closed until "Open evidence" (or a chip or marker for it)
// opens it. It has two modes, kept in React state and never in the URL, so every open (a reload, a shared link) starts
// as the dialog unless opened as the inspector on request:
//   - dialog: modal, centred over the dimmed page at every width. Escape, Close and a click on the dimmed page close it.
//   - inspector ("Pop out" in the title bar): one non-modal window, 448 px wide, at the viewport's right edge below the
//     top bar. The page stays live: a chip or marker clicked on it opens in the inspector and keeps focus. The title
//     bar's grip (or the bar itself) drags it, arrow keys on the grip move it 16 px (64 with Shift), always keeping the
//     title bar inside the viewport. Escape closes it only while focus is inside it; "Back to dialog" returns.
// A mode switch keeps the ref and the Back list. A zoom action in a view (`useZoomTimeline`, frame.ts) pops a dialog
// out, so the zoomed timeline is visible beside the record. Closing resets the mode and position, and puts focus back
// on what opened the window (or the page element that last opened a ref into the inspector), or, when that is gone,
// on an element carrying the ref as `data-ref` (opening another pull's ref remounts the whole page, window too), else on
// the open tab.
//
// `ContextPanel` owns the data: it fetches the record and hands it to its kind's renderer (registry.tsx). Plan refs show
// "Raid plans aren't available yet" without a request; a ref the API can't resolve shows the API's message. It also
// keeps the window's own Back and Forward list (`Trail`): the refs opened since the window opened, in React state, reset
// when it closes. A chip clicked inside the window replaces its content and adds to the list; Back and Forward set
// `?ref=` with the replace-based focus actions, so they never add browser history.
//
// `DetailWindow` is the frame: the title bar (in the inspector a grip first; Back, Forward, the ref's title, the mode
// switch, Close) and the scrolling body, which is a size container so views can lay out by the window's width. Both
// modes are Radix's Dialog, `modal` on or off. The views know nothing of the frame.

"use client";

import { isApiError } from "@khadbot/api-client";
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
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";

import type { Names } from "@/components/pull/names";
import { usePullContext } from "@/components/pull/use-pull-context";
import { useEvidence } from "@/components/pull/queries";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { useFocusActions, useFocusRef } from "@/lib/focus";
import { requestLimit } from "@/lib/errors";
import { parseRef, type ParsedRef } from "@/lib/refs";
import { cn } from "@/lib/utils";

import { FrameContext } from "./frame";
import { clearOpenRequest, releaseHold, useHeldRef, useOpenRequest, type OpenRequest } from "./open-request";
import { renderEvidence } from "./registry";
import { ErrorView, LoadingView, PlanView } from "./views";

// ---------------------------------------------------------------------------
// The window's own Back and Forward list
// ---------------------------------------------------------------------------

/** The refs opened since the window opened, and which one it shows. */
export interface Trail {
  entries: string[];
  index: number;
}

export const EMPTY_TRAIL: Trail = { entries: [], index: -1 };

/**
 * The trail after the focused ref became `ref`: empty when the window closed; unchanged when it already shows `ref`;
 * moved one step when `ref` is the entry before or after (Back and Forward); otherwise `ref` is added after the current
 * entry, dropping any entries ahead of it. Returns the same object when nothing changed.
 */
export function nextTrail(trail: Trail, ref: string | null): Trail {
  if (!ref) return trail.entries.length ? EMPTY_TRAIL : trail;
  const { entries, index } = trail;
  if (entries[index] === ref) return trail;
  if (entries[index - 1] === ref) return { entries, index: index - 1 };
  if (entries[index + 1] === ref) return { entries, index: index + 1 };
  return { entries: [...entries.slice(0, index + 1), ref], index: index + 1 };
}

// ---------------------------------------------------------------------------
// The data
// ---------------------------------------------------------------------------

/** What opens the window when clicked: evidence chips (links carrying `data-ref`) and timeline markers. */
const OPENS_WINDOW = "a[data-ref], [data-marker]";

export function ContextPanel({ code, fight }: { code: string; fight: number }) {
  const focused = useFocusRef();
  // A ref the replay selected quietly (open-request.ts) keeps the window closed until it is opened on purpose.
  const held = useHeldRef();
  const ref = focused !== null && focused !== held ? focused : null;
  const openRequest = useOpenRequest();
  // The hold ends with another ref, not with none: Back to a page before the selection, then Forward, finds it closed.
  useEffect(() => {
    if (held !== null && focused !== null && focused !== held) releaseHold();
  }, [focused, held]);
  // An evidence chip or a timeline marker always opens the window, even on the ref held closed.
  useEffect(() => {
    if (held === null) return;
    const onClick = (event: MouseEvent) => {
      if (event.target instanceof Element && event.target.closest(OPENS_WINDOW)) releaseHold();
    };
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, [held]);
  const parsedRef = useMemo(() => (ref ? parseRef(ref) : null), [ref]);
  const { setRef } = useFocusActions();
  const evidence = useEvidence(ref);
  // Names come from the pull the ref belongs to, which is the page's pull unless a finding cites another one.
  const owner = parsedRef && parsedRef.kind !== "plan" ? parsedRef : { report: code, fight };
  const context = usePullContext(owner.report, owner.fight);
  const close = () => {
    releaseHold();
    setRef(null);
  };

  const [trail, setTrail] = useState<Trail>(EMPTY_TRAIL);
  const updated = nextTrail(trail, ref);
  if (updated !== trail) setTrail(updated);
  const go = (step: -1 | 1) => {
    const target = updated.entries[updated.index + step];
    if (target) setRef(target);
  };

  // What had focus when the window opened, and the last ref it showed: closing puts focus back there, or on a chip
  // for that ref.
  const opener = useRef<HTMLElement | null>(null);
  const lastRef = useRef<string | null>(null);
  useEffect(() => {
    if (!ref) return;
    lastRef.current = ref;
    // A ref opened from the page while the inspector is open (focus outside the window) makes that element the one
    // closing returns to. In the dialog focus never leaves the window, so this keeps its opener.
    const active = document.activeElement;
    if (active instanceof HTMLElement && active !== document.body && !active.closest(`[${FRAME_ATTR}]`)) {
      opener.current = active;
    }
  }, [ref]);

  let body: ReactNode = null;
  if (!ref) {
    body = null;
  } else if (parsedRef?.kind === "plan") {
    body = <PlanView evidenceRef={ref} />;
  } else if (evidence.isPending) {
    body = <LoadingView />;
  } else if (evidence.isError) {
    const error = evidence.error;
    const unresolvable = isApiError(error) && error.code === "unresolvable_ref";
    body = (
      <ErrorView
        evidenceRef={ref}
        code={isApiError(error) ? error.code : "unexpected_error"}
        message={requestLimit(error)?.body ?? (error instanceof Error ? error.message : "Unexpected error")}
        unresolvable={unresolvable}
        onRetry={() => void evidence.refetch()}
      />
    );
  } else {
    body = renderEvidence(evidence.data, {
      evidenceRef: ref,
      code: owner.report,
      fight: owner.fight,
      names: context.names,
    });
  }

  return (
    <DetailWindow
      open={ref !== null}
      openRequest={openRequest}
      title={parsedRef ? windowTitle(parsedRef, context.names) : (ref ?? "")}
      canBack={updated.index > 0}
      canForward={updated.index < updated.entries.length - 1}
      onBack={() => go(-1)}
      onForward={() => go(1)}
      onClose={close}
      onOpened={() => {
        const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        opener.current = active && active !== document.body ? active : null;
      }}
      onClosed={(content) => {
        const closing = lastRef.current;
        const target = opener.current;
        opener.current = null;
        lastRef.current = null;
        if (closing) restoreFocus(target, closing, content);
      }}
    >
      {body}
    </DetailWindow>
  );
}

/** The title bar's text: the ref's kind and name ("Mechanic · Caustic waves", "Death 2"). */
export function windowTitle(ref: ParsedRef, names: Names): string {
  switch (ref.kind) {
    case "death":
      return `Death ${ref.n}`;
    case "mech":
      return `Mechanic · ${names.mechanic(ref.key)}`;
    case "cd":
      return `Cooldown · ${names.spell(ref.spellId)} · ${ref.n}`;
    case "win":
      return `Damage window · ${names.window(ref.key)} · ${ref.n}`;
    case "burn":
      return `Burn window · ${names.burn(ref.key)} · ${ref.n}`;
    case "event":
      return `Event ${ref.n}`;
    case "pull":
      return "Pull summary";
    case "plan":
      return "Raid plan";
  }
}

/**
 * Focus the element that opened the window, or failing that a chip outside the window for the ref being closed, or the
 * open tab when the window outlived both (it stays open across tabs).
 */
function restoreFocus(opener: HTMLElement | null, closing: string, frame: HTMLElement | null): void {
  if (opener?.isConnected) {
    opener.focus();
    return;
  }
  const chip = Array.from(document.querySelectorAll<HTMLElement>("[data-ref]")).find(
    (el) => el.dataset.ref === closing && !frame?.contains(el),
  );
  if (chip) chip.focus();
  else document.querySelector<HTMLElement>('[data-pull-tabs] [aria-current="page"]')?.focus({ preventScroll: true });
}

// ---------------------------------------------------------------------------
// The frame
// ---------------------------------------------------------------------------

/** How the window shows: a modal dialog over the dimmed page, or the non-modal inspector beside the live page. */
export type WindowMode = "dialog" | "inspector";

export interface Point {
  x: number;
  y: number;
}

/** Marks the window's element, so focus inside it can be told from focus on the page. */
const FRAME_ATTR = "data-detail-window";
/** The top bar's height (components/shared/top-bar.tsx); the inspector opens below it. */
const TOP_BAR_PX = 57;
/** The title bar's height, which stays inside the viewport however the inspector is moved. */
const TITLE_BAR_PX = 40;
/** The inspector's gap from the viewport's right edge and the top bar. */
const EDGE_PX = 16;
/** How far an arrow key on the grip moves the inspector, and with Shift. */
const STEP_PX = 16;
const BIG_STEP_PX = 64;

/** `p` moved the least so a window `width` wide keeps its whole title bar inside the viewport. */
export function clampPosition(p: Point, width: number, viewport: { width: number; height: number }): Point {
  return {
    x: Math.min(Math.max(0, p.x), Math.max(0, viewport.width - width)),
    y: Math.min(Math.max(0, p.y), Math.max(0, viewport.height - TITLE_BAR_PX)),
  };
}

const viewport = () => ({ width: window.innerWidth, height: window.innerHeight });

const ARROWS: Record<string, Point> = {
  ArrowLeft: { x: -1, y: 0 },
  ArrowRight: { x: 1, y: 0 },
  ArrowUp: { x: 0, y: -1 },
  ArrowDown: { x: 0, y: 1 },
};

function DetailWindow({
  open,
  openRequest = null,
  title,
  canBack,
  canForward,
  onBack,
  onForward,
  onClose,
  onOpened,
  onClosed,
  children,
}: {
  open: boolean;
  /** A request to open in a mode (open-request.ts); a plain open starts as the dialog. */
  openRequest?: OpenRequest | null;
  title: string;
  canBack: boolean;
  canForward: boolean;
  onBack: () => void;
  onForward: () => void;
  onClose: () => void;
  /** Called as the window opens, before it moves focus. */
  onOpened: () => void;
  /** Called after the window closed, with its element, to put focus back. */
  onClosed: (content: HTMLElement | null) => void;
  children: ReactNode;
}) {
  const contentRef = useRef<HTMLDivElement>(null);
  // The mode and the inspector's position live here, in memory: each open starts as a dialog where the inspector
  // has not been moved.
  const [mode, setMode] = useState<WindowMode>("dialog");
  const [pos, setPos] = useState<Point | null>(null);
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setMode(openRequest?.mode ?? "dialog");
      setPos(null);
    }
  }
  const inspector = mode === "inspector";

  // Switching modes remounts Radix's content (modal and non-modal are different components): its unmount must not
  // put focus back on the page, and its mount must not record a new opener.
  const switching = useRef(false);
  const isOpen = useRef(open);
  useLayoutEffect(() => {
    isOpen.current = open;
  }, [open]);
  const switchTo = useCallback((next: WindowMode) => {
    switching.current = true;
    setMode(next);
  }, []);
  // A request is taken as the window opens (above), then cleared. An open window needs none: the inspector already
  // is one, and behind the modal dialog nothing on the page can ask.
  useEffect(() => {
    if (openRequest && open) clearOpenRequest();
  }, [openRequest, open]);
  const frame = useMemo(
    () => ({ onZoom: () => (inspector ? undefined : switchTo("inspector")) }),
    [inspector, switchTo],
  );

  // Moves start from the last position set, or from where the browser placed the window before it was moved.
  const rect = () => contentRef.current?.getBoundingClientRect();
  const moveTo = (to: (from: Point) => Point) =>
    setPos((p) => {
      const box = rect();
      return clampPosition(to(p ?? { x: box?.left ?? 0, y: box?.top ?? 0 }), box?.width ?? 0, viewport());
    });

  // A narrower viewport pulls a moved inspector back inside it.
  const moved = inspector && pos !== null;
  useEffect(() => {
    if (!moved) return;
    const onResize = () => {
      const w = contentRef.current?.getBoundingClientRect().width ?? 0;
      setPos((p) => (p ? clampPosition(p, w, viewport()) : p));
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [moved]);

  // Dragging by the title bar (its grip or any part that is not a button).
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const dragProps = inspector
    ? {
        onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
          if (event.button !== 0) return;
          const button = (event.target as Element).closest("button");
          if (button && !button.hasAttribute("data-grip")) return;
          const start = pos ?? { x: rect()?.left ?? 0, y: rect()?.top ?? 0 };
          drag.current = { dx: event.clientX - start.x, dy: event.clientY - start.y };
          event.currentTarget.setPointerCapture?.(event.pointerId);
          event.preventDefault();
        },
        onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
          const grab = drag.current;
          if (grab) moveTo(() => ({ x: event.clientX - grab.dx, y: event.clientY - grab.dy }));
        },
        onPointerUp: (event: PointerEvent<HTMLDivElement>) => {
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

  const placed: CSSProperties | undefined = inspector
    ? pos
      ? { left: pos.x, top: pos.y, right: "auto" }
      : { left: "auto", top: TOP_BAR_PX + EDGE_PX, right: EDGE_PX }
    : undefined;

  return (
    <Dialog open={open} modal={!inspector} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent
        ref={contentRef}
        data-testid="context-panel"
        data-mode={mode}
        data-detail-window=""
        aria-describedby={undefined}
        onOpenAutoFocus={() => {
          // After a switch Radix focuses the first control in the title bar.
          if (switching.current) switching.current = false;
          else onOpened();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (!isOpen.current) onClosed(contentRef.current);
        }}
        onEscapeKeyDown={(event) => {
          // The inspector answers Escape only from inside; on the page, Escape is the page's (the timeline's).
          if (inspector && !contentRef.current?.contains(document.activeElement)) event.preventDefault();
        }}
        onInteractOutside={(event) => {
          // The page stays live beside the inspector: clicking or tabbing to it never closes the window.
          if (inspector) event.preventDefault();
        }}
        style={placed}
        className={
          inspector
            ? "flex max-h-[calc(100vh-96px)] w-[min(448px,calc(100vw-32px))] translate-x-0 translate-y-0 flex-col"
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
          <DialogTitle className="m-0 min-w-0 flex-1 truncate px-1.5 text-[13px] font-semibold">{title}</DialogTitle>
          {inspector ? (
            <TitleBarTextButton label="Back to dialog" onClick={() => switchTo("dialog")}>
              <AppWindowIcon className="size-3.5" strokeWidth={2.2} aria-hidden />
            </TitleBarTextButton>
          ) : (
            <TitleBarTextButton label="Pop out" onClick={() => switchTo("inspector")}>
              <PictureInPicture2Icon className="size-3.5" strokeWidth={2.2} aria-hidden />
            </TitleBarTextButton>
          )}
          <TitleBarButton label="Close" onClick={onClose}>
            <XIcon className="size-3.5" strokeWidth={2.4} aria-hidden />
          </TitleBarButton>
        </div>
        <div className="@container min-h-0 flex-1 overflow-y-auto px-[18px] py-4">
          <FrameContext.Provider value={frame}>{children}</FrameContext.Provider>
        </div>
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

/** A title bar button that shows its label beside its icon (the mode switches). */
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
