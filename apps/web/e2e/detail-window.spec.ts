// apps/web/e2e/detail-window.spec.ts
//
// The pull page's detail window as a window: what opens it on which view, where it goes, and what brings it back.
// (Its dialog form, its records and its title bar are pull-page.spec.ts.) On SYNTH01 (the dev loop with WCL replay),
// and on H7z1fqDXjRTFnbtg fight 15 (the longest recorded pull) when E2E_REPORTS includes it:
//   - a time opens the pop-up replay, moves the page's playhead once, and the loop never moves it;
//   - the two views keep the moment, and a record with no time has no Replay view;
//   - at 1440 x 900 it never covers the row or the timeline marker it was opened from, wherever that is (what it does when nothing
//     fits is components/panel/placement.test.ts), also when the page loading above pushes the row down;
//   - dragged off the screen, or reopened on a smaller one, it is inside the viewport;
//   - keyboard, focus, reduced motion, and axe in both themes on both views;
//   - the budget (@budget): click to the replay's second frame, positions loaded, under 500 ms.

import type { Locator, Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { E2E_REPORTS } from "./support/env";
import { expect, test } from "./support/fixtures";
import { ensurePullLoaded, LOAD_TIMEOUT_MS } from "./support/pulls";

test.use({ user: "alice", viewport: { width: 1440, height: 900 } });

const SYNTH = "/r/SYNTH01/p/1";
const LONG = { code: "H7z1fqDXjRTFnbtg", fight: 15 };
const hasLong = E2E_REPORTS.includes(LONG.code);

const win = (page: Page) => page.getByTestId("context-panel");
const floor = (page: Page) => page.getByTestId("mini-replay").locator("canvas");
const view = (page: Page, name: "Replay" | "Evidence") => win(page).getByRole("tab", { name });
const param = (page: Page, name: string) => new URL(page.url()).searchParams.get(name);

async function openTab(page: Page, url: string, section: string) {
  await page.goto(url);
  await expect(page.getByTestId(section)).toBeVisible();
  await page.waitForLoadState("networkidle");
}

/** The loop is drawing: its moment has moved on. */
async function expectPlaying(page: Page) {
  await expect(floor(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
  const at = await floor(page).getAttribute("data-ms");
  await expect(floor(page)).not.toHaveAttribute("data-ms", at!);
}

const boxOf = async (l: Locator) => (await l.boundingBox())!;
type Box = Awaited<ReturnType<typeof boxOf>>;
const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x)) *
  Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));

async function expectInside(page: Page) {
  const box = await boxOf(win(page));
  const { width, height } = page.viewportSize()!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(width);
  expect(box.y + box.height).toBeLessThanOrEqual(height);
}

/** Open the window from a control and check it is clear of the control's row. */
async function expectClear(page: Page, control: Locator, popOut: boolean) {
  const where = await control.evaluate((el) => el.closest("tr, li")?.textContent?.slice(0, 40) ?? "");
  await control.click();
  if (popOut) await win(page).getByRole("button", { name: "Pop out" }).click();
  else await expectPlaying(page);
  await expect(win(page)).toHaveAttribute("data-mode", "inspector");
  // The row grows a little as its chip reads "Selected", and the window follows it.
  const row = control.locator("xpath=ancestor::*[self::tr or self::li][1]");
  await expect.poll(async () => overlap(await boxOf(win(page)), await boxOf(row)), { message: where }).toBe(0);
  await expectInside(page);
  // The other view may need more height, or less.
  const other = win(page).locator('[role="tab"][aria-selected="false"]');
  if (await other.count()) {
    await other.click();
    if (popOut) await expectPlaying(page);
    else await expect(win(page).locator("[data-panel-kind]")).toBeVisible();
    await expect.poll(async () => overlap(await boxOf(win(page)), await boxOf(row)), { message: `${where}, other view` }).toBe(0);
    await expectInside(page);
  }
  await win(page).getByRole("button", { name: "Close" }).click();
  await expect(win(page)).toHaveCount(0);
}

test("a time opens the replay of its moment, and the loop leaves the page's playhead alone", async ({ page }) => {
  await openTab(page, `${SYNTH}/deaths?t=2000`, "section-deaths");
  const time = page.locator('li[data-death] [data-time-ref="ev:SYNTH01:1:death:2"]');
  await time.click();
  await expect(win(page)).toHaveAttribute("data-mode", "inspector");
  await expect(view(page, "Replay")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("mini-replay-caption")).toHaveText("Gammadps dies.");
  await expectPlaying(page);
  expect(param(page, "ref")).toBe("ev:SYNTH01:1:death:2");
  expect(param(page, "t")).toBe("23000");
  // Round the loop and back again: 8 s of the pull.
  const seen: number[] = [];
  for (let i = 0; i < 20; i++) {
    seen.push(Number(await floor(page).getAttribute("data-ms")));
    await page.waitForTimeout(450);
  }
  expect(Math.min(...seen)).toBeGreaterThanOrEqual(18_000);
  expect(Math.max(...seen)).toBeLessThanOrEqual(26_000);
  expect(seen.some((ms, i) => i > 0 && ms < seen[i - 1]!), "it loops").toBe(true);
  expect(param(page, "t")).toBe("23000");
  // Another time, pressed on the live page, replaces it.
  await page.locator('li[data-death] [data-time-ref="ev:SYNTH01:1:death:1"]').click();
  await expect(page.getByTestId("mini-replay-caption")).toHaveText("Alphadps dies.");
  expect(param(page, "t")).toBe("8000");
  await win(page).getByRole("button", { name: "Back" }).click();
  await expect(page.getByTestId("mini-replay-caption")).toHaveText("Gammadps dies.");
  expect(param(page, "t")).toBe("23000");
});

/** Open the first time of a section, go to Evidence and back: the moment and the address stay. */
async function expectViewsKeepMoment(page: Page, url: string, section: string) {
  await openTab(page, url, section);
  const time = page.getByTestId(section).locator("li [data-time-ref]").first();
  const at = (await time.textContent())!.trim();
  await time.click();
  await expectPlaying(page);
  const address = page.url();
  await view(page, "Evidence").click();
  await expect(win(page).locator("[data-panel-kind]")).toBeVisible();
  await expect(page.getByTestId("window-time")).toContainText(at); // to the tenth, where a row says the second
  expect(page.url()).toBe(address);
  await view(page, "Replay").click();
  await expectPlaying(page);
  await expect(page.getByTestId("window-time")).toContainText(at); // to the tenth, where a row says the second
  expect(page.url()).toBe(address);
}

test("switching views keeps the moment; the pull's own record has no Replay view", async ({ page }) => {
  await expectViewsKeepMoment(page, `${SYNTH}/deaths`, "section-deaths");
  await openTab(page, `${SYNTH}?ref=ev:SYNTH01:1:pull`, "section-findings");
  await expect(win(page).locator('[data-panel-kind="pull"]')).toBeVisible();
  await expect(win(page).getByRole("tab")).toHaveCount(0);
});

test("the Replay view chosen in the dialog pops it out, and the Replay tab takes the moment over", async ({ page }) => {
  await openTab(page, `${SYNTH}/deaths`, "section-deaths");
  await page.locator('a[data-ref="ev:SYNTH01:1:death:2"]').first().click();
  await expect(win(page)).toHaveAttribute("data-mode", "dialog");
  await view(page, "Replay").click();
  await expect(win(page)).toHaveAttribute("data-mode", "inspector");
  await expectPlaying(page);
  await page.locator('[data-tab="replay"]').click();
  await expect(page.getByTestId("replay-canvas")).toHaveAttribute("data-ms", "23000");
  await expect(page.getByTestId("replay-canvas")).toHaveAttribute("data-selection", "ev:SYNTH01:1:death:2");
  await expect(win(page)).toHaveCount(0);
});

test("a row pushed down by the page still loading above it moves the window off it", async ({ page }) => {
  await openTab(page, `${SYNTH}/deaths`, "section-deaths");
  const time = page.locator("li[data-death] [data-time-link]").first();
  await time.click();
  await expectPlaying(page);
  const row = time.locator("xpath=ancestor::li[1]");
  const before = await boxOf(row);
  await page.getByTestId("pull-header").evaluate((el) => (el.style.paddingBottom = "60px"));
  await expect.poll(async () => (await boxOf(row)).y).toBeGreaterThan(before.y + 30);
  await expect.poll(async () => overlap(await boxOf(win(page)), await boxOf(row))).toBe(0);
  await expectInside(page);
});

test("dragged off the screen or reopened on a smaller one, it comes back into view", async ({ page }) => {
  await openTab(page, `${SYNTH}/deaths`, "section-deaths");
  const time = page.locator("li[data-death] [data-time-link]").first();
  await time.click();
  await expectPlaying(page);
  const title = await boxOf(win(page).getByRole("heading").first());
  const grab = { x: title.x + 4, y: title.y + title.height / 2 };
  await page.mouse.move(grab.x, grab.y);
  await page.mouse.down();
  await page.mouse.move(grab.x + 200, grab.y + 200, { steps: 3 });
  await page.mouse.move(3000, 3000, { steps: 3 });
  await page.mouse.up();
  await expectInside(page);
  // Smaller, while open; then closed and opened again there.
  await page.setViewportSize({ width: 1024, height: 640 });
  await expect.poll(async () => (await boxOf(win(page))).x).toBeLessThanOrEqual(1024 - 448);
  await expectInside(page);
  await page.keyboard.press("Escape");
  await expect(win(page)).toHaveCount(0);
  await time.click();
  await expectPlaying(page);
  await expectInside(page);
});

test("keyboard: Enter on a time, Pause, the views, the grip, Escape, and focus back on the time", async ({ page }) => {
  await openTab(page, `${SYNTH}/deaths`, "section-deaths");
  const time = page.locator("li[data-death] [data-time-link]").first();
  await time.focus();
  await page.keyboard.press("Enter");
  await expectPlaying(page);
  await expect(win(page).getByRole("button", { name: "Pause" })).toBeFocused();
  await page.keyboard.press("Space");
  await expect(win(page).getByRole("button", { name: "Play" })).toBeFocused();
  await view(page, "Replay").focus();
  await page.keyboard.press("ArrowRight");
  await expect(view(page, "Evidence")).toBeFocused();
  await expect(view(page, "Evidence")).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("ArrowLeft");
  await expect(view(page, "Replay")).toBeFocused();
  const from = await boxOf(win(page));
  await win(page).getByRole("button", { name: "Move window" }).focus();
  await page.keyboard.press("Shift+ArrowLeft");
  expect(Math.round((await boxOf(win(page))).x - from.x)).toBe(-64);
  await page.keyboard.press("Escape");
  await expect(win(page)).toHaveCount(0);
  await expect(time).toBeFocused();
});

test("under reduced motion it opens paused at the moment, and plays when asked", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openTab(page, `${SYNTH}/deaths`, "section-deaths");
  await page.locator('[data-time-ref="ev:SYNTH01:1:death:2"]').click();
  await expect(floor(page)).toHaveAttribute("data-ms", "23000", { timeout: 30_000 });
  await page.waitForTimeout(600);
  await expect(floor(page)).toHaveAttribute("data-ms", "23000");
  await win(page).getByRole("button", { name: "Play" }).click();
  await expectPlaying(page);
});

test("passes axe in both themes on both views of the inspector", async ({ page }) => {
  test.slow(); // two views, each reloaded and scanned twice
  await openTab(page, `${SYNTH}/deaths`, "section-deaths");
  const replay = async () => {
    // Each theme's reload opens the record in a dialog.
    await expect(page.getByTestId("section-deaths").locator("li[data-death]").first()).toBeVisible();
    if (await win(page).count()) await win(page).getByRole("button", { name: "Close" }).click();
    await page.locator("[data-time-link]").first().click();
    await expectPlaying(page);
  };
  await expectAccessible(page, { ready: replay });
  await expectAccessible(page, {
    ready: async () => {
      await replay();
      await view(page, "Evidence").click();
      await expect(win(page).locator('[data-panel-kind="death"]')).toBeVisible();
    },
  });
});

test.describe("the longest pull", () => {
  test.skip(!hasLong, "needs E2E_REPORTS to include H7z1fqDXjRTFnbtg");
  test.beforeAll(async ({ browser }) => {
    test.setTimeout(LOAD_TIMEOUT_MS);
    await ensurePullLoaded(browser, LONG.code, LONG.fight);
  });
  const LONG_PULL = `/r/${LONG.code}/p/${LONG.fight}`;

  test("it never covers the row it was opened from, at the top, middle or bottom of a tab", async ({ page }) => {
    test.slow(); // about two dozen openings, each in both views
    for (const [path, section, controls, popOut] of [
      ["deaths", "section-deaths", "li[data-death] [data-time-link]", false],
      ["deaths", "section-deaths", 'li[data-death] a[data-ref*=":death:"]', true],
      ["mechanics", "mechanics-rows", "li a[data-ref]", true],
      ["throughput", "section-windows", "li [data-time-link]", false],
      ["throughput", "section-big-hits", "li [data-time-link]", false],
      ["throughput", "section-big-hits", 'li a[data-ref*=":cd:"]', true],
    ] as const) {
      await openTab(page, `${LONG_PULL}/${path}`, section);
      const all = page.getByTestId(section).locator(controls);
      const count = await all.count();
      expect(count, `${section} ${controls}`).toBeGreaterThan(0);
      for (const i of new Set([0, Math.floor(count / 3), Math.floor(count / 2), count - 1])) await expectClear(page, all.nth(i), popOut);
    }
  });

  test("switching views keeps the moment of a cooldown, which has no place of its own", async ({ page }) => {
    await expectViewsKeepMoment(page, `${LONG_PULL}/throughput`, "section-big-hits");
  });

  test("popped out from a timeline marker, it leaves the marker clear", async ({ page }) => {
    await openTab(page, `${LONG_PULL}/replay`, "replay");
    const marker = page.locator("[data-lane=death]").first();
    await marker.focus();
    await page.keyboard.press("Enter");
    await win(page).getByRole("button", { name: "Pop out" }).click();
    await expect(win(page)).toHaveAttribute("data-mode", "inspector");
    await expectInside(page);
    expect(overlap(await boxOf(win(page)), await boxOf(marker))).toBe(0);
  });
});

// ---- The budget -----------------------------------------------------------

/** From the click to the second distinct moment the pop-up's floor draws, measured in the page. */
async function clickToMoving(page: Page, time: Locator): Promise<number> {
  await time.scrollIntoViewIfNeeded();
  await page.evaluate(() => {
    const w = window as unknown as { __movingMs?: number };
    w.__movingMs = undefined;
    let start = 0;
    document.addEventListener("click", () => (start = performance.now()), { capture: true, once: true });
    const drawn = new Set<string>();
    const poll = () => {
      const canvas = document.querySelector<HTMLElement>('[data-testid="mini-replay"] canvas');
      if (start && canvas?.dataset.ms && Number(canvas.dataset.players) > 0) drawn.add(canvas.dataset.ms);
      if (drawn.size >= 2) w.__movingMs = performance.now() - start;
      else requestAnimationFrame(poll);
    };
    requestAnimationFrame(poll);
  });
  await time.click();
  await page.waitForFunction(() => (window as unknown as { __movingMs?: number }).__movingMs !== undefined);
  const ms = await page.evaluate(() => (window as unknown as { __movingMs: number }).__movingMs);
  await win(page).getByRole("button", { name: "Close" }).click();
  await expect(win(page)).toHaveCount(0);
  return ms;
}

for (const [name, pull, skip] of [
  ["SYNTH01", SYNTH, false],
  ["the longest pull", `/r/${LONG.code}/p/${LONG.fight}`, !hasLong],
] as const) {
  test(`${name}: a time's replay moves under 500 ms from the click`, { tag: "@budget" }, async ({ page, browser }) => {
    test.skip(skip, "needs E2E_REPORTS to include H7z1fqDXjRTFnbtg");
    if (pull !== SYNTH) await ensurePullLoaded(browser, LONG.code, LONG.fight);
    await openTab(page, `${pull}/deaths`, "section-deaths");
    const times = page.getByTestId("section-deaths").locator("[data-time-link]");
    // The first asks for the positions too; it is printed, not held to the budget.
    const first = await clickToMoving(page, times.nth(0));
    const loaded = [await clickToMoving(page, times.nth(1)), await clickToMoving(page, times.nth(2)), await clickToMoving(page, times.nth(0))];
    console.log(`${name}: click to moving, positions to fetch ${first.toFixed(0)} ms; loaded ${loaded.map((ms) => ms.toFixed(0)).join(", ")} ms`);
    expect(Math.max(...loaded)).toBeLessThan(500);
  });
}
