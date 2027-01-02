// apps/web/src/components/timeline/chart/use-timeline-layout.ts
//
// The rows the timeline draws and the changes to them: the reader's own layout, saved in this browser (channels.ts),
// or a visit's (visit.ts), which starts from the link's preset and lives only in this component. Everything the
// controls do goes through one `update`, and only two paths write to the browser: a change with no visit open, and
// "Keep this layout".
//
// A link whose preset is the reader's own layout is no visit: there is nothing to come back to. Its preset stays in the
// address, so the link can be passed on, until the reader's layout stops being that preset.

"use client";

import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";

import { currentSearch, replaceFocusHref, useFocusSlice } from "@/lib/focus";
import type { PullTabId } from "@/lib/pull-route";

import {
  moveChannel,
  moveChannelTo,
  pickPreset,
  presetSettings,
  readSettings,
  resetChannels,
  setDamageSourcesOpen,
  setLabelWidth,
  setMechanicsOpen,
  toggleChannel,
  useSavedSettings,
  visibleChannels,
  writeSettings,
  type ChannelActions,
  type ChannelSettings,
  type NamedPresetId,
} from "../channels";
import { parseVisit, visitSearch, type Visit } from "../visit";

export interface OpenVisit {
  preset: NamedPresetId;
  from: PullTabId | null;
  /** The reader changed rows, folds or the labels' width since it opened. */
  changed: boolean;
  /** Save what is drawn as the reader's own layout, and end the visit. */
  keep: () => void;
  /** Go back to the reader's own layout. */
  leave: () => void;
}

export interface TimelineLayout {
  settings: ChannelSettings;
  actions: ChannelActions;
  /** The visit open, or null on the reader's own layout. */
  visit: OpenVisit | null;
}

/** What a reader sees of the settings, for telling whether they changed any. */
const drawn = (s: ChannelSettings) =>
  [visibleChannels(s).join(), s.mechanicsOpen, s.damageSourcesOpen, s.labelWidth].join("|");

function setVisit(preset: NamedPresetId | null): void {
  const search = visitSearch(new URLSearchParams(currentSearch()), preset);
  replaceFocusHref(search ? `${window.location.pathname}?${search}` : window.location.pathname);
}

const inAddress = (): Visit | null => parseVisit(new URLSearchParams(currentSearch()));

export function useTimelineLayout(): TimelineLayout {
  const saved = useSavedSettings();
  const preset = useFocusSlice((p) => parseVisit(p)?.preset ?? null) as NamedPresetId | null;
  const from = useFocusSlice((p) => parseVisit(p)?.from ?? null) as PullTabId | null;
  const visiting = preset !== null && preset !== saved.preset;

  // The visit's own settings once something changed; they go with the preset they were changed from.
  const [edited, setEdited] = useState<{ preset: NamedPresetId; settings: ChannelSettings } | null>(null);
  const { damageSourcesOpen, labelWidth } = saved;
  const opened = useMemo(
    () => (preset ? presetSettings(preset, damageSourcesOpen, labelWidth) : null),
    [preset, damageSourcesOpen, labelWidth],
  );
  const settings = !visiting ? saved : edited?.preset === preset ? edited.settings : opened!;

  const latest = useRef({ preset, visiting, settings });
  useLayoutEffect(() => {
    latest.current = { preset, visiting, settings };
  });

  const leave = useCallback(() => {
    setEdited(null);
    setVisit(null);
  }, []);
  const keep = useCallback(() => {
    writeSettings(latest.current.settings);
    leave();
  }, [leave]);

  const update = useCallback(
    (change: (current: ChannelSettings) => ChannelSettings) => {
      const now = latest.current;
      const current = now.visiting ? now.settings : readSettings();
      const next = change(current);
      if (next === current) return;
      if (!now.visiting) {
        const linked = inAddress();
        if (linked && linked.preset !== next.preset) setVisit(null);
        writeSettings(next);
        return;
      }
      latest.current = { ...now, settings: next };
      if (next.preset === "custom" || next.preset === now.preset) {
        setEdited({ preset: now.preset!, settings: next });
      } else if (next.preset === readSettings().preset) {
        leave(); // the reader's own layout, picked by its name
      } else {
        setEdited({ preset: next.preset, settings: next });
        setVisit(next.preset);
      }
    },
    [leave],
  );
  const actions = useMemo<ChannelActions>(
    () => ({
      pickPreset: (id) => update((s) => pickPreset(s, id)),
      toggle: (id) => update((s) => toggleChannel(s, id)),
      move: (id, delta) => update((s) => moveChannel(s, id, delta)),
      moveTo: (id, index) => update((s) => moveChannelTo(s, id, index)),
      reset: () => update((s) => resetChannels(s.labelWidth)),
      setMechanicsOpen: (open) => update((s) => setMechanicsOpen(s, open)),
      setDamageSourcesOpen: (open) => update((s) => setDamageSourcesOpen(s, open)),
      setLabelWidth: (width) => update((s) => setLabelWidth(s, width)),
    }),
    [update],
  );

  const changed = visiting && drawn(settings) !== drawn(opened!);
  const visit = useMemo(
    () => (visiting ? { preset, from, changed, keep, leave } : null),
    [visiting, preset, from, changed, keep, leave],
  );
  return { settings, actions, visit };
}
