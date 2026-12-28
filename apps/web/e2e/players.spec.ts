// apps/web/e2e/players.spec.ts
//
// The Players tab and a player's page, on SYNTH01: the list has a group for each known role and one for the rest, a
// player with nothing over the limits reads so, a page shows what is theirs, and it is kept on another pull.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const TAB = "/r/SYNTH01/p/1/players";
const list = (page: Page) => page.getByTestId("players-list");
const answer = (page: Page) => page.getByTestId("player-answer");
/** SYNTH01's actor IDs. */
const HEALZ = 2;
const ALPHA = 3;

test("the list groups tanks apart from players whose role isn't known", async ({ page }) => {
  await page.goto(TAB);
  await expect(list(page).getByRole("heading", { level: 2 }).first()).toContainText("of 5 players have failures that stand out.");
  await expect(list(page).locator("tbody")).toHaveCount(2);
  await expect(list(page).locator("tbody[data-group=tank] [data-player]")).toHaveCount(1);
  await expect(list(page).locator("tbody[data-group=unknown] [data-player]")).toHaveCount(4);
  await expect(page.getByTestId("roles-unknown")).toContainText("4 players");
  await expect(list(page).getByRole("columnheader")).toHaveText(["Player", "Failures", "Damage from failed mechanics", "Death"]);
});

test("a name opens the player's page, which says what is theirs and steps to the next", async ({ page }) => {
  await page.goto(TAB);
  await list(page).getByRole("link", { name: "Alphadps" }).click();
  await expect(page).toHaveURL(new RegExp(`${TAB}/${ALPHA}$`));
  await expect(answer(page)).toHaveText("Alphadps died at 0:08 to Synth Swirl.");
  await expect(page.getByTestId("player-deaths").locator("[data-verdict]")).toHaveText("Avoidable");
  await expect(page.getByTestId("player-work").locator("li")).toHaveCount(2);
  await expect(page.getByTestId("player-failures").locator("tbody tr")).toHaveCount(1);
  await page.getByTestId("player-nav").getByRole("link", { name: "All players" }).click();
  await expect(page).toHaveURL(new RegExp(`${TAB}$`));
  await page.goBack();
  await expect(answer(page)).toContainText("Alphadps");
});

test("a player with nothing over the limits reads that nothing stands out, on this pull and on another", async ({ page }) => {
  await page.goto(`${TAB}/${HEALZ}`);
  await expect(answer(page)).toHaveText("Nothing stands out this pull.");
  await expect(page.getByTestId("player-cooldowns")).toContainText("up for Synth Cataclysm #1");
  await page.getByRole("complementary", { name: "Pulls" }).locator('a[data-fight="2"]').click();
  await expect(page).toHaveURL(new RegExp(`/r/SYNTH01/p/2/players/${HEALZ}$`));
  await expect(page.getByTestId("player-page")).toHaveAttribute("data-player", String(HEALZ));
});

test("on a phone nothing runs off the side", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of [TAB, `${TAB}/${ALPHA}`]) {
    await page.goto(path);
    await expect(page.locator("[data-testid=players-list], [data-testid=player-page]")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await expect(page.locator("[data-pull-tabs] [aria-current]")).toBeInViewport({ ratio: 1 });
  }
});

test("the list and a player's page are accessible in both themes", async ({ page }) => {
  test.slow(); // three pages, each reloaded and scanned twice, which outlast the default 30 s on a slow machine
  await page.goto(TAB);
  await expectAccessible(page, { ready: async () => void (await expect(list(page)).toBeVisible()) });
  // One page with a death and failures, one with cooldown casts.
  await page.goto(`${TAB}/${ALPHA}`);
  await expectAccessible(page, { ready: async () => void (await expect(page.getByTestId("player-deaths")).toBeVisible()) });
  await page.goto(`${TAB}/${HEALZ}`);
  await expectAccessible(page, {
    ready: async () => void (await expect(page.getByTestId("player-cooldowns").locator("li").first()).toBeVisible()),
  });
});
