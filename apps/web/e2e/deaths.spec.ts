// apps/web/e2e/deaths.spec.ts
//
// The Deaths pages on the seeded SYNTH01 pulls (one wipe, one kill): the list and each death's page say the verdict
// and reason the API serves, the keyboard walks them, Back finds the list as it was, and each state that isn't the
// usual one (nothing, no encounter file, loading, a failed request, no positions, no health readings) is its own.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { HOSTED_API, WEB_URL } from "./support/env";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const WIPE = "/r/SYNTH01/p/1";
const API_DEATHS = /\/v1\/reports\/SYNTH01\/pulls\/1\/deaths$/;
const WORDS = {
  avoidable: "Avoidable",
  raid: "Raid problem",
  survivable: "Survivable",
  check: "To check",
  none: "No clear answer",
} as const;

interface Served {
  has_encounter_file: boolean;
  deaths: Array<{
    ref: string;
    t_ms: number;
    player: { name: string };
    killer: { kind: string; id: string } | null;
    killer_name: string | null;
    verdict: keyof typeof WORDS | null;
    reason: { parts: Array<{ text: string }> };
  }>;
}

const served = async (page: Page, fight = 1): Promise<Served> =>
  (await page.request.get(`${HOSTED_API}/v1/reports/SYNTH01/pulls/${fight}/deaths`)).json() as Promise<Served>;
const text = (sentence: { parts: Array<{ text: string }> }) => sentence.parts.map((p) => p.text).join("");
const list = (page: Page) => page.getByTestId("section-deaths");
const one = (page: Page) => page.getByTestId("death-page");

/** Answer a route's requests with its own answer, changed. */
async function rewrite(page: Page, url: RegExp, change: (body: Served) => void): Promise<void> {
  await page.route(url, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as Served;
    change(body);
    await route.fulfill({ response, json: body });
  });
}

/** The same killer in the same moment for every death but the first, as three who died together. */
const together = (body: Served) => {
  const [, second, ...rest] = body.deaths;
  rest.forEach((d, i) => {
    d.t_ms = second!.t_ms + 100 * (i + 1);
    d.killer = second!.killer;
    d.killer_name = second!.killer_name;
  });
};

const failure = (status: number, code: string) => ({
  status,
  json: { code, message: "no" },
  headers: { "access-control-allow-origin": WEB_URL, "access-control-allow-credentials": "true" },
});

test("the list and each death's page say what the API serves, and the tab counts as the header does", async ({ page }) => {
  // The wipe's tab has the count before the wipe, not every death; the kill has no cutoff.
  for (const [fight, line, counted] of [
    [1, "4 deaths, 3 before the wipe", "3"],
    [2, "1 death", "1"],
  ] as const) {
    const data = await served(page, fight);
    expect(data.deaths.length).toBeGreaterThan(0);
    await page.goto(`/r/SYNTH01/p/${fight}/deaths`);
    await expect(page.getByTestId("deaths-line")).toHaveText(line);
    await expect(page.locator('[data-tab="deaths"] [data-tab-number]')).toHaveText(counted);
    for (const d of data.deaths) {
      const row = list(page).locator(`li[data-death="${d.ref}"]`);
      await expect(row).toContainText(d.player.name);
      await expect(row.locator("[data-verdict]")).toHaveText(WORDS[d.verdict!]);
      await expect(row.getByTestId("death-reason")).toHaveText(text(d.reason));
    }
    for (const d of data.deaths) {
      await list(page).locator(`li[data-death="${d.ref}"] [data-death-ref]`).click();
      await expect(one(page)).toHaveAttribute("data-death", d.ref);
      await expect(one(page).getByTestId("death-reason-line")).toHaveText(text(d.reason));
      await expect(one(page).getByTestId("death-who").locator("[data-verdict]")).toHaveText(WORDS[d.verdict!]);
      await expect(one(page).locator("[data-check]")).toHaveCount(3);
      expect(await one(page).locator("[data-check]").evaluateAll((rows) => rows.map((r) => r.getAttribute("data-check")))).toEqual(
        ["time", "ready", "hit"],
      );
      await page.goBack();
    }
  }
});

test("only the Deaths tab asks for the verdicts; the others still have its number", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (request) => {
    if (API_DEATHS.test(request.url())) asked.push(request.url());
  });
  const number = page.locator('[data-tab="deaths"] [data-tab-number]');
  await page.goto(WIPE);
  await expect(page.getByTestId("summary-verdict")).toBeVisible();
  await expect(number).toHaveText("3");
  for (const [tab, shows] of [
    ["mechanics", "section-mechanics"],
    ["throughput", "section-windows"],
    ["replay", "replay"],
  ] as const) {
    await page.locator(`[data-tab="${tab}"]`).click();
    await expect(page.getByTestId(shows)).toBeVisible();
    await expect(number).toHaveText("3");
  }
  expect(asked).toEqual([]);
  await page.locator('[data-tab="deaths"]').click();
  await expect(list(page)).toBeVisible();
  expect(asked).toHaveLength(1);
});

test("a death's page has its health, its replay and who else it hit", async ({ page }) => {
  await page.goto(`${WIPE}/deaths/3`);
  await expect(page.getByTestId("death-graph").locator("svg [data-health-line]")).toBeVisible();
  await expect(page.getByTestId("graph-marks").locator('li[data-kind="death"]')).toHaveCount(1);
  await expect(page.getByTestId("death-replay").getByTestId("mini-replay")).toBeVisible();
  await expect(page.getByTestId("death-others")).toBeVisible();
  const every = page.getByTestId("every-event").getByRole("button");
  await every.click();
  await expect(page.getByTestId("every-event").locator("tbody tr").first()).toBeVisible();
});

test("previous, next and All deaths work by keyboard", async ({ page }) => {
  await page.goto(`${WIPE}/deaths`);
  const first = list(page).locator("li[data-death] [data-death-ref]").first();
  await first.focus();
  await page.keyboard.press("Enter");
  // Each step waits for the page itself: the address changes before the page does.
  const shown = (n: number) => expect(one(page)).toHaveAttribute("data-death", `ev:SYNTH01:1:death:${n}`);
  await shown(1);
  await expect(page.locator('[data-nav="previous"]')).toHaveCount(0);
  await page.locator('[data-nav="next"]').focus();
  await page.keyboard.press("Enter");
  await shown(2);
  await page.locator('[data-nav="previous"]').focus();
  await page.keyboard.press("Enter");
  await shown(1);
  await page.locator('[data-nav="all"]').focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/deaths(\?|$)/);
  // The death last looked at has the focus again.
  await expect(first).toBeFocused();
  await page.goBack();
  await expect(page).toHaveURL(/\/deaths\/1/);
});

test("Back restores the list's scroll and its open rows", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 420 });
  await rewrite(page, API_DEATHS, together);
  await page.goto(`${WIPE}/deaths`);
  const fold = list(page).getByRole("button", { name: "3 died together" });
  await fold.click();
  const names = list(page).getByRole("list", { name: "The 3 deaths" }).locator("[data-death-ref]");
  await expect(names).toHaveCount(3);
  await names.last().scrollIntoViewIfNeeded();
  const at = await page.evaluate(() => window.scrollY);
  expect(at).toBeGreaterThan(0);
  await names.last().click();
  await expect(one(page)).toBeVisible();
  await page.goBack();
  await expect(fold).toHaveAttribute("aria-expanded", "true");
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(at);
});

test("deaths in one moment fold into a row that says when their verdicts differ", async ({ page }) => {
  const data = await served(page);
  await rewrite(page, API_DEATHS, together);
  await page.goto(`${WIPE}/deaths`);
  const verdicts = new Set(data.deaths.slice(1).map((d) => d.verdict));
  expect(verdicts.size).toBeGreaterThan(1);
  await expect(list(page).getByTestId("fold-verdict")).toHaveText("Verdicts differ");
  await list(page).getByRole("button", { name: "3 died together" }).click();
  const shown = list(page).getByRole("list", { name: "The 3 deaths" }).locator("[data-verdict]");
  await expect(shown).toHaveText(data.deaths.slice(1).map((d) => WORDS[d.verdict!]));
});

test("Summary's link to a death opens its page", async ({ page }) => {
  // The line for the focus player links to their death; player 1 is Tankyboi, who dies last.
  const died = (await served(page)).deaths.find((d) => d.player.name === "Tankyboi")!;
  await page.goto(`${WIPE}?follow=1`);
  await page.getByTestId("summary-you").getByRole("link", { name: "See the death" }).click();
  await expect(one(page)).toHaveAttribute("data-death", died.ref);
});

test("a death's record leads to its page", async ({ page }) => {
  await page.goto(`${WIPE}/deaths`);
  await list(page).locator('a[data-ref="ev:SYNTH01:1:death:2"]').first().click();
  await page.getByTestId("context-panel").getByRole("link", { name: "Open full page" }).click();
  await expect(one(page)).toHaveAttribute("data-death", "ev:SYNTH01:1:death:2");
});

test("no deaths, and a boss with no encounter file, are each said", async ({ page }) => {
  await rewrite(page, API_DEATHS, (body) => {
    body.deaths = [];
  });
  await page.goto(`${WIPE}/deaths`);
  await expect(list(page).getByText("No one died on this pull.")).toBeVisible();
  await page.unroute(API_DEATHS);
  await rewrite(page, API_DEATHS, (body) => {
    body.has_encounter_file = false;
  });
  await page.goto(`${WIPE}/deaths`);
  await expect(list(page).getByText("No rules for this boss yet", { exact: false })).toBeVisible();
});

test("loading, a failed request and a death that isn't there", async ({ page }) => {
  let failing = true;
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(API_DEATHS, async (route) => {
    await held;
    await (failing ? route.fulfill(failure(404, "pull_not_found")) : route.fallback());
  });
  await page.goto(`${WIPE}/deaths`);
  await expect(page.getByTestId("deaths-loading")).toBeVisible();
  release();
  await expect(page.getByRole("heading", { name: "This pull's deaths couldn't be read" })).toBeVisible();
  failing = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(list(page)).toBeVisible();

  await page.goto(`${WIPE}/deaths/99`);
  await expect(page.getByText("This pull has no death 99.")).toBeVisible();
  await expect(list(page)).toBeVisible();
});

test("a death without positions or health readings says so and keeps the rest", async ({ page }) => {
  await page.route(/\/pulls\/1\/positions/, (route) => route.fulfill(failure(404, "positions_unavailable")));
  await page.route(/\/pulls\/1\/health\?/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), t_ms: [], pct: [], refs: [] } });
  });
  await page.goto(`${WIPE}/deaths/2`);
  await expect(page.getByTestId("death-replay")).toContainText("No positions for this pull");
  await expect(page.getByTestId("no-readings")).toBeVisible();
  await expect(page.getByTestId("graph-marks")).toBeVisible();
  await expect(one(page).locator("[data-check]")).toHaveCount(3);
});

test("a phone's width never scrolls the page sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await rewrite(page, API_DEATHS, together);
  for (const url of [`${WIPE}/deaths`, `${WIPE}/deaths/3`]) {
    await page.goto(url);
    await expect(url.endsWith("3") ? page.getByTestId("graph-marks") : list(page)).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), url).toBeLessThanOrEqual(0);
  }
});

test("the list passes axe in both themes, folds open", async ({ page }) => {
  await rewrite(page, API_DEATHS, together);
  await page.goto(`${WIPE}/deaths`);
  await expectAccessible(page, {
    ready: async () => {
      const fold = list(page).getByRole("button", { name: "3 died together" });
      await expect(fold).toBeVisible();
      if ((await fold.getAttribute("aria-expanded")) !== "true") await fold.click();
    },
  });
});

test("a death's page passes axe in both themes, every event open", async ({ page }) => {
  await page.goto(`${WIPE}/deaths/3`);
  await expectAccessible(page, {
    ready: async () => {
      await page.getByTestId("every-event").getByRole("button").click();
      await expect(page.getByTestId("every-event").locator("tbody tr").first()).toBeVisible();
      await expect(page.getByTestId("death-graph").locator("svg [data-health-line]")).toBeVisible();
    },
  });
});
