// apps/web/src/components/panel/context-panel.tsx
//
// The detail window: a modal dialog, centred over the dimmed page at every width, that shows the focused ref (`?ref=`
// in the URL). It is open while a ref is set; Close, Escape and a click on the dimmed page clear the ref and put focus
// back on what opened it (the chip, rail row or marker that was focused), or, when that is gone, on an element
// carrying the ref as `data-ref`: opening another pull's ref remounts the whole page, window too.
//
// `ContextPanel` owns the data: it fetches the record and hands it to its kind's renderer (registry.tsx). Plan refs show
// "Raid plans aren't available yet" without a request; a ref the API can't resolve shows the API's message. It also
// keeps the window's own Back and Forward list (`Trail`): the refs opened since the window opened, in React state, reset
// when it closes. A chip clicked inside the window replaces its content and adds to the list; Back and Forward set
// `?ref=` with the replace-based focus actions, so they never add browser history.
//
// `DetailWindow` is the frame: the title bar (Back, Forward, the ref's title, Close) and the scrolling body, which is a
// size container so views can lay out by the window's width. Only its outer container knows it is a modal dialog, so
// another mode can wrap the same title bar and body. The views know nothing of the frame.

"use client";

import { isApiError } from "@khadbot/api-client";
import { ChevronLeftIcon, ChevronRightIcon, XIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import type { Names } from "@/components/pull/names";
import { usePullContext } from "@/components/pull/use-pull-context";
import { useEvidence } from "@/components/pull/queries";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { useFocusActions, useFocusRef } from "@/lib/focus";
import { requestLimit } from "@/lib/errors";
import { parseRef, type ParsedRef } from "@/lib/refs";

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

export function ContextPanel({ code, fight }: { code: string; fight: number }) {
  const ref = useFocusRef();
  const parsedRef = useMemo(() => (ref ? parseRef(ref) : null), [ref]);
  const { setRef } = useFocusActions();
  const evidence = useEvidence(ref);
  // Names come from the pull the ref belongs to, which is the page's pull unless a finding cites another one.
  const owner = parsedRef && parsedRef.kind !== "plan" ? parsedRef : { report: code, fight };
  const context = usePullContext(owner.report, owner.fight);
  const close = () => setRef(null);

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
    if (ref) lastRef.current = ref;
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
    case "event":
      return `Event ${ref.n}`;
    case "pull":
      return "Pull summary";
    case "plan":
      return "Raid plan";
  }
}

/** Focus the element that opened the window, or failing that a chip outside the window for the ref being closed. */
function restoreFocus(opener: HTMLElement | null, closing: string, frame: HTMLElement | null): void {
  if (opener?.isConnected) {
    opener.focus();
    return;
  }
  const chip = Array.from(document.querySelectorAll<HTMLElement>("[data-ref]")).find(
    (el) => el.dataset.ref === closing && !frame?.contains(el),
  );
  chip?.focus();
}

// ---------------------------------------------------------------------------
// The frame
// ---------------------------------------------------------------------------

function DetailWindow({
  open,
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
  return (
    <Dialog open={open} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent
        ref={contentRef}
        data-testid="context-panel"
        aria-describedby={undefined}
        onOpenAutoFocus={onOpened}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          onClosed(contentRef.current);
        }}
        className="flex max-h-[calc(100vh-128px)] w-[min(964px,calc(100vw-64px))] flex-col"
      >
        <div className="flex h-10 shrink-0 items-center gap-1 border-b border-line bg-s2 px-1.5">
          <TitleBarButton label="Back" disabled={!canBack} onClick={onBack}>
            <ChevronLeftIcon className="size-4" strokeWidth={2.2} aria-hidden />
          </TitleBarButton>
          <TitleBarButton label="Forward" disabled={!canForward} onClick={onForward}>
            <ChevronRightIcon className="size-4" strokeWidth={2.2} aria-hidden />
          </TitleBarButton>
          <DialogTitle className="m-0 min-w-0 flex-1 truncate px-1.5 text-[13px] font-semibold">{title}</DialogTitle>
          <TitleBarButton label="Close" onClick={onClose}>
            <XIcon className="size-3.5" strokeWidth={2.4} aria-hidden />
          </TitleBarButton>
        </div>
        <div className="@container min-h-0 flex-1 overflow-y-auto px-[18px] py-4">{children}</div>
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
