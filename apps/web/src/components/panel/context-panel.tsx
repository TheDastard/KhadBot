// apps/web/src/components/panel/context-panel.tsx
//
// The detail window: one place of the pull at a time (trail.ts, kept by open-request.ts), in two views of it.
//
//   Evidence  the log record behind the ref, by its kind's renderer (registry.tsx). Plan refs show "Raid plans aren't
//             available yet" without a request; a ref the API can't resolve shows the API's message.
//   Replay    the seconds around its moment on the floor (components/replay/mini-replay.tsx).
//
// Every place has the views its record allows. The moment is the one a time link named, else the record's own, found as
// the replay finds it (replay/selection.ts), so a record with no time (the pull's summary, a mechanic that never
// happened, another pull's ref) has no Replay view; a moment with no record has no Evidence. On the Replay tab the page
// is the replay, so the window shows Evidence only.
//
// The footer leaves the window: "Open full page" for a kind that has a page (lib/pull-route.ts) and "Open in timeline",
// the span around it (spans.ts, frame.ts), where the record goes on as its marker and the window closes. The frame itself, its two forms, its place and its focus are
// detail-window.tsx. The views know nothing of the frame.

"use client";

import { isApiError } from "@khadbot/api-client";
import Link from "next/link";
import { useEffect, useMemo, type ReactNode } from "react";

import type { Names } from "@/components/pull/names";
import { useEvidence } from "@/components/pull/queries";
import { usePullContext } from "@/components/pull/use-pull-context";
import { captionFor } from "@/components/replay/caption";
import { MiniReplay } from "@/components/replay/mini-replay";
import { useRecordSelection } from "@/components/replay/use-selection";
import { requestLimit } from "@/lib/errors";
import { formatClockTenths } from "@/lib/format";
import { recordPagePath } from "@/lib/pull-route";
import { usePullTimeline } from "@/lib/queries";
import { parseRef, type ParsedRef } from "@/lib/refs";

import { DetailWindow } from "./detail-window";
import { FrameContext, openInTimeline } from "./frame";
import { closeWindow, leaveWindow, setWindowMode, showView, stepWindow, useWindowState, watchPresses } from "./open-request";
import { renderEvidence } from "./registry";
import { timelineSpan } from "./spans";
import { shownEntry, type WindowView } from "./trail";
import { PlanView } from "./views/plan";
import { ErrorView, LoadingView } from "./views/states";

const BOTH: readonly WindowView[] = ["replay", "evidence"];

export function ContextPanel({ code, fight }: { code: string; fight: number }) {
  const state = useWindowState();
  const entry = shownEntry(state);
  useEffect(() => watchPresses(), []);
  useEffect(() => leaveWindow, []);

  const { ref = null, c = null, f = null, tMs: namedMs = null } = entry ?? {};
  const parsed = ref ? parseRef(ref) : null;
  // Names come from the pull the ref belongs to, which is the page's pull unless a finding cites another one.
  const owner = parsed && parsed.kind !== "plan" ? parsed : { report: code, fight };
  const ofThisPull = owner.report === code && owner.fight === fight;
  const { names } = usePullContext(owner.report, owner.fight);

  // The moment: the record's, resolved once per place, since a mechanic's ref alone means the one at the playhead.
  const timeline = usePullTimeline(code, fight);
  const timed = !!entry && (ref === null || (ofThisPull && !!parsed && parsed.kind !== "plan" && parsed.kind !== "pull"));
  const { selection, event, waiting } = useRecordSelection({
    timeline: timeline.data,
    nameOf: names.mechanic,
    ref: timed ? ref : null,
    cluster: c,
    failure: f,
    atMs: namedMs,
  });
  const tMs = timed ? (namedMs ?? selection?.tMs ?? null) : null;
  const finding = timed && (timeline.isPending || waiting);

  const replayable = !state.onReplay && (tMs !== null || (finding && entry?.view === "replay"));
  const views: readonly WindowView[] = ref === null ? ["replay"] : replayable ? BOTH : ["evidence"];
  const view: WindowView = entry && views.includes(entry.view) ? entry.view : views[0]!;
  const evidence = useEvidence(view === "evidence" ? ref : null);

  let body: ReactNode = null;
  if (!entry) {
    body = null;
  } else if (view === "replay") {
    if (timeline.data && tMs !== null) {
      body = (
        <MiniReplay
          key={`${ref}|${tMs}`}
          code={code}
          fight={fight}
          timeline={timeline.data}
          tMs={tMs}
          selection={selection}
          caption={entry.caption ?? captionFor(tMs, selection, timeline.data, event)}
        />
      );
    } else {
      body = (
        <div className="p-4">
          {timeline.isError ? (
            <p role="alert" className="m-0 text-[13px]">
              {requestLimit(timeline.error)?.body ?? "The replay couldn't be shown: the pull's timeline didn't load."}
            </p>
          ) : (
            <LoadingView />
          )}
        </div>
      );
    }
  } else if (parsed?.kind === "plan") {
    body = <PlanView evidenceRef={ref!} />;
  } else if (evidence.isPending) {
    body = <LoadingView />;
  } else if (evidence.isError) {
    const error = evidence.error;
    body = (
      <ErrorView
        evidenceRef={ref!}
        code={isApiError(error) ? error.code : "unexpected_error"}
        message={requestLimit(error)?.body ?? (error instanceof Error ? error.message : "Unexpected error")}
        unresolvable={isApiError(error) && error.code === "unresolvable_ref"}
        onRetry={() => void evidence.refetch()}
      />
    );
  } else {
    body = renderEvidence(evidence.data, { evidenceRef: ref!, code: owner.report, fight: owner.fight, names });
  }

  const span = tMs !== null && timeline.data ? timelineSpan(tMs, selection, timeline.data) : null;
  const page = parsed && ofThisPull ? recordPagePath(parsed) : null;
  const footer =
    page || span ? (
      <>
        {page ? (
          <Link href={page} className="text-info no-underline hover:underline">
            Open full page
          </Link>
        ) : null}
        {span ? (
          <button type="button" className="cursor-pointer text-info hover:underline" onClick={() => openInTimeline({ span, tMs: tMs!, ref }, timeline.data!)}>
            Open in timeline
          </button>
        ) : null}
      </>
    ) : null;

  const frame = useMemo(() => ({ ofThisPull }), [ofThisPull]);
  return (
    <DetailWindow
      open={entry !== null}
      mode={state.mode}
      onMode={setWindowMode}
      title={parsed ? windowTitle(parsed, names) : (ref ?? (tMs === null ? "" : `Moment at ${formatClockTenths(tMs)}`))}
      placeKey={entry ? `${entry.ref}|${entry.c}|${entry.f}|${entry.tMs}` : ""}
      evidenceRef={ref}
      view={view}
      views={views}
      onView={showView}
      time={tMs === null ? null : formatClockTenths(tMs)}
      canBack={state.index > 0}
      canForward={state.index < state.entries.length - 1}
      onBack={() => stepWindow(-1)}
      onForward={() => stepWindow(1)}
      onClose={closeWindow}
      footer={footer}
    >
      <FrameContext.Provider value={frame}>{body}</FrameContext.Provider>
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
