import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EncounterSelect } from "./encounter-select";
import type { EncounterList } from "./encounters";

const list = vi.hoisted(() => ({ data: undefined as EncounterList | undefined, isPending: true }));
vi.mock("./encounters", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./encounters")>()),
  useEncounterList: () => list,
}));
vi.mock("@/lib/api", () => ({ api: () => ({}) }));

afterEach(() => {
  cleanup();
  list.data = undefined;
  list.isPending = true;
});

const LIST: EncounterList = {
  zones: [
    {
      id: 53,
      name: "The Venomous Abyss",
      encounters: [
        { encounter_id: 3513, name: "Kith'ix", difficulties: ["heroic", "mythic"] },
        { encounter_id: 3492, name: "Ula'tek", difficulties: ["normal", "heroic", "mythic"] },
      ],
    },
    { id: 60, name: "The Worldcore", encounters: [{ encounter_id: 53540, name: "Azhemoth", difficulties: ["heroic"] }] },
  ],
};

function options(container: HTMLElement) {
  return [...container.querySelectorAll("option")].map((o) => [o.parentElement?.getAttribute("label") ?? null, o.value, o.textContent]);
}

function renderSelect(props: Partial<Parameters<typeof EncounterSelect>[0]> = {}) {
  return render(<EncounterSelect id="enc" value="" onChange={() => {}} known={[]} selected={null} {...props} />);
}

describe("EncounterSelect", () => {
  it("offers every raid's encounters from the list, one group per raid", () => {
    list.data = LIST;
    list.isPending = false;
    const { container } = renderSelect();
    expect(options(container)).toEqual([
      [null, "", "Any encounter"],
      ["The Venomous Abyss", "3513", "Kith'ix"],
      ["The Venomous Abyss", "3492", "Ula'tek"],
      ["The Worldcore", "53540", "Azhemoth"],
    ]);
    expect(container.querySelector("select")?.getAttribute("aria-busy")).toBeNull();
  });

  it("adds the encounters seen this visit, and the URL's, that the list lacks", () => {
    list.data = LIST;
    list.isPending = false;
    const { container } = renderSelect({
      known: [
        { id: 3492, name: "Ula'tek" },
        { id: 2902, name: "Old Boss" },
      ],
      selected: 1234,
      value: "1234",
    });
    expect(options(container).slice(4)).toEqual([
      ["Other encounters", "2902", "Old Boss"],
      ["Other encounters", "1234", "Encounter 1234"],
    ]);
    expect((container.querySelector("select") as HTMLSelectElement).value).toBe("1234");
  });

  it("offers the encounters seen this visit and the URL's while the list loads", () => {
    const { container } = renderSelect({ known: [{ id: 3492, name: "Ula'tek" }], selected: 3513, value: "3513" });
    expect(options(container)).toEqual([
      [null, "", "Any encounter"],
      [null, "3492", "Ula'tek"],
      [null, "3513", "Encounter 3513"],
    ]);
    expect(container.querySelector("select")?.getAttribute("aria-busy")).toBe("true");
  });

  it("keeps the encounters seen this visit when the list fails", () => {
    list.isPending = false;
    const { container } = renderSelect({ known: [{ id: 3492, name: "Ula'tek" }] });
    expect(options(container)).toEqual([
      [null, "", "Any encounter"],
      [null, "3492", "Ula'tek"],
    ]);
  });

  it("reports the chosen encounter's ID", () => {
    list.data = LIST;
    list.isPending = false;
    const onChange = vi.fn();
    const { container } = renderSelect({ onChange });
    fireEvent.change(container.querySelector("select")!, { target: { value: "53540" } });
    expect(onChange).toHaveBeenCalledWith("53540");
  });
});
