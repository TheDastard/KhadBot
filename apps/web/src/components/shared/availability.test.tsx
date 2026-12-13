import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { AskMark, KNOWN_BY_TEXT, ReadyMark, bySpell, castAtText, exactSpent, promptSpent, secondsBefore } from "./availability";

afterEach(cleanup);

describe("availability words", () => {
  it("groups items by spell in first-seen order", () => {
    const items = [
      { spell_name: "Darkness", player: "Hugedonut" },
      { spell_name: "Lay on Hands", player: "Palanth" },
      { spell_name: "Darkness", player: "Dean" },
    ];
    expect(bySpell(items)).toEqual([
      ["Darkness", [items[0], items[2]]],
      ["Lay on Hands", [items[1]]],
    ]);
    expect(bySpell([])).toEqual([]);
  });

  it("splits spent-before items into proven and to check", () => {
    const sure = { certainty: "exact" as const, n: 1 };
    const ask = { certainty: "prompt" as const, n: 2 };
    expect(exactSpent([sure, ask])).toEqual([sure]);
    expect(promptSpent([sure, ask])).toEqual([ask]);
  });

  it("says how long before and when the cast was", () => {
    expect(secondsBefore(59_594)).toBe("59.6 s before");
    expect(castAtText(284_542, 59_594)).toBe("cast 3:44.9");
    expect(KNOWN_BY_TEXT.cast).toBe("cast this pull");
  });

  it("hides its marks from assistive technology", () => {
    const { container } = render(
      <>
        <ReadyMark />
        <AskMark />
      </>,
    );
    expect(container.querySelector("[data-ready-mark]")?.getAttribute("aria-hidden")).toBe("true");
    expect(container.querySelector("[data-ask-mark]")?.textContent).toBe("?");
  });
});
