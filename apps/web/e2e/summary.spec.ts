// apps/web/e2e/summary.spec.ts
//
// The Summary page on the seeded SYNTH01 pulls (one wipe, one kill): each time, name and record goes where the rest of
// the pull's pages send it, by mouse and by keyboard; the page fits a desktop window's fold and a phone's width; axe
// passes in both themes; and the answer is readable under 300 ms after the overview arrives (@budget).

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const WIPE = "/r/SYNTH01/p/1";
const KILL = "/r/SYNTH01/p/2";
const verdict = (page: Page) => page.getByTestId("summary-verdict");
const dialog = (page: Page) => page.getByTestId("context-panel");

test("a time opens the replay over the page, a name its page and a record its evidence", async ({ page }) => {
  await page.goto(WIPE);
  const time = verdict(page).locator("[data-time-link]").first();
  const at = await time.getAttribute("data-time-link");
  await time.click();
  await expect(dialog(page)).toBeVisible();
  await expect(page.getByTestId("mini-replay")).toBeVisible();
  expect(Number(at)).toBeGreaterThan(0);
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);

  await page.getByTestId("summary-steps").locator("a[data-ref]").first().click();
  await expect(dialog(page).locator("[data-panel-kind]")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);

  const see = page.getByTestId("summary-changes").getByRole("link", { name: /^See / }).first();
  await see.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/p\/1\/throughput/);
  await page.goBack();
  await expect(verdict(page)).toBeVisible();
});

test("the records behind a line open by keyboard, and the chart reads out a second", async ({ page }) => {
  await page.goto(WIPE);
  const steps = page.getByTestId("summary-steps");
  const more = steps.getByRole("button", { name: /^Show \d+ more/ }).first();
  await more.focus();
  const before = await steps.locator("a[data-ref]").count();
  await page.keyboard.press("Enter");
  expect(await steps.locator("a[data-ref]").count()).toBeGreaterThan(before);
  await page.getByTestId("summary-chart").getByRole("slider").focus();
  await page.keyboard.press("End");
  await expect(page.getByTestId("chart-readout")).toContainText("average health");
});

test("the verdict, steps and chart fit a 1440 by 900 window, on a wipe and a kill", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  for (const url of [WIPE, KILL]) {
    await page.goto(url);
    for (const id of ["summary-verdict", "summary-steps", "summary-chart"]) {
      await expect(page.getByTestId(id), `${url} ${id}`).toBeInViewport({ ratio: 1 });
    }
  }
});

test("a phone's width never scrolls the page sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const url of [WIPE, KILL]) {
    await page.goto(url);
    await expect(page.getByTestId("summary-chart")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), url).toBeLessThanOrEqual(0);
  }
});

test("a failed story keeps the rest of the page and can be asked for again", async ({ page }) => {
  let failing = true;
  await page.route(/\/pulls\/1\/story$/, (route) =>
    failing ? route.fulfill({ status: 404, json: { code: "pull_not_found", message: "no" } }) : route.fallback(),
  );
  await page.goto(WIPE);
  await expect(page.getByRole("heading", { name: "What ended this pull couldn't be read" })).toBeVisible();
  failing = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(verdict(page)).toBeVisible();
});

for (const [name, url] of [
  ["wipe", WIPE],
  ["kill", KILL],
] as const) {
  test(`a ${name}'s summary passes axe in both themes`, async ({ page }) => {
    await page.goto(url);
    await expectAccessible(page, { ready: () => expect(page.getByTestId("summary-chart").locator("svg")).toBeVisible() });
  });
}

test("the answer is readable under 300 ms after the overview", { tag: "@budget" }, async ({ page }, testInfo) => {
  await page.addInitScript(() => {
    const w = window as unknown as { __verdictAt?: number };
    new MutationObserver((_, seen) => {
      if (!document.querySelector("[data-testid=summary-verdict]")) return;
      requestAnimationFrame(() => (w.__verdictAt ??= performance.now()));
      seen.disconnect();
    }).observe(document, { childList: true, subtree: true });
  });
  await page.goto(WIPE);
  await page.waitForFunction(() => (window as unknown as { __verdictAt?: number }).__verdictAt !== undefined);
  const ms = await page.evaluate(() => {
    const overview = performance.getEntriesByType("resource").find((e) => /\/pulls\/1$/.test(e.name));
    return (window as unknown as { __verdictAt: number }).__verdictAt - (overview as PerformanceResourceTiming).responseEnd;
  });
  testInfo.annotations.push({ type: "budget", description: `overview to verdict ${ms.toFixed(0)} ms` });
  console.log(testInfo.annotations.at(-1)?.description);
  expect(ms).toBeLessThan(300);
});
