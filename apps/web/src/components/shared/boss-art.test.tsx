import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ArtAttributionLine, BossPortrait, BossThumbnail, artUrl } from "./boss-art";

afterEach(cleanup);

describe("BossThumbnail", () => {
  it("draws the image beside the name, with no alt", () => {
    render(<BossThumbnail src="http://api/v1/art/files/1.png?v=1" size={28} />);
    const box = screen.getByTestId("boss-thumbnail");
    expect(box.getAttribute("data-art")).toBe("image");
    expect(box.querySelector("img")?.getAttribute("alt")).toBe("");
    expect(box.style.width).toBe("28px");
  });

  it("draws the neutral square without a URL", () => {
    render(<BossThumbnail size={28} />);
    const box = screen.getByTestId("boss-thumbnail");
    expect(box.getAttribute("data-art")).toBe("fallback");
    expect(box.querySelector("img")).toBeNull();
  });

  it("falls back after an image error, and tries a new URL afresh", () => {
    const { rerender } = render(<BossThumbnail src="http://api/v1/art/files/a.png" size="fill" />);
    fireEvent.error(screen.getByTestId("boss-thumbnail").querySelector("img")!);
    expect(screen.getByTestId("boss-thumbnail").getAttribute("data-art")).toBe("fallback");
    rerender(<BossThumbnail src="http://api/v1/art/files/b.png" size="fill" />);
    expect(screen.getByTestId("boss-thumbnail").getAttribute("data-art")).toBe("image");
  });
});

describe("BossPortrait", () => {
  it("is 2:1 and has no alt", () => {
    render(<BossPortrait src="http://api/v1/art/files/2.png?v=1" width={48} />);
    const img = screen.getByTestId("boss-portrait");
    expect(img.getAttribute("alt")).toBe("");
    expect(img.getAttribute("width")).toBe("48");
    expect(img.getAttribute("height")).toBe("24");
  });

  it("draws nothing without a URL", () => {
    render(<BossPortrait width={96} />);
    expect(screen.queryByTestId("boss-portrait")).toBeNull();
  });

  it("draws nothing after an image error", () => {
    render(<BossPortrait src="http://api/p.png" width={96} />);
    fireEvent.error(screen.getByTestId("boss-portrait"));
    expect(screen.queryByTestId("boss-portrait")).toBeNull();
  });
});

describe("artUrl", () => {
  it("puts the API's origin before the path, and keeps null as nothing", () => {
    expect(artUrl("/v1/art/files/7966630.png?v=ab", "http://localhost:8000")).toBe(
      "http://localhost:8000/v1/art/files/7966630.png?v=ab",
    );
    expect(artUrl(null, "http://localhost:8000")).toBeUndefined();
  });
});

describe("ArtAttributionLine", () => {
  it("shows the text, or nothing", () => {
    const { rerender } = render(<ArtAttributionLine text="Boss art is the property of Blizzard." />);
    expect(screen.getByTestId("art-attribution").textContent).toContain("Blizzard");
    rerender(<ArtAttributionLine text={null} />);
    expect(screen.queryByTestId("art-attribution")).toBeNull();
  });
});

describe("useBossArt", () => {
  it("finds a boss by WCL encounter ID and prefixes the API origin to its portrait and thumbnail", async () => {
    vi.resetModules();
    vi.doMock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));
    vi.doMock("@/lib/queries", () => ({
      useEncounterArt: () => ({
        data: {
          attribution: "Boss art is the property of Blizzard.",
          encounters: [
            { encounter_id: 1, name: "A", portrait_url: null, thumbnail_url: null },
            { encounter_id: 3492, name: "Ula'tek", portrait_url: "/v1/art/files/7966634.png?v=ab", thumbnail_url: "/v1/art/files/7966624.png?v=cd" },
          ],
        },
      }),
      useSpellIcons: () => ({ data: { attribution: "Game art is the property of Blizzard.", icons: {} } }),
    }));
    const { renderHook } = await import("@testing-library/react");
    const mod = await import("./boss-art");
    expect(renderHook(() => mod.useBossArt(3492)).result.current).toEqual({
      portraitSrc: "http://localhost:8000/v1/art/files/7966634.png?v=ab",
      thumbnailSrc: "http://localhost:8000/v1/art/files/7966624.png?v=cd",
    });
    expect(renderHook(() => mod.useBossArt(1)).result.current).toEqual({ portraitSrc: undefined, thumbnailSrc: undefined });
    expect(renderHook(() => mod.useBossArt(999)).result.current.portraitSrc).toBeUndefined();
    expect(renderHook(() => mod.useBossArt(null)).result.current.thumbnailSrc).toBeUndefined();
    expect(renderHook(() => mod.useArtAttribution()).result.current).toContain("Blizzard");
    vi.doUnmock("@/lib/api");
    vi.doUnmock("@/lib/queries");
  });
});

describe("useSpellIconUrls", () => {
  it("prefixes the API origin to every icon path, and is undefined until the listing is read", async () => {
    vi.resetModules();
    vi.doMock("@/lib/api", () => ({ apiBase: () => "http://localhost:8000" }));
    const icons = { current: undefined as Record<string, string> | undefined };
    vi.doMock("@/lib/queries", () => ({
      useEncounterArt: () => ({ data: undefined }),
      useSpellIcons: () => ({ data: icons.current ? { attribution: "x", icons: icons.current } : undefined }),
    }));
    const { renderHook } = await import("@testing-library/react");
    const mod = await import("./boss-art");
    expect(renderHook(() => mod.useSpellIconUrls()).result.current).toBeUndefined();
    icons.current = { "642": "/v1/art/files/524354.png?v=ab" };
    expect(renderHook(() => mod.useSpellIconUrls()).result.current).toEqual({
      "642": "http://localhost:8000/v1/art/files/524354.png?v=ab",
    });
    vi.doUnmock("@/lib/api");
    vi.doUnmock("@/lib/queries");
  });
});

describe("useArtAttribution", () => {
  const listing = (thumbnail: string | null, icons: Record<string, string>) => ({
    useEncounterArt: () => ({
      data: {
        attribution: "Game art is the property of Blizzard.",
        encounters: [{ encounter_id: 1, name: "A", portrait_url: null, thumbnail_url: thumbnail }],
      },
    }),
    useSpellIcons: (enabled: boolean) => ({
      data: enabled ? { attribution: "Game art is the property of Blizzard.", icons } : undefined,
    }),
  });

  it("counts spell icons only on a screen that asks for them", async () => {
    vi.resetModules();
    vi.doMock("@/lib/queries", () => listing(null, { "98008": "/v1/art/files/2.png?v=1" }));
    const { renderHook } = await import("@testing-library/react");
    const mod = await import("./boss-art");
    expect(renderHook(() => mod.useArtAttribution()).result.current).toBeNull();
    expect(renderHook(() => mod.useArtAttribution({ spells: true })).result.current).toContain("Blizzard");
    vi.doUnmock("@/lib/queries");
  });

  it("stays empty with no art and no icons", async () => {
    vi.resetModules();
    vi.doMock("@/lib/queries", () => listing(null, {}));
    const { renderHook } = await import("@testing-library/react");
    const mod = await import("./boss-art");
    expect(renderHook(() => mod.useArtAttribution({ spells: true })).result.current).toBeNull();
    vi.doUnmock("@/lib/queries");
  });
});
