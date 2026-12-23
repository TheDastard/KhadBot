// apps/web/e2e/timeline-links.spec.ts
//
// A link that opens the timeline in one of its presets (components/timeline/visit.ts), on SYNTH01: the reader's own
// layout, stored in the browser as `khadbot-timeline-channels`, stays the same to the byte through every change, a
// reload and Back, until "Keep this layout"; the address alone opens the same view in another browser; and what
// happens to the preset when the reader goes to another tab or pull.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { USERS } from "./support/env";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const KEY = "khadbot-timeline-channels";
const DEATHS = "/r/SYNTH01/p/1/deaths";
/** A layout of the reader's own, as the app saves it. */
const OWN =
  '{"v":1,"preset":"custom","enabled":["deaths","mechanics"],"order":["deaths","mechanics","taken-vs-healing","dispels","damage-windows","raid-defensives","externals","burn-windows","raid-buffs","offensives","utility","damage-done"],"mechanicsOpen":false,"damageSourcesOpen":true,"labelWidth":210}';

const stored = (page: Page) => page.evaluate((key) => window.localStorage.getItem(key), KEY);
const line = (page: Page) => page.getByTestId("timeline-visit");
const preset = (page: Page, name: string) =>
  page.getByRole("group", { name: "Channel preset" }).getByRole("button", { name, exact: true });
const rows = (page: Page) =>
  page.locator("[data-label-channel]").evaluateAll((els) => els.map((el) => el.getAttribute("data-label-channel")));

async function openFromDeaths(page: Page, own = OWN) {
  await page.goto(DEATHS);
  await page.evaluate(([key, own]) => window.localStorage.setItem(key!, own!), [KEY, own]);
  await page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]').first().click();
  await page.getByTestId("context-panel").getByRole("button", { name: "Open in timeline" }).click();
  await expect(line(page)).toContainText("Showing Survival, from Deaths. Your own layout is untouched.");
}

test("nothing done during a visit changes the saved layout, until Keep this layout", async ({ page }) => {
  await openFromDeaths(page);
  const same = async (after: string) => expect(await stored(page), after).toBe(OWN);
  await same("opening");
  await expect(preset(page, "Survival")).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: /^Channels/ }).click();
  await page.getByRole("checkbox", { name: /^Utility/ }).check();
  await page.getByRole("button", { name: "Move Deaths up" }).click();
  await page.keyboard.press("Escape");
  await expect(line(page)).toContainText("with your changes");
  await same("rows");
  await page.getByRole("button", { name: "Show each mechanic" }).click();
  await same("a fold");
  await page.getByRole("separator", { name: /label/i }).press("ArrowRight");
  await same("the label column");
  await preset(page, "Everything").click();
  // The rows are Everything's; the label column is still as wide as they made it.
  await expect(line(page)).toContainText("Showing Everything, from Deaths, with your changes.");
  await expect(page).toHaveURL(/preset=everything&from=deaths/);
  await same("another preset");
  await page.reload();
  await expect(line(page)).toContainText("Showing Everything, from Deaths.");
  await same("a reload");
  await page.goBack();
  await expect(page.getByTestId("section-deaths")).toBeVisible();
  await same("Back");
  await page.goForward();
  await expect(line(page)).toContainText("Showing Everything");

  await line(page).getByRole("button", { name: "Back to my layout" }).click();
  await expect(line(page)).toHaveCount(0);
  await expect(page).not.toHaveURL(/preset=|from=/);
  await same("Back to my layout");
  expect(await rows(page)).toEqual(["deaths", "mechanics"]);

  await openFromDeaths(page);
  const shown = await rows(page);
  await line(page).getByRole("button", { name: "Keep this layout" }).click();
  await expect(line(page)).toHaveCount(0);
  await expect(page).not.toHaveURL(/preset=|from=/);
  await expect(preset(page, "Survival")).toBeFocused();
  expect(JSON.parse((await stored(page))!)).toMatchObject({ v: 1, preset: "survival", labelWidth: 210 });
  await page.reload();
  await expect(page.locator("[data-label-channel]").first()).toBeVisible();
  expect(await rows(page)).toEqual(shown);
});

test("the address opens the same view in another browser", async ({ page, browser }) => {
  await openFromDeaths(page);
  const view = async (p: Page) => ({
    rows: await rows(p),
    line: await line(p).innerText(),
    ringed: await p.locator('[data-marker][aria-pressed="true"]').getAttribute("data-marker"),
    zoom: await p.getByTestId("timeline-viewport").getAttribute("data-zoom"),
    span: await p.locator("[data-view-box]").getAttribute("aria-valuetext"),
    window: await p.getByTestId("context-panel").count(),
  });
  const url = page.url();
  expect(new URL(url).search).toMatch(/t=\d+-\d+/);
  // Carol, since the account tests sign Bob out.
  const other = await browser.newContext({ storageState: USERS.carol, viewport: page.viewportSize() });
  await other.route(/^https?:\/\/(?!localhost[:/]|127\.0\.0\.1[:/])/, (route) => route.abort());
  const friend = await other.newPage();
  await friend.goto(url);
  await expect(friend.locator('[data-marker][aria-pressed="true"]')).toBeVisible();
  expect(await view(friend)).toEqual(await view(page));
  expect(await stored(friend)).toBeNull();
  await other.close();
});

test("another pull keeps the preset, another tab ends the visit", async ({ page }) => {
  await openFromDeaths(page);
  await page.locator('a[href*="/p/2/replay"]').first().click();
  await expect(page).toHaveURL(/\/p\/2\/replay\?.*preset=survival&from=deaths/);
  await expect(line(page)).toContainText("Showing Survival, from Deaths.");
  await line(page).getByRole("button", { name: "Back to Deaths" }).click();
  await expect(page).toHaveURL(/\/p\/2\/deaths(\?(?!.*preset=).*)?$/);
  await page.locator("[data-pull-tabs]").getByRole("link", { name: "Replay" }).click();
  await expect(page.locator("[data-label-channel]").first()).toBeVisible();
  await expect(line(page)).toHaveCount(0);
  expect(await stored(page)).toBe(OWN);
});

test("the line, and the channel list beside the chart, pass axe in both themes", async ({ page }) => {
  // With the labels at their narrowest the list fits beside the chart.
  await openFromDeaths(page, OWN.replace('"labelWidth":210', '"labelWidth":150'));
  await expectAccessible(page, {
    ready: async () => {
      await expect(line(page)).toBeVisible();
      await page.getByRole("button", { name: /^Channels/ }).click();
      await expect(page.getByRole("region", { name: "Channels" })).toBeVisible();
    },
  });
});
