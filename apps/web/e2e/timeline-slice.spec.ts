// apps/web/e2e/timeline-slice.spec.ts
//
// The fixed slice of the timeline on the Throughput tab (components/timeline/slice/slice.tsx), on SYNTH01: its markers open
// the pop-up replay and take focus back, it has a keyboard path, it ignores the reader's saved layout, and its link
// opens the same rows in the timeline.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const PAGE = "/r/SYNTH01/p/1/throughput";
const slice = (page: Page) => page.getByTestId("section-damage-taken").locator("[data-slot='timeline-slice']");
const markers = (page: Page) => slice(page).locator("[data-marker]");
const channels = (page: Page, attribute: string) =>
  page.locator(`[${attribute}]`).evaluateAll((els, name) => els.map((el) => el.getAttribute(name)), attribute);

async function open(page: Page) {
  await page.goto(PAGE);
  await expect(markers(page).first()).toBeVisible();
}

test("a marker opens the replay at its moment, and closing gives focus back to it", async ({ page }) => {
  await open(page);
  const marker = markers(page).first();
  await marker.click();
  const window = page.getByTestId("context-panel");
  await expect(window.getByRole("tab", { name: "Replay" })).toHaveAttribute("aria-selected", "true");
  await expect(page).toHaveURL(/throughput\?.*ref=/);
  // The slice stays in view beside the window, so the next marker can be pressed.
  await expect(marker).toBeInViewport();
  await page.keyboard.press("Escape");
  await expect(window).toHaveCount(0);
  await expect(marker).toBeFocused();
});

test("the keyboard reaches every marker, and Enter opens its moment", async ({ page }) => {
  await open(page);
  const total = await markers(page).count();
  await slice(page).locator("[data-marker][tabindex='0']").focus();
  await page.keyboard.press("Home");
  const seen = new Set<string | null>();
  for (let i = 0; i < total; i++) {
    seen.add(await page.evaluate(() => document.activeElement?.getAttribute("data-marker") ?? null));
    await page.keyboard.press("ArrowRight");
  }
  expect(seen.size).toBe(total);
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("context-panel")).toBeVisible();
});

test("the saved layout changes nothing here, and the link opens these rows without touching it", async ({ page }) => {
  await open(page);
  const rows = await channels(page, "data-label-channel");
  expect(rows).toContain("taken-vs-healing");
  const own = '{"v":1,"preset":"custom","enabled":["deaths"],"order":["deaths"],"mechanicsOpen":false}';
  await page.evaluate((value) => window.localStorage.setItem("khadbot-timeline-channels", value), own);
  await page.reload();
  await expect(markers(page).first()).toBeVisible();
  expect(await channels(page, "data-label-channel")).toEqual(rows);

  await slice(page).getByRole("link", { name: "Open in timeline" }).click();
  await expect(page.getByTestId("timeline-visit")).toContainText("Showing Survival, from Throughput.");
  await expect(page.locator("[data-label-channel]").first()).toBeVisible();
  // The timeline has no lanes per healer while it knows no healer: the same casts are in Raid defensives.
  const shown = rows.map((id) => (id === "healer-cooldowns" ? "raid-defensives" : id));
  expect(await channels(page, "data-label-channel")).toEqual(expect.arrayContaining(shown));
  expect(await page.evaluate(() => window.localStorage.getItem("khadbot-timeline-channels"))).toBe(own);
});

test("the Throughput tab with its slice is accessible in both themes", async ({ page }) => {
  await open(page);
  await expectAccessible(page, { ready: () => expect(markers(page).first()).toBeVisible() });
});
