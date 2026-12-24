// apps/web/e2e/throughput.spec.ts
//
// Damage taken on the Throughput tab, on SYNTH01's wipe: the page opens with its sentence, each raid cooldown has a
// lane that says what it met, the focus player's lanes lead and no one's go, and each hit of a window has a page.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { HOSTED_API } from "./support/env";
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
