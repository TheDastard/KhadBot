import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { LABEL_COL_MAX, LABEL_COL_MIN } from "../channels";
import { fitLabelWidth, LabelColumnHandle, toggledWidth } from "./label-column";

afterEach(cleanup);

/** A grid whose label texts start at `left` px and are `widths` px wide in full. */
function grid(texts: Array<{ left: number; width: number }>): HTMLElement {
  const root = document.createElement("div");
  root.getBoundingClientRect = () => ({ left: 100 }) as DOMRect;
  for (const t of texts) {
    const el = document.createElement("span");
    el.className = "truncate";
    el.getBoundingClientRect = () => ({ left: 100 + t.left }) as DOMRect;
    Object.defineProperty(el, "scrollWidth", { value: t.width });
    root.appendChild(el);
  }
  return root;
}

describe("fitLabelWidth", () => {
  it("fits the widest label text in the column, with a little room, within the limits", () => {
    expect(fitLabelWidth(grid([{ left: 34, width: 90 }, { left: 34, width: 160 }]), 150)).toBe(34 + 160 + 4);
    expect(fitLabelWidth(grid([{ left: 34, width: 40 }]), 150)).toBe(LABEL_COL_MIN);
    expect(fitLabelWidth(grid([{ left: 34, width: 900 }]), 150)).toBe(LABEL_COL_MAX);
    expect(fitLabelWidth(null, 150)).toBe(LABEL_COL_MIN);
  });

  it("leaves out text in the track", () => {
    expect(fitLabelWidth(grid([{ left: 34, width: 100 }, { left: 400, width: 300 }]), 150)).toBe(LABEL_COL_MIN);
  });

  it("toggles between fitting and the narrowest", () => {
    expect(toggledWidth(150, 210)).toBe(210);
    expect(toggledWidth(210, 210)).toBe(LABEL_COL_MIN);
  });
});

describe("LabelColumnHandle", () => {
  function setup(start = 150, fit = 230) {
    const commits: number[] = [];
    const changes: number[] = [];
    function Host() {
      const [width, setWidth] = useState(start);
      return (
        <LabelColumnHandle
          width={width}
          onChange={(w) => {
            changes.push(w);
            setWidth(w);
          }}
          onCommit={(w) => {
            commits.push(w);
            setWidth(w);
          }}
          fit={() => fit}
        />
      );
    }
    render(<Host />);
    return { handle: screen.getByRole("separator", { name: "Label column width" }), commits, changes };
  }

  it("is a focusable separator that says its width", () => {
    const { handle } = setup();
    expect(handle.tabIndex).toBe(0);
    expect(handle.getAttribute("aria-orientation")).toBe("vertical");
    expect([handle.getAttribute("aria-valuemin"), handle.getAttribute("aria-valuemax")]).toEqual(["150", "320"]);
    expect(handle.getAttribute("aria-valuenow")).toBe("150");
    expect(handle.style.left).toBe("150px");
  });

  it("follows a drag and saves once, on release, within the limits", () => {
    const { handle, commits, changes } = setup();
    fireEvent.pointerDown(handle, { button: 0, clientX: 500, pointerId: 1 });
    expect(handle.dataset.dragging).toBe("");
    fireEvent.pointerMove(handle, { clientX: 530, pointerId: 1 });
    fireEvent.pointerMove(handle, { clientX: 560, pointerId: 1 });
    expect(changes).toEqual([180, 210]);
    expect(commits).toEqual([]);
    expect(handle.getAttribute("aria-valuenow")).toBe("210");
    fireEvent.pointerUp(handle, { clientX: 900, pointerId: 1 });
    expect(commits).toEqual([LABEL_COL_MAX]);
    expect(handle.dataset.dragging).toBeUndefined();
    // A move with no press held does nothing.
    fireEvent.pointerMove(handle, { clientX: 100, pointerId: 1 });
    expect(changes).toEqual([180, 210]);
  });

  it("fits on a double-click, and goes back to the narrowest on the next", () => {
    const { handle, commits } = setup(150, 230);
    fireEvent.doubleClick(handle);
    fireEvent.doubleClick(handle);
    expect(commits).toEqual([230, 150]);
  });

  it("moves with the keys", () => {
    const { handle, commits } = setup(200, 260);
    for (const key of ["ArrowRight", "ArrowLeft", "ArrowLeft", "End", "Home", "Enter"]) fireEvent.keyDown(handle, { key });
    expect(commits).toEqual([210, 200, 190, LABEL_COL_MAX, LABEL_COL_MIN, 260]);
    fireEvent.keyDown(handle, { key: "a" });
    expect(commits).toHaveLength(6);
  });
});
