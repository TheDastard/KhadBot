// apps/web/e2e/mechanics.spec.ts
//
// The Mechanics tab on the seeded SYNTH01 pulls (one wipe, one kill). The list: what it leaves out is in view on
// opening and one press away, and a cell opens its moment. A mechanic's page: the night's grid by keyboard, on this pull
// and to another one. Neither scrolls the page sideways on a phone, and both pass axe in both themes (the plain list is
// checked in shell.spec.ts, here with everything open).
//
// SYNTH01 is seeded with registries of its own, so the API calls its stored night out of date and serves no figures for
// it. `withNight` fills them in from the API's own answers for the two pulls.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const WIPE = "/r/SYNTH01/p/1/mechanics";
const KILL = "/r/SYNTH01/p/2/mechanics";
const rows = (page: Page) => page.getByTestId("mechanics-rows");
const dialog = (page: Page) => page.getByTestId("context-panel");
const cell = (page: Page, row: number, col: number) => page.locator(`[data-place="${row}:${col}"]`);

interface PullAnswer {
  mechanics: Array<{
    mechanic_id: string;
    rule: string | null;
    occurrences: Array<{ players: Array<{ actor_id: number | null; failures: number; failures_after_wipe: number }> }>;
  }>;
}

async function withNight(page: Page) {
  await page.route(/\/v1\/reports\/SYNTH01\/encounters\/\d+\/\d+\/mechanics/, async (route) => {
    const response = await route.fetch();
    const night = await response.json();
    const root = route.request().url().split("/encounters/")[0]!;
    for (const pull of night.pulls) {
      pull.state = "ready";
      const { mechanics } = (await (await page.request.get(`${root}/pulls/${pull.fight}/mechanics`)).json()) as PullAnswer;
      for (const m of mechanics) {
        const times = m.occurrences.map((o) => {
          const players = o.players.filter((p) => p.actor_id !== null);
          const failures = o.players.reduce((n, p) => n + p.failures + p.failures_after_wipe, 0);
          return { ...o, fight: pull.fight, failures, hit: [], players };
        });
        night.mechanics.find((x: { mechanic_id: string }) => x.mechanic_id === m.mechanic_id)?.occurrences.push(...times);
      }
    }
    await route.fulfill({ response, json: night });
  });
}

// An answer still on its way when a test ends would fail the run.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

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

test("a mechanic's page opens from its name, and its evidence links back to it", async ({ page }) => {
  await page.goto(WIPE);
  await rows(page).getByRole("link", { name: "Synth Swirl", exact: true }).first().click();
  await expect(page).toHaveURL(/\/p\/1\/mechanics\/swirl/);
  await expect(page.getByRole("heading", { name: "Synth Swirl" })).toBeVisible();
  await page.getByTestId("mechanic-page").locator('a[data-ref*=":mech:"]').first().click();
  await expect(dialog(page).getByRole("link", { name: "Open full page" })).toHaveAttribute("href", "/r/SYNTH01/p/1/mechanics/swirl");
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "All mechanics" }).click();
  await expect(rows(page)).toBeVisible();
});

test("the night's grid is one tab stop, opens this pull's moments in place and another pull's on its page", async ({ page }) => {
  await withNight(page);
  await page.goto(`${WIPE}/swirl`);
  const grid = page.getByRole("grid");
  await expect(grid).toBeVisible();
  await expect(grid.locator('[tabindex="0"]')).toHaveCount(1);
  await cell(page, 0, 0).focus();
  await page.keyboard.press("ArrowRight");
  await expect(cell(page, 0, 1)).toBeFocused();
  const label = await cell(page, 0, 1).getAttribute("aria-label");
  await expect(page.getByTestId("grid-detail")).toHaveText(label!);
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("mini-replay")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(cell(page, 0, 1)).toBeFocused();
  await page.keyboard.press("Control+End");
  await expect(cell(page, 1, Number(await page.getByTestId("night-grid").getAttribute("data-columns")))).toBeFocused();
  await page.keyboard.press("Home");
  await expect(cell(page, 1, 0)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/p\/2\/mechanics\/swirl/);
  await expect(page.locator('[data-testid=night-grid] tr[data-fight="2"]')).toHaveAttribute("aria-current", "true");
});

test("a night that isn't worked out says so in its rows, and marks nothing clean", async ({ page }) => {
  await page.goto(`${WIPE}/shadow_bolt`);
  const grid = page.getByRole("grid");
  await expect(grid.locator("tbody tr")).toHaveCount(2);
  for (const row of await grid.locator('tbody tr:not([data-state="ready"])').all()) {
    await expect(row).toContainText(/Out of date|Not worked out yet/);
    await expect(row.locator("[data-mark]")).toHaveCount(0);
  }
});

for (const id of ["swirl", "shadow_bolt", "curse"]) {
  test(`the page of ${id} passes axe in both themes`, async ({ page }) => {
    await withNight(page);
    await page.goto(`${WIPE}/${id}?full=1&follow=1`);
    const ready = async () => {
      await expect(page.getByTestId("mechanic-pull")).toBeVisible();
      await expect(page.getByRole("grid")).toBeVisible();
    };
    await ready();
    await expectAccessible(page, { ready });
  });
}

test("a phone's width never scrolls the page sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await withNight(page);
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  for (const url of [WIPE, KILL]) {
    await page.goto(url);
    await expect(page.getByTestId("under-limits")).toBeVisible();
    if (await showUnder(page).count()) await showUnder(page).click();
    expect(await overflow()).toBeLessThanOrEqual(0);
  }
  for (const id of ["swirl", "curse"]) {
    await page.goto(`${WIPE}/${id}`);
    await expect(page.getByRole("grid")).toBeVisible();
    await expect(page.getByTestId("mechanic-pull")).toBeVisible();
    expect(await overflow(), id).toBeLessThanOrEqual(0);
  }
});
