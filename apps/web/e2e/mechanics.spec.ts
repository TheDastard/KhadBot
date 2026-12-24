// apps/web/e2e/mechanics.spec.ts
//
// The Mechanics tab on the seeded SYNTH01 pulls (one wipe, one kill): what the list leaves out is in view on opening
// and one press away, and a time, a name and a cell each go where they do on the pull's other pages. A phone's width
// never scrolls the page sideways. Axe on the plain list is in shell.spec.ts; here it is run with everything open.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const WIPE = "/r/SYNTH01/p/1/mechanics";
const KILL = "/r/SYNTH01/p/2/mechanics";
const rows = (page: Page) => page.getByTestId("mechanics-rows");
const dialog = (page: Page) => page.getByTestId("context-panel");
const showUnder = (page: Page) => page.getByRole("button", { name: /^Show the .*under the limits$/ });

test("what is under the limits is in view on opening, and one press shows all of it", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 640 });
  await page.goto(WIPE);
  const line = page.getByTestId("under-limits");
  await expect(line).toContainText("under the limits");
  await expect(showUnder(page)).toBeInViewport({ ratio: 1 });
  const under = Number(await line.getAttribute("data-under"));
  expect(under).toBeGreaterThan(0);
  await showUnder(page).click();
  const list = page.getByTestId("under-limits-list");
  await expect(list).toBeInViewport();
  const counts = await list.locator("[data-left-out] > p").allTextContents();
  expect(counts.map((t) => Number(/(\d+) failure/.exec(t)![1])).reduce((a, b) => a + b, 0)).toBe(under);
});

test("a cell opens its moment over the page, by keyboard, and closing gives focus back", async ({ page }) => {
  await page.goto(WIPE);
  const cell = rows(page).getByRole("button", { name: /^1st time, .*show on the replay$/ }).first();
  await cell.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("mini-replay")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(cell).toBeFocused();
  await expect(page).toHaveURL(/\/p\/1\/mechanics/);
});

test("the tab's number is the number of rows", async ({ page }) => {
  await page.goto(WIPE);
  await expect(rows(page)).toBeVisible();
  const number = page.locator("[data-pull-tabs] [data-tab=mechanics] [data-tab-number]");
  await expect(number).toHaveText(String(await rows(page).locator("[data-mechanic]").count()));
});

test("another tab asks for the tab's number only once its own page has loaded", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().includes("/pulls/1/mechanics")) asked.push(request.url());
  });
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(/\/pulls\/1\/deaths/, async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/r/SYNTH01/p/1/deaths");
  await expect(page.getByTestId("deaths-loading")).toBeVisible();
  await page.waitForTimeout(1500); // three times as long as the wait for a quiet pull
  expect(asked).toEqual([]);
  answer();
  await expect(page.getByTestId("section-deaths")).toBeVisible();
  await expect(page.locator("[data-pull-tabs] [data-tab=mechanics] [data-tab-number]")).toBeVisible();
  expect(asked).toHaveLength(1);
});

test("with everything open it passes axe in both themes", async ({ page }) => {
  await page.goto(`${WIPE}?full=1&follow=1`);
  const ready = async () => {
    await expect(page.getByTestId("after-wipe-list")).toBeVisible();
    if (await showUnder(page).count()) await showUnder(page).click();
    await expect(page.getByTestId("under-limits-list")).toBeVisible();
  };
  await ready();
  await page.getByRole("button", { name: "What are the limits?" }).click();
  await expectAccessible(page, { ready });
});

test("a phone's width never scrolls the page sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const url of [WIPE, KILL]) {
    await page.goto(url);
    await expect(page.getByTestId("under-limits")).toBeVisible();
    if (await showUnder(page).count()) await showUnder(page).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  }
});
