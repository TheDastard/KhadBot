// apps/web/src/lib/after-paint.ts
//
// For the parts of a page that can come a frame after the rest, so opening it doesn't wait for them. Reserve their
// height, so nothing moves when they come.

"use client";

import { startTransition, useEffect, useState } from "react";

/** False until the component's first frame is on screen, then true. */
export function useAfterPaint(): boolean {
  const [painted, setPainted] = useState(false);
  useEffect(() => {
    let timer = 0;
    // The frame callback runs just before the paint; a task it queues runs after it.
    const frame = requestAnimationFrame(() => {
      timer = window.setTimeout(() => startTransition(() => setPainted(true)), 0);
    });
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
    };
  }, []);
  return painted;
}
