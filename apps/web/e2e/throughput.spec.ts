// apps/web/e2e/throughput.spec.ts
//
// Damage taken on the Throughput tab, on SYNTH01's wipe: the page opens with its sentence, each raid cooldown has a
// lane that says what it met, and the focus player's lanes lead and no one's go.

import type { Page } from "@playwright/test";

import { HOSTED_API } from "./support/env";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const TAB = "/r/SYNTH01/p/1/throughput";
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
