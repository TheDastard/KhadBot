// apps/web/src/components/replay/layers/bursts.ts
//
// Raid bursts (docs/encounter/replay-scene.md, "Bursts"): a pulse out from where each came from, with its name and what
// it hit, and a flash on the players as the wave reaches them. A pull can have well over a hundred, so: the beats of a
// steady pulse, and a spell coming again from the same source within `NAME_AGAIN_MS`, pulse small; one name stands for
// a spell that goes off again within `STILL_MS`, whichever sources it comes from; and only the newest wave has its
// trailing rings. A burst with
// no known source is not drawn, since there is no place it came from.

import { formatCompact } from "@/lib/format";

import { LABEL_PRIORITY } from "../labels";

import { refKey } from "./frame";
import { defineLayer, type LayerFrame, type LayerSource, type SceneData } from "./layer";
import { ring } from "./paint";

type Burst = SceneData["bursts"][number];

/** How long a wave runs, how long its still ring stays when motion is off, and how long a small one does. */
export const PULSE_MS = 1700;
export const STILL_MS = 1400;
export const BEAT_MS = 800;
/** The same spell from the same source is named again only after this long. */
const NAME_AGAIN_MS = 5000;
/** The marker's size taken for a source the log places only for this burst. */
const SOURCE_R = 18;
/** At this many players hit, the wave runs further. */
const BIG = 14;

/** One pulse on the floor: a burst's first hit, or one beat of a steady one. */
interface Wave {
  t: number;
  burst: Burst;
  small: boolean;
  /** A later beat of a steady pulse. */
  beat: boolean;
}

/** The words of a named pulse, which stay as long as the last wave they stand for. */
interface Name {
  t: number;
  last: number;
  burst: Burst;
  text: string;
}

interface Bursts {
  waves: Wave[];
  names: Name[];
}

/** "Caustic Surge (Globule)": the add is named when one name stands for all the sources. */
function nameOf(burst: Burst, names: LayerSource["names"]): string {
  const spell = names.spell(burst.ability_id);
  if (burst.source !== "add") return spell;
  const adds = new Set(burst.sources.map((u) => names.unit(u)));
  return adds.size === 1 ? `${spell} (${[...adds][0]})` : spell;
}

function burstsOf({ scene, names: words }: LayerSource): Bursts | null {
  const bursts = scene.bursts.filter((b) => b.sources.length > 0).sort((a, b) => a.t_ms - b.t_ms);
  const full = new Map<string, number>();
  const up = new Map<number, Name>();
  const names: Name[] = [];
  const waves: Wave[] = [];
  for (const burst of bursts) {
    const source = `${burst.ability_id}:${burst.sources.map(refKey).join()}`;
    const again = burst.t_ms - (full.get(source) ?? -Infinity) < NAME_AGAIN_MS;
    if (!again) {
      full.set(source, burst.t_ms);
      const standing = up.get(burst.ability_id);
      if (standing && burst.t_ms - standing.t < STILL_MS) standing.last = burst.t_ms;
      else {
        const name = { t: burst.t_ms, last: burst.t_ms, burst, text: nameOf(burst, words) };
        up.set(burst.ability_id, name);
        names.push(name);
      }
    }
    waves.push({ t: burst.t_ms, burst, small: again, beat: false });
    const period = (burst.until_ms - burst.t_ms) / Math.max(1, burst.pulses - 1);
    for (let i = 1; i < burst.pulses; i++) {
      waves.push({ t: burst.t_ms + i * period, burst, small: true, beat: true });
    }
  }
  return waves.length ? { waves: waves.sort((a, b) => a.t - b.t), names } : null;
}

/** The waves running at `ms`, oldest first. */
function running(waves: readonly Wave[], ms: number, still: boolean): Array<{ wave: Wave; k: number }> {
  let lo = 0;
  let hi = waves.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (waves[mid]!.t <= ms - PULSE_MS) lo = mid + 1;
    else hi = mid;
  }
  const out: Array<{ wave: Wave; k: number }> = [];
  for (let i = lo; i < waves.length && waves[i]!.t <= ms; i++) {
    const wave = waves[i]!;
    const k = (ms - wave.t) / (wave.small ? BEAT_MS : still ? STILL_MS : PULSE_MS);
    if (k < 1) out.push({ wave, k });
  }
  return out;
}

/** Where a wave starts, with the marker's size there: its sources as they stood then, or the burst's own place. */
function origins({ burst, beat }: Wave, t: number, f: LayerFrame): Array<{ x: number; y: number; r: number }> {
  const out = burst.sources.flatMap((u) => {
    const p = f.unitAt(u, t);
    return p ? [{ x: p.x, y: p.y, r: f.radius(u) }] : [];
  });
  const at = out.length || beat ? null : f.spot(burst.at);
  return at ? [{ x: at[0], y: at[1], r: SOURCE_R }] : out;
}

/** How far a wave runs, in css pixels: less for a small raid hit, and for many sources at once. */
function reach(burst: Burst, sources: number, width: number): number {
  return width * (burst.hit.length >= BIG ? 0.5 : 0.3) * (sources > 4 ? 0.6 : 1);
}

function drawWaves({ waves }: Bursts, f: LayerFrame) {
  const { ctx, palette: p } = f;
  const live = running(waves, f.ms, f.reducedMotion);
  const newest = live.findLast(({ wave }) => !wave.small)?.wave;
  for (const { wave, k } of live) {
    const { burst, small } = wave;
    const from = origins(wave, wave.t, f);
    if (!from.length) continue;
    for (const { x, y, r: marker } of from) {
      if (small) {
        const r = marker + (f.reducedMotion ? 6 : 2 + 16 * k);
        ring(ctx, x, y, r, { colour: p.warn, width: 2, alpha: f.reducedMotion ? 0.5 : 0.7 * (1 - k) });
      } else if (f.reducedMotion) {
        ring(ctx, x, y, marker + 12, { colour: p.warn, width: 4, alpha: 0.8 });
      } else {
        const R = reach(burst, from.length, f.width);
        for (const behind of wave === newest ? [0, 0.1, 0.2] : [0]) {
          const r = Math.sqrt(Math.max(0, k - behind)) * R;
          const width = wave === newest ? (behind ? 3 : 6) * (1 - k) + 1 : 2;
          if (r > 4) ring(ctx, x, y, r, { colour: p.warn, width, alpha: (1 - k) * 0.7 });
        }
        ctx.globalAlpha = Math.max(0, 1 - k * 2.2) * 0.5;
        ctx.beginPath();
        ctx.arc(x, y, marker + 10, 0, Math.PI * 2);
        ctx.fillStyle = p.warn;
        ctx.fill();
        ctx.globalAlpha = 1;
      }
    }
  }
}

/** Each name that is up: the spell, with how many its first hit caught and for how much. */
function drawNames({ names }: Bursts, f: LayerFrame) {
  const lasts = f.reducedMotion ? STILL_MS : PULSE_MS;
  for (const { t, last, burst, text } of names) {
    if (f.ms < t || f.ms >= last + lasts) continue;
    const from = origins({ t, burst, small: false, beat: false }, t, f);
    if (!from.length) continue;
    f.label({
      key: `burst:${burst.event_ref}`,
      what: text,
      detail: `${burst.hit.length} hit, ${formatCompact(burst.damage)}`,
      x: from.reduce((sum, o) => sum + o.x, 0) / from.length,
      y: Math.min(...from.map((o) => o.y)),
      gap: Math.max(...from.map((o) => o.r)) + 12,
      tone: "warn",
      priority: LABEL_PRIORITY.note,
    });
  }
}

/** The players a full wave is passing: all of them at once when motion is off. */
function drawStruck({ waves }: Bursts, f: LayerFrame) {
  for (const { wave, k } of running(waves, f.ms, f.reducedMotion)) {
    if (wave.small) continue;
    const from = origins(wave, wave.t, f);
    if (!from.length) continue;
    const R = reach(wave.burst, from.length, f.width);
    const front = R * Math.sqrt(k);
    for (const id of wave.burst.hit) {
      const u = f.unitAt(id);
      if (!u || u.at.dead) continue;
      const d = Math.min(...from.map(({ x, y }) => Math.hypot(u.x - x, u.y - y)));
      if (f.reducedMotion || (front > d && front < d + R * 0.35)) {
        ring(f.ctx, u.x, u.y, f.radius(id) + 3, { colour: f.palette.warn, width: 2.5, alpha: f.alpha(id) });
      }
    }
  }
}

export const bursts = defineLayer({
  id: "bursts",
  sections: ["bursts"],
  prepare: burstsOf,
  draw: {
    ground: (data, f) => {
      drawWaves(data, f);
      drawNames(data, f);
    },
    under: drawStruck,
  },
});
