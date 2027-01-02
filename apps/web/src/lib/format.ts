// apps/web/src/lib/format.ts
//
// Number and time formatting, with the canvas's rounding: fight-relative clocks (m:ss, m:ss.s; the shorter is always
// the longer cut short, and story_text.py's clocks say the same), percentages to one decimal, amounts with thousands
// separators or compact (12.3k, 1.2M). Pure functions, no locale guessing: the dashboard writes numbers the way the
// canvas does (en-US grouping). Also the words the pages share: a count and its noun, an ID or a label with a capital,
// and sums.

/** Fight-relative time as m:ss, truncating to the second ("10:18" for 618 s). Negative times clamp to 0:00. */
export function formatClock(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total - minutes * 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

/** Fight-relative time as m:ss.s, cut to the tenth as `formatClock` cuts to the second, so both name one moment. */
export function formatClockTenths(ms: number): string {
  const tenths = Math.max(0, Math.floor(ms / 100));
  const minutes = Math.floor(tenths / 600);
  const rest = tenths - minutes * 600;
  const seconds = Math.floor(rest / 10);
  return `${minutes}:${String(seconds).padStart(2, "0")}.${rest % 10}`;
}

/** m:ss.mmm, for a single event's exact time. */
export function formatClockMillis(ms: number): string {
  const total = Math.max(0, Math.round(ms));
  const minutes = Math.floor(total / 60_000);
  const seconds = Math.floor((total % 60_000) / 1000);
  return `${minutes}:${String(seconds).padStart(2, "0")}.${String(total % 1000).padStart(3, "0")}`;
}

/**
 * A percentage with one decimal and the sign ("5.6%", "96.6%", "100.0%"). Values that would show as 0.0 but are
 * above zero show as "<0.1%", so a nearly finished wipe never reads as a kill.
 */
export function formatPct(value: number, digits = 1): string {
  if (value > 0 && value < 0.05 && digits === 1) return "<0.1%";
  return `${value.toFixed(digits)}%`;
}

/** An amount with thousands separators ("1,234,567"). */
export function formatNumber(value: number): string {
  return Math.round(value).toLocaleString("en-US");
}

/** An amount in short form: under 1,000 as is, then k and M with one decimal ("950", "12.3k", "1.2M"). */
export function formatCompact(value: number): string {
  const abs = Math.abs(value);
  if (abs < 1000) return String(Math.round(value));
  if (abs < 1_000_000) return `${trimZero((value / 1000).toFixed(1))}k`;
  return `${trimZero((value / 1_000_000).toFixed(1))}M`;
}

function trimZero(text: string): string {
  return text.endsWith(".0") ? text.slice(0, -2) : text;
}

/** A countdown in seconds as m:ss, rounding up so it never shows 0:00 while time is left ("Retry in 0:42"). */
export function formatCountdown(seconds: number): string {
  return formatClock(Math.ceil(Math.max(0, seconds)) * 1000);
}

/** Seconds to one decimal ("3.5 s"); a negative time keeps its sign ("-1.5 s"). */
export function formatSeconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`;
}

/** `formatSeconds`, never below zero: a time left or a wait ("0.0 s"). */
export function formatSecondsFromZero(ms: number): string {
  return formatSeconds(Math.max(0, ms));
}

// ---------------------------------------------------------------------------
// Counts and words
// ---------------------------------------------------------------------------

/** The noun alone, singular for exactly 1: 0, 1.5 and -1 are plural. */
export function pluralWord(n: number, one: string, many = `${one}s`): string {
  return n === 1 ? one : many;
}

/** A count and its noun, the number as it is ("1000 pulls"). */
export function plural(n: number, one: string, many?: string): string {
  return `${n} ${pluralWord(n, one, many)}`;
}

/** `plural` with thousands separators and the fraction kept ("1,000 pulls", "1.5 pulls"). */
export function pluralGrouped(n: number, one: string, many?: string): string {
  return `${n.toLocaleString("en-US")} ${pluralWord(n, one, many)}`;
}

/** `plural` written as `formatNumber` does: separators, and rounded ("1,132 hits"). The noun follows the exact `n`. */
export function pluralRounded(n: number, one: string, many?: string): string {
  return `${formatNumber(n)} ${pluralWord(n, one, many)}`;
}

export function sum(values: readonly number[]): number {
  return values.reduce((a, b) => a + b, 0);
}

/** The first letter upper case, the rest as it is. */
export function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** An ID as words when nothing names it ("caustic_waves" -> "Caustic waves"); one with no words stays as it is. */
export function humanize(id: string): string {
  const words = id.replace(/[_-]+/g, " ").trim();
  return words ? capitalize(words) : id;
}
