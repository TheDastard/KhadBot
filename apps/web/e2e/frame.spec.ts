// apps/web/e2e/frame.spec.ts
//
// What stays round a pull's pages, on SYNTH01 (the dev loop with WCL replay; fight 1 is a 60 s wipe, fight 2 an 80 s
// kill): the one-row header with Pull details, the focus player, the pull strip, and where "Include after the wipe" and
// the Review button are.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { HOSTED_API } from "./support/env";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const WIPE = "/r/SYNTH01/p/1";
const KILL = "/r/SYNTH01/p/2";
const TABS = ["summary", "deaths", "mechanics", "throughput", "replay"] as const;

const header = (page: Page) => page.getByTestId("pull-header");
const strip = (page: Page) => page.getByRole("slider", { name: "Pull timeline" });
const param = (page: Page, name: string) => new URL(page.url()).searchParams.get(name);
const focusButton = (page: Page) => page.getByTestId("focus-player");

async function pick(page: Page, name: string) {
  await focusButton(page).click();
  await page.getByRole("menuitemradio", { name }).click();
  await expect(focusButton(page)).toContainText(name);
}

test("the header is one row, and the Review button keeps its place on every tab", async ({ page }) => {
  await page.goto(WIPE);
  const review = page.locator('[data-slot="review-button"] button').first();
  await expect(review).toBeVisible();
  expect((await header(page).boundingBox())!.height).toBeLessThanOrEqual(60);
  const place = await review.boundingBox();
  for (const tab of TABS) {
    await page.locator(`[data-tab="${tab}"]`).click();
    await expect(page.locator(`[data-tab="${tab}"]`)).toHaveAttribute("aria-current", "page");
    expect(await review.boundingBox(), tab).toEqual(place);
  }
  await expect(page.getByTestId("layout-switch")).toBeVisible();
  await expect(header(page).getByTestId("layout-switch")).toHaveCount(0);
});

test("the header stays one row on a wipe at 1440 px with a long boss name and the Review button", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const long = "Vashnik the Malignant One";
  await page.route(`${HOSTED_API}/v1/reports/SYNTH01**`, async (route) => {
    const response = await route.fetch();
    if (!response.headers()["content-type"]?.includes("json")) return route.fulfill({ response });
    const body = (await response.text()).replaceAll(/"encounter_name":\s*"[^"]*"/g, `"encounter_name":"${long}"`);
    await route.fulfill({ response, body });
  });
  await page.goto(WIPE);
  await expect(header(page).getByRole("heading")).toContainText(long);
  await expect(header(page).getByTestId("deaths-line")).toContainText("before the wipe");
  await expect(page.locator('[data-slot="review-button"] button').first()).toBeVisible();
  expect((await header(page).boundingBox())!.height).toBeLessThanOrEqual(60);
});

test("a player's name opens their page from Deaths and from Throughput", async ({ page }) => {
  for (const [path, inside] of [
    ["/deaths/2", "death-graph"],
    ["/throughput", "section-damage-taken"],
    ["/throughput/windows/cataclysm/1", "window-cooldowns"],
  ] as const) {
    await page.goto(`${WIPE}${path}`);
    const link = page.getByTestId(inside).locator('a[href*="/players/"]').first();
    const name = (await link.textContent())!;
    await link.click();
    await expect(page).toHaveURL(/\/players\/\d+/);
    await expect(page.getByTestId("player-page")).toContainText(name);
  }
});

test("on a phone the strip's names stay clear of each other and of the wipe", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const pull of [WIPE, KILL]) {
    await page.goto(pull);
    await expect(strip(page)).toBeVisible();
    const boxes = await strip(page).evaluate((el) =>
      [...el.querySelectorAll("[data-strip-window] + span, [data-strip-wipe]")]
        .map((e) => e.getBoundingClientRect())
        .filter((b) => b.width > 0)
        .map((b) => [b.left, b.right] as const)
        .sort((a, b) => a[0] - b[0]),
    );
    expect(boxes.length).toBeGreaterThan(0);
    boxes.forEach(([left], i) => expect(left, pull).toBeGreaterThanOrEqual((boxes[i - 1]?.[1] ?? 0) - 1));
  }
});

test("Include after the wipe is offered on a wipe and not on a kill", async ({ page }) => {
  await page.goto(WIPE);
  await expect(page.getByRole("switch", { name: "Include after the wipe" })).toBeVisible();
  await expect(header(page).getByTestId("deaths-line")).toContainText("before the wipe");
  await expect(page.locator("[data-strip-wipe]")).toBeVisible();
  await page.goto(KILL);
  await expect(strip(page)).toBeVisible();
  await expect(page.getByRole("switch", { name: "Include after the wipe" })).toHaveCount(0);
  await expect(page.locator("[data-strip-wipe]")).toHaveCount(0);
});

test("Pull details holds the smaller facts, the anomalies and the unregistered abilities", async ({ page }) => {
  await page.goto(WIPE);
  await expect(page.getByTestId("section-findings")).toBeVisible();
  await expect(page.getByTestId("section-anomalies")).toHaveCount(0);
  await expect(page.getByTestId("section-unregistered")).toHaveCount(0);
  const open = page.getByRole("button", { name: "Pull details" });
  await open.click();
  const details = page.getByTestId("pull-details");
  for (const label of ["Fight ID", "Fight % left", "Boss health left", "Phase reached", "Coverage", "Analysis"]) {
    await expect(details.getByText(label, { exact: true })).toBeVisible();
  }
  await expect(details.getByTestId("cutoff-note")).toContainText("Analysis stops at");
  await expect(details.getByTestId("section-anomalies")).toBeVisible();
  await expect(details.getByTestId("section-unregistered")).toBeVisible();
  await expectAccessible(page, {
    ready: async () => {
      if (!(await details.isVisible())) await open.click();
      await expect(details).toBeVisible();
      // axe reads colours: the panel has to have faded in.
      await expect(details).toHaveCSS("opacity", "1");
    },
  });
  await page.keyboard.press("Escape");
  await expect(details).toHaveCount(0);
  await expect(open).toBeFocused();
});

test("the focus player highlights rows, hides nobody, is remembered, and gives way to a link's own", async ({ page }) => {
  test.slow(); // many page loads: close to the default 30 s on a slow machine
  await page.goto(`${WIPE}/deaths`);
  const rows = page.getByTestId("section-deaths").locator("li[data-death]");
  await expect(rows.first()).toBeVisible();
  const all = await rows.count();
  await pick(page, "Tankyboi");
  await expect.poll(() => param(page, "follow")).toBe("1");
  await expect(rows).toHaveCount(all);
  const mine = page.locator('[data-testid="section-deaths"] li[data-focus-player]');
  await expect(mine.first()).toContainText("Tankyboi");

  // The replay follows the same player.
  await page.locator('[data-tab="replay"]').click();
  await expect(page.getByTestId("replay-follow-chip")).toContainText("Following Tankyboi", { timeout: 30_000 });

  // Another pull of the report, opened with no follow of its own.
  await page.goto(KILL);
  await expect(focusButton(page)).toContainText("Tankyboi");
  await expect.poll(() => param(page, "follow")).toBe("1");
  // A link's follow wins, and is not what gets remembered.
  await page.goto(`${KILL}?follow=2`);
  await expect(focusButton(page)).toContainText("Healz");
  await page.goto(WIPE);
  await expect(focusButton(page)).toContainText("Tankyboi");

  await focusButton(page).click();
  await expectAccessible(page, {
    ready: async () => {
      const menu = page.getByRole("menu");
      if (!(await menu.isVisible())) await focusButton(page).click();
      await expect(menu).toBeVisible();
      await expect(menu).toHaveCSS("opacity", "1");
    },
  });
  await page.getByRole("menuitemradio", { name: "Nobody" }).click();
  await expect.poll(() => param(page, "follow")).toBeNull();
  await page.goto(KILL);
  await expect(focusButton(page)).toContainText("Nobody");
  expect(param(page, "follow")).toBeNull();
});

test("the pull strip moves the playhead by mouse and keyboard, and nothing else", async ({ page }) => {
  await page.goto(`${WIPE}/mechanics`);
  await expect(page.getByTestId("section-mechanics")).toBeVisible();
  const box = (await strip(page).boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect.poll(async () => Math.round(Number(param(page, "t")) / 1000)).toBe(30);
  expect(new URL(page.url()).pathname).toBe(`${WIPE}/mechanics`);
  expect(param(page, "ref")).toBeNull();
  await expect(page.getByTestId("context-panel")).toHaveCount(0);
  await expect(strip(page)).toBeFocused();
  await page.keyboard.press("Home");
  await expect.poll(() => param(page, "t")).toBe("0");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Shift+ArrowRight");
  await expect.poll(() => param(page, "t")).toBe("11000");
  await expect(strip(page)).toHaveAttribute("aria-valuetext", "0:11.0 of 1:00");

  // The replay opens at it, and moves with the strip.
  await page.locator('[data-tab="replay"]').click();
  await expect(page.getByTestId("replay-canvas")).toHaveAttribute("data-ms", "11000", { timeout: 30_000 });
  await strip(page).focus();
  await page.keyboard.press("End");
  await expect(page.getByTestId("replay-canvas")).toHaveAttribute("data-ms", "60000");
});

test("Copy link puts the page's address, at the playhead, on the clipboard", async ({ page }) => {
  // A stand-in: the tests must not write to the machine's clipboard.
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: (text: string) => void ((window as unknown as { __copied?: string }).__copied = text) },
    });
  });
  await page.goto(`${WIPE}/deaths?t=20000`);
  await page.getByRole("button", { name: "Copy link" }).click();
  await expect(page.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { __copied?: string }).__copied)).toBe(page.url());
});
