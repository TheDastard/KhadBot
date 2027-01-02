// apps/web/e2e/replay.spec.ts
//
// The pull page's replay on the hosted API (the dev loop with WCL replay):
//   - SYNTH01 fight 1 (always seeded; generated positions on a synthetic floor with no art, so a plain grid): play
//     moves the dots and writes `?t` on pause, a click on the timeline's track moves the replay, following a player
//     survives a reload, the keys play, pause and step, the side panel's tabs work from the keyboard, enemies are
//     fresh, stale or dead and leave, a raid frame links to its marker, zooming in writes initials, a pull stored
//     before positions says how to get them, a phone's width never scrolls the page sideways, and axe passes in both
//     themes.
//   - H7z1fqDXjRTFnbtg fight 15 (the longest recorded pull, 618 s; E2E_REPORTS=SYNTH01,H7z1fqDXjRTFnbtg): the budgets,
//     printed as `BUDGET name=value` and enforced: the first replay frame after the pull page renders with the
//     positions response cached, the frame time at 4x, and a scrub to the redrawn frame.
//
// The canvas carries what it drew last as data attributes (`data-ms`, `data-draw-ms`, `data-players`, `data-npcs`,
// `data-npc-states`, `data-linked`, `data-initials`), which the tests read instead of pixels where they can.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { E2E_REPORTS } from "./support/env";
import { expect, test } from "./support/fixtures";
import { ensurePullLoaded, LOAD_TIMEOUT_MS } from "./support/pulls";

test.use({ user: "alice" });

const SYNTH = "/r/SYNTH01/p/1/replay";

const canvas = (page: Page) => page.getByTestId("replay-canvas");

async function openReplay(page: Page, url = SYNTH) {
  await page.goto(url);
  await expect(page.getByTestId("pull-header")).toBeVisible();
  await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
}

const drawnMs = async (page: Page) => Number(await canvas(page).getAttribute("data-ms"));
const urlT = (page: Page) => new URL(page.url()).searchParams.get("t");

test.describe("SYNTH01", () => {
  test("play moves the dots and pause writes the playhead to the URL", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=20000`);
    expect(await drawnMs(page)).toBe(20_000);
    const before = await canvas(page).evaluate((c: HTMLCanvasElement) => c.toDataURL());
    await page.getByTestId("replay-play").click();
    await expect.poll(() => drawnMs(page), { timeout: 10_000 }).toBeGreaterThan(21_500);
    // Playback doesn't write the URL every frame.
    expect(urlT(page)).toBe("20000");
    await page.getByRole("button", { name: "Pause" }).click();
    const after = await canvas(page).evaluate((c: HTMLCanvasElement) => c.toDataURL());
    expect(after).not.toBe(before);
    await expect.poll(() => Number(urlT(page))).toBeGreaterThan(21_500);
    expect(Number(urlT(page))).toBe(await drawnMs(page));
  });

  test("a phone's width never scrolls the page sideways", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openReplay(page);
    const presets = page.getByRole("group", { name: "Channel preset" });
    await expect(presets).toBeVisible({ timeout: 30_000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    // Every preset is on the screen, not cut off or scrolled away.
    for (const button of await presets.getByRole("button").all()) {
      const box = (await button.boundingBox())!;
      expect(box.x + box.width).toBeLessThanOrEqual(390);
    }
  });

  test("a click on the timeline's track moves the replay's playhead", async ({ page }) => {
    await openReplay(page);
    const viewport = page.getByTestId("timeline-viewport");
    await expect(page.locator("[data-marker]").first()).toBeVisible({ timeout: 30_000 });
    await viewport.scrollIntoViewIfNeeded();
    const box = (await viewport.boundingBox())!;
    // On the phases band at the track's top, where no marker sits.
    await page.mouse.click(box.x + box.width * 0.6, box.y + 8);
    await expect.poll(() => urlT(page)).toMatch(/^\d+$/);
    const t = Number(urlT(page));
    await expect.poll(() => drawnMs(page)).toBe(t);
    await expect(page.getByTestId("playhead")).toBeVisible();
    // And the other way: the replay's slider moves the timeline's playhead.
    const slider = page.getByTestId("replay-slider");
    await slider.focus();
    await page.keyboard.press("Home");
    await expect.poll(() => urlT(page)).toBe("0");
    await expect(page.getByTestId("playhead")).toHaveAttribute("data-ms", "0");
  });

  test("an add is crossed out at its death, and leaves once the log has no more of it", async ({ page }) => {
    // The add dies at 0:30 (Threat), is sampled again at 0:32, and never after; the boss is placed by the hits it
    // takes every 0.5 s, so it stays fresh.
    await openReplay(page, `${SYNTH}?t=31000`);
    await expect(canvas(page)).toHaveAttribute("data-npc-states", "fresh:1 stale:0 dead:1");
    await page.goto(`${SYNTH}?t=32300`);
    await expect(canvas(page)).toHaveAttribute("data-npc-states", "fresh:2 stale:0 dead:0", { timeout: 30_000 });
    await page.goto(`${SYNTH}?t=33000`);
    await expect(canvas(page)).toHaveAttribute("data-npc-states", "fresh:1 stale:0 dead:0", { timeout: 30_000 });
  });

  test("an add that comes back is stale without samples, and hidden after the stale cutoff until then", async ({ page }) => {
    // On the kill the add is sampled at 0:34 and next at 0:58.
    const kill = "/r/SYNTH01/p/2/replay";
    await openReplay(page, `${kill}?t=40000`);
    await expect(canvas(page)).toHaveAttribute("data-npc-states", "fresh:1 stale:1 dead:0");
    await page.goto(`${kill}?t=55000`);
    await expect(canvas(page)).toHaveAttribute("data-npc-states", "fresh:1 stale:0 dead:0", { timeout: 30_000 });
    await page.goto(`${kill}?t=58300`);
    await expect(canvas(page)).toHaveAttribute("data-npc-states", "fresh:2 stale:0 dead:0", { timeout: 30_000 });
  });

  test("pointing at a raid frame rings its player on the floor; zooming in writes initials", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=5000`);
    await expect(canvas(page)).toHaveAttribute("data-initials", "off");
    await page.getByRole("tab", { name: "Raid" }).click();
    const healz = page.getByTestId("replay-roster").getByRole("button", { name: /^Healz,/ });
    const actor = await healz.getAttribute("data-actor");
    await healz.hover();
    await expect(canvas(page)).toHaveAttribute("data-linked", actor!);
    await page.mouse.move(0, 0);
    await expect(canvas(page)).toHaveAttribute("data-linked", "");
    await healz.focus();
    await expect(canvas(page)).toHaveAttribute("data-linked", actor!);
    const zoomIn = page.getByRole("button", { name: "Zoom in on the floor" });
    for (let i = 0; i < 4; i++) await zoomIn.click();
    await expect(canvas(page)).toHaveAttribute("data-initials", "on");
  });

  test("following a player survives a reload", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=15000`);
    await page.getByRole("tab", { name: "Raid" }).click();
    const first = page.getByTestId("replay-roster").getByRole("button").first();
    const name = (await first.locator("[data-frame-label]").textContent())!.split(",")[0]!.trim();
    await first.click();
    await expect(first).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("replay-follow-chip")).toContainText(`Following ${name}`);
    const follow = new URL(page.url()).searchParams.get("follow");
    expect(follow).toMatch(/^\d+$/);
    await page.reload();
    await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
    expect(new URL(page.url()).searchParams.get("follow")).toBe(follow);
    expect(urlT(page)).toBe("15000");
    await expect(page.getByTestId("replay-follow-chip")).toContainText(`Following ${name}`);
    await page.getByTestId("replay-follow-chip").click();
    await expect.poll(() => new URL(page.url()).searchParams.get("follow")).toBeNull();
  });

  test("keys play, pause and step; the panel's tabs and moments work from the keyboard", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=10000`);
    await page.getByTestId("replay-floor").focus();
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => urlT(page)).toBe("15000");
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("ArrowLeft");
    await expect.poll(() => urlT(page)).toBe("5000");
    await page.keyboard.press("Space");
    await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
    await page.getByTestId("replay-floor").focus();
    await page.keyboard.press("Space");
    await expect(page.getByRole("button", { name: "Play", exact: true })).toBeVisible();
    // Zoom from the keyboard, and back.
    await page.keyboard.press("+");
    await expect(page.getByRole("button", { name: "Reset the floor's zoom" })).toBeEnabled();
    await page.keyboard.press("0");
    await expect(page.getByRole("button", { name: "Reset the floor's zoom" })).toBeDisabled();
    // Tabs: arrow keys move between them.
    await page.getByRole("tab", { name: "Moments" }).focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Raid" })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Layers" })).toBeFocused();
    await page.keyboard.press("ArrowRight");
    // A moment's row moves the playhead to it.
    const row = page.getByTestId("replay-moments").getByRole("button").last();
    const at = await row.locator("span").first().textContent();
    await row.focus();
    await page.keyboard.press("Enter");
    await expect.poll(() => urlT(page)).not.toBe("5000");
    await expect(page.getByTestId("replay-clock")).toContainText(at!.trim());
  });

  test("a layer toggle is remembered in this browser, not the URL", async ({ page }) => {
    await openReplay(page);
    await page.getByRole("tab", { name: "Layers" }).click();
    const names = page.getByRole("checkbox", { name: /All names/ });
    const was = await names.isChecked();
    await names.click();
    await page.reload();
    await page.getByRole("tab", { name: "Layers" }).click();
    expect(await page.getByRole("checkbox", { name: /All names/ }).isChecked()).toBe(!was);
    expect(new URL(page.url()).search).not.toContain("names");
    await page.getByRole("checkbox", { name: /All names/ }).click();
  });

  test("a pull stored before positions says how to get them", async ({ page }) => {
    await page.route(/\/v1\/reports\/SYNTH01\/pulls\/1\/positions/, (route) =>
      route.fulfill({
        status: 404,
        contentType: "application/json",
        body: JSON.stringify({ code: "positions_unavailable", message: "This pull was stored before positions." }),
      }),
    );
    await page.goto(SYNTH);
    await expect(page.getByTestId("replay-unavailable")).toContainText("Re-ingest this pull to see the replay");
  });

  test("the replay has no serious accessibility violations", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=20000`);
    await expectAccessible(page, {
      include: "[data-testid=replay]",
      ready: () => expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 }),
    });
  });
});

// ---------------------------------------------------------------------------
// Budgets on the longest recorded pull
// ---------------------------------------------------------------------------

const LONG = { code: "H7z1fqDXjRTFnbtg", fight: 15 };

test.describe("budgets", () => {
  test.skip(!E2E_REPORTS.includes(LONG.code), `needs E2E_REPORTS to include ${LONG.code}`);
  test.describe.configure({ timeout: 120_000 });

  test.beforeAll(async ({ browser }) => {
    test.setTimeout(LOAD_TIMEOUT_MS);
    await ensurePullLoaded(browser, LONG.code, LONG.fight);
  });

  test("first frame, frame time at 4x and scrub", { tag: "@budget" }, async ({ page }, info) => {
    const url = `/r/${LONG.code}/p/${LONG.fight}/replay`;
    const report = (name: string, value: number) => {
      info.annotations.push({ type: "budget", description: `${name}=${value.toFixed(2)}` });
      console.log(`BUDGET ${name}=${value.toFixed(2)}`);
    };
    // Watch for the pull page's body and the canvas's first frame, in the page, from the first byte.
    await page.addInitScript(() => {
      const w = window as unknown as { __replay: { body?: number; frame?: number } };
      w.__replay = {};
      new MutationObserver(() => {
        if (w.__replay.body === undefined && document.querySelector("[data-slot=pull-body]")) w.__replay.body = performance.now();
        const c = document.querySelector("[data-testid=replay-canvas]");
        if (w.__replay.frame === undefined && c?.getAttribute("data-players")) w.__replay.frame = performance.now();
      }).observe(document, { subtree: true, childList: true, attributes: true });
    });
    // The first visit fetches the positions; the measured visit reloads with them in the browser's cache. Nobody has a
    // sample at 0:00, so a frame is any drawn frame here.
    await page.goto(url);
    await expect(canvas(page)).toHaveAttribute("data-draw-ms", /\d/, { timeout: 60_000 });
    await page.reload();
    await expect(canvas(page)).toHaveAttribute("data-draw-ms", /\d/, { timeout: 60_000 });
    const first = await page.evaluate(() => {
      const r = (window as unknown as { __replay: { body: number; frame: number } }).__replay;
      return r.frame - r.body;
    });
    report("replay_first_frame_ms", first);

    // Frame time at 4x from the middle of the pull, where the most units are drawn.
    await page.goto(`${url}?t=300000`);
    await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 60_000 });
    await page.getByRole("button", { name: "Speed 4×" }).click();
    const frames = await page.evaluate(async () => {
      const c = document.querySelector<HTMLCanvasElement>("[data-testid=replay-canvas]")!;
      const samples: number[] = [];
      let players = 0;
      let npcs = 0;
      const observer = new MutationObserver(() => {
        samples.push(Number(c.dataset.drawMs));
        players = Math.max(players, Number(c.dataset.players));
        npcs = Math.max(npcs, Number(c.dataset.npcs));
      });
      observer.observe(c, { attributes: true, attributeFilter: ["data-draw-ms"] });
      document.querySelector<HTMLButtonElement>("[data-testid=replay-play]")!.click();
      await new Promise((resolve) => setTimeout(resolve, 4000));
      document.querySelector<HTMLButtonElement>("[data-testid=replay-play]")!.click();
      observer.disconnect();
      samples.sort((a, b) => a - b);
      return { samples, players, npcs };
    });
    const p95 = frames.samples[Math.floor(frames.samples.length * 0.95)] ?? Infinity;
    const max = frames.samples[frames.samples.length - 1] ?? Infinity;
    report("replay_frames_drawn", frames.samples.length);
    report("replay_players", frames.players);
    report("replay_npcs", frames.npcs);
    report("replay_frame_p95_ms", p95);
    report("replay_frame_max_ms", max);

    // Scrub: the slider moved to a new time, until the canvas has drawn it.
    const scrub = await page.evaluate(async () => {
      const slider = document.querySelector<HTMLInputElement>("[data-testid=replay-slider]")!;
      const c = document.querySelector<HTMLCanvasElement>("[data-testid=replay-canvas]")!;
      const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      const times: number[] = [];
      for (const target of [100_000, 450_000, 200_000, 550_000, 50_000]) {
        const start = performance.now();
        const drawn = new Promise<void>((resolve) => {
          const o = new MutationObserver(() => {
            if (c.dataset.ms === String(target)) {
              o.disconnect();
              resolve();
            }
          });
          o.observe(c, { attributes: true, attributeFilter: ["data-ms"] });
        });
        setValue.call(slider, String(target));
        slider.dispatchEvent(new Event("input", { bubbles: true }));
        await drawn;
        times.push(performance.now() - start);
      }
      return Math.max(...times);
    });
    report("replay_scrub_max_ms", scrub);

    expect(first, "first replay frame after the pull page renders").toBeLessThan(500);
    expect(p95, "frame time at 4x (p95)").toBeLessThan(8);
    expect(scrub, "scrub to redrawn frame").toBeLessThan(50);
  });
});
