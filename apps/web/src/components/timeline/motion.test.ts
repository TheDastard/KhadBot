import { afterEach, describe, expect, it } from "vitest";

import {
  AXIS_MOTION,
  ENTER_FADE,
  HEIGHT_MOTION,
  MARKER_MOTION,
  MOTION_EASING,
  MOTION_MS,
  MOTION_OFF,
  MOTION_TIMING,
  MOTION_VARS,
  ROW_MOTION,
  STRIP_MOTION,
  atY,
  prefersReducedMotion,
  settleMotion,
  yOf,
} from "./motion";

const MOTIONS = { ROW_MOTION, HEIGHT_MOTION, MARKER_MOTION, AXIS_MOTION, STRIP_MOTION };

describe("the timeline's motion", () => {
  const original = window.matchMedia;
  afterEach(() => {
    window.matchMedia = original;
  });

  it("is one short duration and one easing, carried by custom properties", () => {
    expect(MOTION_MS).toBeGreaterThanOrEqual(150);
    expect(MOTION_MS).toBeLessThanOrEqual(250);
    expect(MOTION_VARS).toEqual({ "--tl-motion-duration": `${MOTION_MS}ms`, "--tl-motion-easing": MOTION_EASING });
    expect(MOTION_TIMING).toBe("motion-safe:duration-(--tl-motion-duration) motion-safe:ease-(--tl-motion-easing)");
  });

  it.each(Object.entries(MOTIONS))("%s uses the shared timing, and only when the reader allows motion", (_, classes) => {
    expect(classes.endsWith(MOTION_TIMING)).toBe(true);
    // Under prefers-reduced-motion no class here applies: each is behind motion-safe.
    for (const c of classes.split(" ")) expect(c.startsWith("motion-safe:")).toBe(true);
    // One transition each, never `all`, and never the zoom's own properties.
    const transitions = classes.split(" ").filter((c) => c.startsWith("motion-safe:transition"));
    expect(transitions).toHaveLength(1);
    expect(transitions[0]).not.toMatch(/all|width|left/);
  });

  it("fades rows in only with motion, and only once the chart has settled", () => {
    expect(ENTER_FADE).toBe("motion-safe:in-data-settled:starting:opacity-0");
  });

  it("puts a vertical offset in a transform and reads it back", () => {
    const el = document.createElement("div");
    Object.assign(el.style, atY(42));
    expect(el.style.top).toBe("0px");
    expect(el.style.transform).toBe("translateY(42px)");
    expect(yOf(el)).toBe(42);
  });

  it("reads the reader's reduced-motion setting for the motion JS drives", () => {
    window.matchMedia = ((q: string) => ({ matches: q === "(prefers-reduced-motion: reduce)" })) as typeof window.matchMedia;
    expect(prefersReducedMotion()).toBe(true);
    window.matchMedia = (() => ({ matches: false })) as unknown as typeof window.matchMedia;
    expect(prefersReducedMotion()).toBe(false);
  });
});

describe("settleMotion", () => {
  it("starts the shared duration and marks the root settled, once", () => {
    const root = document.createElement("div");
    for (const [k, v] of Object.entries(MOTION_OFF)) root.style.setProperty(k, String(v));
    expect(root.style.getPropertyValue("--tl-motion-duration")).toBe("0ms");
    settleMotion(root);
    expect(root.style.getPropertyValue("--tl-motion-duration")).toBe(`${MOTION_MS}ms`);
    expect(root.hasAttribute("data-settled")).toBe(true);
    root.style.setProperty("--tl-motion-duration", "1ms");
    settleMotion(root);
    expect(root.style.getPropertyValue("--tl-motion-duration")).toBe("1ms");
    expect(() => settleMotion(null)).not.toThrow();
  });
});
