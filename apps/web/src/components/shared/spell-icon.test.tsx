import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SpellIcon } from "./spell-icon";

const icons = vi.hoisted(() => ({ data: undefined as { attribution: string; icons: Record<string, string> } | undefined }));
vi.mock("@/lib/queries", () => ({ useSpellIcons: () => icons }));
vi.mock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));

afterEach(() => {
  cleanup();
  icons.data = undefined;
});

const listing = (map: Record<string, string>) => ({ attribution: "Game art is the property of Blizzard.", icons: map });

describe("SpellIcon", () => {
  it("draws the spell's icon from the listing, on the API's origin, as a plain image", () => {
    icons.data = listing({ "1301008": "/v1/art/files/7001.png?v=ab" });
    const { container } = render(<SpellIcon spellId={1301008} size={22} />);
    const img = container.querySelector("img")!;
    expect(img.getAttribute("src")).toBe("http://localhost:8000/v1/art/files/7001.png?v=ab");
    expect(img.getAttribute("alt")).toBe("");
    expect(img.getAttribute("width")).toBe("22");
    expect(container.querySelector("[data-art]")?.getAttribute("data-art")).toBe("image");
    expect(container.querySelector("[data-icon-ability-id]")?.getAttribute("data-icon-ability-id")).toBe("1301008");
    expect(container.querySelector("a")).toBeNull();
  });

  it("is the neutral square while the listing is unread", () => {
    const { container } = render(<SpellIcon spellId={1301008} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("[data-icon-fallback]")).not.toBeNull();
    expect(container.querySelector("[data-art]")?.getAttribute("data-art")).toBe("fallback");
  });

  it("is the neutral square for a spell the listing lacks, or no spell", () => {
    icons.data = listing({ "99": "/v1/art/files/7001.png?v=ab" });
    const { container, rerender } = render(<SpellIcon spellId={1301008} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("[data-icon-fallback]")).not.toBeNull();
    rerender(<SpellIcon spellId={null} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("[data-icon-ability-id]")).toBeNull();
    expect(container.querySelector("[data-icon-fallback]")).not.toBeNull();
  });

  it("falls back to the neutral square when the image fails to load", () => {
    icons.data = listing({ "1301008": "/v1/art/files/7001.png?v=ab" });
    const { container } = render(<SpellIcon spellId={1301008} />);
    act(() => {
      fireEvent.error(container.querySelector("img")!);
    });
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("[data-icon-fallback]")).not.toBeNull();
    expect(container.querySelector("[data-art]")?.getAttribute("data-art")).toBe("fallback");
  });
});
