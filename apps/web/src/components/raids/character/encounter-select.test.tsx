import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EncounterSelect } from "./encounter-select";
import { encounterName, type EncounterList } from "./encounters";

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
  seasons: [
    {
      expansion: "Midnight",
      name: "Season 2",
      zone_id: 53,
      zone_name: "The Venomous Abyss",
      raids: [
        { name: "The Tidebound Grotto", kind: "lair", encounters: [{ encounter_id: 3379, name: "Nymrissa Wavecaller", difficulties: ["heroic"] }] },
        {
          name: "The Venomous Abyss",
          kind: "raid",
          encounters: [
            { encounter_id: 3470, name: "Nek'zali the Soulcoiler", difficulties: ["heroic"] },
            { encounter_id: 3492, name: "Ula'tek", difficulties: ["normal", "heroic", "mythic"] },
          ],
        },
      ],
    },
    {
      expansion: null,
      name: "The Worldcore (PTR)",
      zone_id: 60,
      zone_name: "The Worldcore (PTR)",
      raids: [{ name: "The Worldcore (PTR)", kind: "raid", encounters: [{ encounter_id: 53540, name: "Azhemoth", difficulties: ["heroic"] }] }],
    },
  ],
};

function renderSelect(props: Partial<Parameters<typeof EncounterSelect>[0]> = {}) {
  return render(<EncounterSelect id="enc" value="" onChange={() => {}} known={[]} selected={null} {...props} />);
}

/** The open list's options, each with the group it sits in (null outside one). */
function options() {
  return screen.getAllByRole("option", { hidden: true }).map((o) => [o.closest("[role=group]")?.getAttribute("aria-label") ?? null, o.textContent]);
}

const combobox = () => screen.getByRole("combobox");

describe("EncounterSelect", () => {
  it("lists each season's raids and their bosses in order, a lair tagged", () => {
    list.data = LIST;
    list.isPending = false;
    renderSelect();
    fireEvent.click(combobox());
    expect(options()).toEqual([
      [null, "Any encounter"],
      ["Midnight: Season 2, The Tidebound Grotto", "Nymrissa Wavecaller"],
      ["Midnight: Season 2, The Venomous Abyss", "Nek'zali the Soulcoiler"],
      ["Midnight: Season 2, The Venomous Abyss", "Ula'tek"],
      ["The Worldcore (PTR)", "Azhemoth"],
    ]);
    const listbox = screen.getByRole("listbox");
    expect(within(listbox).getByText("Midnight: Season 2")).toBeTruthy();
    expect(within(listbox).queryByText(/WCL/)).toBeNull();
    expect(within(listbox).getAllByText("Lair")).toHaveLength(1);
    // A zone no season claims is headed once, by its name, with no raid line repeating it.
    expect(within(listbox).getAllByText("The Worldcore (PTR)")).toHaveLength(1);
    expect(combobox().getAttribute("aria-busy")).toBeNull();
  });

  it("adds the encounters seen this visit, and the URL's, that the list lacks", () => {
    list.data = LIST;
    list.isPending = false;
    renderSelect({
      known: [
        { id: 3492, name: "Ula'tek" },
        { id: 2902, name: "Old Boss" },
      ],
      selected: 1234,
      value: "1234",
    });
    expect(combobox().textContent).toBe("Encounter 1234");
    fireEvent.click(combobox());
    expect(options().slice(5)).toEqual([
      ["Other encounters", "Old Boss"],
      ["Other encounters", "Encounter 1234"],
    ]);
  });

  it("offers the encounters seen this visit and the URL's while the list loads", () => {
    renderSelect({ known: [{ id: 3492, name: "Ula'tek" }], selected: 3513, value: "3513" });
    fireEvent.click(combobox());
    expect(options()).toEqual([
      [null, "Any encounter"],
      ["Encounters", "Ula'tek"],
      ["Encounters", "Encounter 3513"],
    ]);
    expect(combobox().getAttribute("aria-busy")).toBe("true");
  });

  it("keeps the encounters seen this visit when the list fails", () => {
    list.isPending = false;
    renderSelect({ known: [{ id: 3492, name: "Ula'tek" }] });
    fireEvent.click(combobox());
    expect(options().map((o) => o[1])).toEqual(["Any encounter", "Ula'tek"]);
  });

  it("reports the clicked encounter's ID and closes", () => {
    list.data = LIST;
    list.isPending = false;
    const onChange = vi.fn();
    renderSelect({ onChange });
    fireEvent.click(combobox());
    fireEvent.click(screen.getByRole("option", { name: "Azhemoth" }));
    expect(onChange).toHaveBeenCalledWith("53540");
    expect(combobox().getAttribute("aria-expanded")).toBe("false");
  });

  it("marks the chosen encounter and starts the keyboard there", () => {
    list.data = LIST;
    list.isPending = false;
    renderSelect({ value: "3470" });
    expect(combobox().textContent).toBe("Nek'zali the Soulcoiler");
    fireEvent.keyDown(combobox(), { key: "ArrowDown" });
    const active = document.getElementById(combobox().getAttribute("aria-activedescendant")!);
    expect(active?.textContent).toBe("Nek'zali the Soulcoiler");
    expect(active?.getAttribute("aria-selected")).toBe("true");
  });

  it("moves with the arrow keys, Home and End, and chooses with Enter", () => {
    list.data = LIST;
    list.isPending = false;
    const onChange = vi.fn();
    renderSelect({ onChange });
    const box = combobox();
    fireEvent.keyDown(box, { key: "ArrowDown" }); // opens on Any encounter
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "ArrowDown" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onChange).toHaveBeenLastCalledWith("3470");
    fireEvent.keyDown(box, { key: " " });
    fireEvent.keyDown(box, { key: "End" });
    fireEvent.keyDown(box, { key: "ArrowDown" }); // stays on the last
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onChange).toHaveBeenLastCalledWith("53540");
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.keyDown(box, { key: "Home" });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onChange).toHaveBeenLastCalledWith("");
  });

  it("closes on Escape without choosing", () => {
    list.data = LIST;
    list.isPending = false;
    const onChange = vi.fn();
    renderSelect({ onChange });
    fireEvent.keyDown(combobox(), { key: "Enter" });
    expect(combobox().getAttribute("aria-expanded")).toBe("true");
    fireEvent.keyDown(combobox(), { key: "Escape" });
    expect(combobox().getAttribute("aria-expanded")).toBe("false");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("jumps to the next name that starts with the typed letters", () => {
    list.data = LIST;
    list.isPending = false;
    renderSelect();
    const activeName = () => document.getElementById(combobox().getAttribute("aria-activedescendant")!)?.textContent;
    fireEvent.keyDown(combobox(), { key: "n" });
    expect(activeName()).toBe("Nymrissa Wavecaller");
    fireEvent.keyDown(combobox(), { key: "n" });
    expect(activeName()).toBe("Nek'zali the Soulcoiler");
    fireEvent.keyDown(combobox(), { key: "Escape" });
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 10_000); // a pause starts a new word
    fireEvent.keyDown(combobox(), { key: "u" });
    fireEvent.keyDown(combobox(), { key: "l" });
    expect(activeName()).toBe("Ula'tek");
    vi.restoreAllMocks();
  });
});

describe("encounterName", () => {
  it("finds a name in any season's raids, else among the encounters seen", () => {
    expect(encounterName(LIST, [], 3492)).toBe("Ula'tek");
    expect(encounterName(LIST, [{ id: 1, name: "Seen" }], 1)).toBe("Seen");
    expect(encounterName(LIST, [], 2)).toBeNull();
  });
});
