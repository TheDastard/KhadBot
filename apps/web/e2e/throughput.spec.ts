// apps/web/e2e/throughput.spec.ts
//
// Damage taken on the Throughput tab, on SYNTH01's wipe: the page opens with its sentence, each raid cooldown has a
// lane that says what it met, the focus player's lanes lead and no one's go, and each hit of a window has a page.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { HOSTED_API, INPUT_BUDGET_MS } from "./support/env";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const TAB = "/r/SYNTH01/p/1/throughput";
const HIT = `${TAB}/windows/cataclysm/2`;
const answer = (page: Page) => page.getByTestId("throughput-answer");
const lanes = (page: Page) => page.locator("[data-healer-lane]");
const laneNames = (page: Page) => lanes(page).evaluateAll((els) => els.map((el) => el.textContent ?? ""));

test("the first thing under the tabs is the sentence, and it is no one's score", async ({ page }) => {
  await page.goto(TAB);
  await expect(answer(page).getByRole("heading")).toHaveText("A raid cooldown was up 1 of the 2 times Synth Cataclysm hit.");
  const first = await page.getByRole("main").evaluate((main) => {
    const headings = [...main.querySelectorAll("h1, h2, h3")].filter((h) => !h.closest("[data-testid='pull-header']"));
    return headings[0]?.closest("[data-testid]")?.getAttribute("data-testid");
  });
  expect(first).toBe("throughput-answer");
  await expect(page.getByTestId("lanes-sentence")).toHaveText("The one raid cooldown cast before the wipe was up as Synth Cataclysm hit.");
  await expect(page.locator("[data-tab=throughput]")).toContainText("1");
});

test("the focus player's lanes move to the top and no one else's go", async ({ page }) => {
  // SYNTH01 has one raid cooldown in it: two more casts, by players whose names sort before and after.
  await page.route(`${HOSTED_API}/v1/reports/SYNTH01/pulls/1/timeline*`, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const own = body.cooldowns.find((c: { category: string; target: string }) => c.category === "defensive" && c.target === "raid");
    for (const [caster, t_ms] of [["Alphadps", 8_000], ["Tankyboi", 30_000]] as const) {
      body.cooldowns.push({ ...own, caster, t_ms, end_ms: t_ms + 4_000, ref: `ev:SYNTH01:1:cd:${own.spell_id}:${caster}` });
    }
    await route.fulfill({ response, json: body });
  });
  await page.goto(TAB);
  await expect(lanes(page)).toHaveCount(3);
  const everyone = await laneNames(page);
  expect(everyone.map((name) => name.slice(0, 5))).toEqual(["Alpha", "Healz", "Tanky"]);
  await expect(page.getByText("The log doesn't show who the healers are, so every lane is here.")).toBeVisible();

  await page.goto(`${TAB}?follow=1`);
  await expect(lanes(page).first()).toContainText("Tankyboi");
  await expect(lanes(page)).toHaveCount(3);
  expect((await laneNames(page)).map((name) => name.slice(0, 5))).toEqual(["Tanky", "Alpha", "Healz"]);
});

test("a hit's name opens its page, which steps to the others and keeps to the pull", async ({ page }) => {
  await page.goto(TAB);
  await page.getByTestId("section-windows").getByRole("link", { name: "Synth Cataclysm #2" }).click();
  await expect(page).toHaveURL(new RegExp(`${HIT}$`));
  await expect(answer(page)).toContainText("Synth Cataclysm #2");
  await expect(page.locator("[data-marker][aria-current='true']")).toHaveAttribute("data-marker", "ev:SYNTH01:1:win:cataclysm:2");
  await expect(page.getByTestId("window-cooldowns")).toBeVisible();
  await expect(page.getByTestId("window-lowest").locator("li").first()).toBeVisible();

  await page.getByRole("navigation", { name: "Damage windows" }).getByRole("link", { name: "‹ Synth Cataclysm #1" }).click();
  await expect(page).toHaveURL(/\/windows\/cataclysm\/1$/);
  await expect(answer(page)).toContainText("Synth Link Totem was up for Synth Cataclysm #1");
  await page.getByRole("link", { name: "‹ All damage taken" }).click();
  await expect(page).toHaveURL(new RegExp(`${TAB}$`));
  await page.goBack();
  await expect(answer(page)).toContainText("Synth Cataclysm #1");
});

test("a hit the pull never had says so over the list", async ({ page }) => {
  await page.goto(`${TAB}/windows/cataclysm/9`);
  await expect(page.getByText("Synth Cataclysm #9 didn't hit on this pull.")).toBeVisible();
  await expect(page.getByTestId("section-windows")).toBeVisible();
});

test("on a phone a hit's page opens with the hit in view beside the names, and nothing runs off the side", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(HIT);
  const hit = page.locator("[data-marker='ev:SYNTH01:1:win:cataclysm:2']");
  await expect(hit).toBeVisible();
  const [box, labels] = [await hit.boundingBox(), await page.locator("[data-slice-labels]").boundingBox()];
  expect(box!.x).toBeGreaterThan(labels!.x + labels!.width);
  expect(box!.x + box!.width).toBeLessThan(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("a hit's page is accessible in both themes", async ({ page }) => {
  await page.goto(HIT);
  const ready = async () => {
    await expect(page.locator("[data-marker]").first()).toBeVisible();
    await expect(page.getByTestId("window-lowest").locator("li").first()).toBeVisible();
  };
  await ready();
  await expectAccessible(page, { ready });
});

// ---------------------------------------------------------------------------
// The other views
// ---------------------------------------------------------------------------

const views = (page: Page) => page.getByRole("navigation", { name: "Throughput views" });
const BOSS = "Synthetic Boss";

test("the views are pages of the tab, each opening with its own sentence", async ({ page }) => {
  await page.goto(TAB);
  await views(page).getByRole("link", { name: "Burn windows" }).click();
  await expect(page).toHaveURL(new RegExp(`${TAB}/burns$`));
  await expect(page.getByTestId("burns-answer")).toContainText("No burn windows are known for this boss.");

  await views(page).getByRole("link", { name: "Tanks" }).click();
  await expect(page).toHaveURL(new RegExp(`${TAB}/tanks$`));
  await expect(page.getByTestId("tanks-answer").getByRole("heading")).toBeVisible();
  await expect(page.getByRole("heading", { name: `Who held ${BOSS}` })).toBeVisible();
  await expect(page.locator(`[data-tank-boss="${BOSS}"] [data-marker]`).first()).toBeVisible();
  await expect(views(page).getByRole("link", { name: "Tanks" })).toHaveAttribute("aria-current", "page");

  await page.goBack();
  await expect(page.getByTestId("burns-answer")).toBeVisible();
  await page.goBack();
  await expect(answer(page)).toBeVisible();
});

test("the Tanks view is accessible in both themes, and keeps to a phone's width", async ({ page }) => {
  await page.goto(`${TAB}/tanks`);
  const ready = async () => {
    await expect(page.locator(`[data-tank-boss="${BOSS}"] [data-marker]`).first()).toBeVisible();
  };
  await ready();
  await expectAccessible(page, { ready });
  await page.setViewportSize({ width: 390, height: 844 });
  await ready();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("each view answers inside its budget", { tag: "@budget" }, async ({ page }, testInfo) => {
  await page.goto(TAB);
  await expect(answer(page)).toBeVisible();
  for (const route of ["burn-windows", "tanks"]) {
    const url = `${HOSTED_API}/v1/reports/SYNTH01/pulls/1/${route}`;
    await page.request.get(url);
    const from = Date.now();
    expect((await page.request.get(url)).ok()).toBe(true);
    const took = Date.now() - from;
    testInfo.annotations.push({ type: "budget", description: `${route} ${took} ms` });
    expect(took, route).toBeLessThan(200);
  }
  // Each view once first: the budget is opening it with its data loaded.
  for (const name of ["Burn windows", "Tanks", "Damage taken"]) await views(page).getByRole("link", { name }).click();
  for (const [name, testId] of [["Burn windows", "burns-answer"], ["Tanks", "tanks-answer"]] as const) {
    const ms = await page.evaluate(
      async ({ name, testId }) => {
        const link = [...document.querySelectorAll<HTMLAnchorElement>("nav[aria-label='Throughput views'] a")].find(
          (a) => a.textContent === name,
        )!;
        const from = performance.now();
        link.click();
        while (!document.querySelector(`[data-testid='${testId}']`)) await new Promise((r) => requestAnimationFrame(r));
        await new Promise((r) => setTimeout(r, 0));
        return performance.now() - from;
      },
      { name, testId },
    );
    testInfo.annotations.push({ type: "budget", description: `${name} ${ms.toFixed(0)} ms` });
    expect(ms, name).toBeLessThan(INPUT_BUDGET_MS);
  }
});

test("no page but their own asks for the burn windows or the tanks", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (request) => {
    const url = request.url();
    if (url.startsWith(HOSTED_API) && /\/(burn-windows|tanks)$/.test(new URL(url).pathname)) asked.push(url);
  });
  const pull = "/r/SYNTH01/p/1";
  for (const path of [pull, TAB, HIT, `${pull}/mechanics`, `${pull}/deaths`, `${pull}/replay`]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
  }
  expect(asked).toEqual([]);
});
