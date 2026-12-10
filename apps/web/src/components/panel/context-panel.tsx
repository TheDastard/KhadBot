// apps/web/src/components/panel/context-panel.tsx
//
// The context panel's frame: a 380 px aside that shows the focused ref (`?ref=` in the URL). From 1200 px wide it is
// sticky beside the main column; below that it floats over the content's right edge while a ref is open and is
// hidden while nothing is, so the tables keep the column's full width. It fetches the record, then hands it to its
// kind's renderer (registry.tsx). Plan refs show "Raid plans aren't available yet" without a request; a ref the API
// can't resolve shows the API's message. The close button and Escape (anywhere in the panel) clear the ref and put
// focus back on what opened it (the chip, rail row or marker that was focused), or, when that is gone, on an element
// carrying the ref as `data-ref` (a chip or rail row): opening another pull's ref remounts the whole page, panel too.
// The frame is the only part that is desktop-specific: the views know nothing of it.

"use client";

import { isApiError } from "@khadbot/api-client";
import { useEffect, useMemo, useRef, type KeyboardEvent } from "react";

import { usePullContext } from "@/components/pull/use-pull-context";
import { useEvidence } from "@/components/pull/queries";
import { useFocusActions, useFocusRef } from "@/lib/focus";
import { requestLimit } from "@/lib/errors";
import { parseRef } from "@/lib/refs";
import { cn } from "@/lib/utils";

import { renderEvidence } from "./registry";
import { EmptyView, ErrorView, LoadingView, PlanView } from "./views";

export function ContextPanel({ code, fight }: { code: string; fight: number }) {
  const ref = useFocusRef();
  const parsedRef = useMemo(() => (ref ? parseRef(ref) : null), [ref]);
  const { setRef } = useFocusActions();
  const evidence = useEvidence(ref);
  // Names come from the pull the ref belongs to, which is the page's pull unless a finding cites another one.
  const owner = parsedRef && parsedRef.kind !== "plan" ? parsedRef : { report: code, fight };
  const context = usePullContext(owner.report, owner.fight);
  const close = () => setRef(null);
  // What had focus when the current ref opened, outside the panel. When the ref clears and focus was left in the
  // panel or dropped to the page (the close button went away), focus goes back there, or to a chip for that ref.
  const asideRef = useRef<HTMLElement>(null);
  const opened = useRef<{ ref: string; opener: HTMLElement | null } | null>(null);
  useEffect(() => {
    const aside = asideRef.current;
    const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const outside = active && active !== document.body && !aside?.contains(active) ? active : null;
    if (ref) {
      opened.current = { ref, opener: outside ?? (opened.current?.opener || null) };
      return;
    }
    const previous = opened.current;
    opened.current = null;
    if (previous && !outside) restoreFocus(previous.opener, previous.ref, aside);
  }, [ref]);
  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Escape" || !ref) return;
    event.preventDefault();
    close();
  };

  let body;
  if (!ref) {
    body = <EmptyView />;
  } else if (parsedRef?.kind === "plan") {
    body = <PlanView evidenceRef={ref} onClose={close} />;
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
        onClose={close}
      />
    );
  } else {
    body = renderEvidence(evidence.data, {
      evidenceRef: ref,
      code: owner.report,
      fight: owner.fight,
      names: context.names,
      onClose: close,
    });
  }

  return (
    <aside
      ref={asideRef}
      aria-label="Selected evidence"
      data-testid="context-panel"
      onKeyDown={onKeyDown}
      className={cn(
        "overflow-y-auto rounded-sm border border-line bg-s1 px-[18px] py-4",
        // Below 1200 px: floating over the content's right edge under the 57 px top bar, only while a ref is open.
        "fixed top-[73px] right-4 z-30 max-h-[calc(100vh-89px)] w-[380px] max-w-[calc(100vw-32px)] shadow-lg",
        !ref && "max-[1199.98px]:hidden",
        // From 1200 px: the sticky column beside the sections.
        "min-[1200px]:sticky min-[1200px]:top-4 min-[1200px]:right-auto min-[1200px]:z-auto",
        "min-[1200px]:max-h-[calc(100vh-32px)] min-[1200px]:max-w-full min-[1200px]:shadow-[0_1px_0_var(--line)]",
      )}
    >
      {body}
    </aside>
  );
}

/** Focus the element that opened the panel, or failing that a chip outside the panel for the ref being closed. */
function restoreFocus(opener: HTMLElement | null, closing: string, panel: HTMLElement | null): void {
  if (opener?.isConnected) {
    opener.focus();
    return;
  }
  const chip = Array.from(document.querySelectorAll<HTMLElement>("[data-ref]")).find(
    (el) => el.dataset.ref === closing && !panel?.contains(el),
  );
  chip?.focus();
}
