// apps/web/e2e/boss-art.spec.ts
//
// Boss art on the hosted API (the dev loop with WCL replay). The stack's bucket holds no portraits in CI, so each test
// answers `GET /v1/art/encounters` itself: a portrait for every boss it names, as a path on the API's origin (the
// listing's own form), served as a generated PNG, and no thumbnail, so every thumbnail shows its fallback. What the
// API serves for an uploaded portrait is covered by its unit tests (tests/unit/api/test_art.py).
//
// The Raids page reads QkVa6GHRK8yfrTbw, the Raids spec's recorded public report; the pull page reads SYNTH01 fight 1
// (seeded, readable by the test users).

import type { Page } from "@playwright/test";
import type { components } from "@khadbot/api-client";

import { expectAccessible } from "./support/axe";
import { HOSTED_API, WEB_URL } from "./support/env";
import { expect, test } from "./support/fixtures";

type Lookup = components["schemas"]["ReportLookup"];

const PUBLIC = "QkVa6GHRK8yfrTbw";
const PULL = "/r/SYNTH01/p/1";
const SYNTH_ENCOUNTER = 90001;
const SYNTH_BOSS = "Synthetic Boss";
const PORTRAIT_PATH = "/e2e-art/portrait.png";
const CORS = { "access-control-allow-origin": WEB_URL, "access-control-allow-credentials": "true" };
// A 2 by 2 opaque PNG, standing in for a 128 by 64 journal portrait.
const TEST_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEklEQVR4nGOMspvHwMDAxAAGAA5uAToaGCg+AAAAAElFTkSuQmCC",
  "base64",
);

/** Answer the art listing with a portrait for each of `bosses` (encounter ID and name), and serve that portrait. */
async function servePortraits(page: Page, bosses: { encounter_id: number; name: string }[]): Promise<void> {
  await page.route(/\/v1\/art\/encounters$/, (route) =>
    route.fulfill({
      status: 200,
      headers: CORS,
      contentType: "application/json",
      body: JSON.stringify({
        encounters: bosses.map((b) => ({ ...b, portrait_url: PORTRAIT_PATH, thumbnail_url: null })),
        attribution: "Boss art is the property of Blizzard Entertainment, Inc.",
      }),
    }),
  );
  await page.route(`${HOSTED_API}${PORTRAIT_PATH}`, (route) => route.fulfill({ status: 200, contentType: "image/png", body: TEST_PNG }));
}

/** The image has loaded and has a size (not a broken image). */
async function loaded(img: import("@playwright/test").Locator): Promise<boolean> {
  return img.evaluate((el) => (el as HTMLImageElement).complete && (el as HTMLImageElement).naturalWidth > 0);
}

test.describe("on the Raids page", () => {
  test("an encounter row shows the 48 by 24 portrait from the API's origin", async ({ page, request }) => {
    const res = await request.get(`${HOSTED_API}/v1/lookup/report`, { params: { source: PUBLIC } });
    expect(res.status()).toBe(200);
    const group = ((await res.json()) as Lookup).groups[0]!;
    await servePortraits(page, [{ encounter_id: group.encounter_id, name: group.encounter_name }]);
    await page.goto(`/?source=${PUBLIC}`);
    const row = page.getByTestId("night-card").getByTestId("encounter-row").filter({ hasText: group.encounter_name }).first();
    const portrait = row.getByTestId("boss-portrait");
    await expect(portrait).toHaveAttribute("src", `${HOSTED_API}${PORTRAIT_PATH}`);
    await expect.poll(() => loaded(portrait)).toBe(true);
    expect(await portrait.boundingBox()).toMatchObject({ width: 48, height: 24 });
    await expect(page.getByTestId("art-attribution")).toContainText("Blizzard");
  });

  test("with the art listing failing every place falls back and the search still works", async ({ page }) => {
    await page.route(/\/v1\/art\/encounters$/, (route) => route.fulfill({ status: 500, headers: CORS, body: "{}" }));
    await page.goto(`/?source=${PUBLIC}`);
    await expect(page.getByTestId("night-card").getByTestId("encounter-row").first()).toBeVisible();
    await expect(page.getByTestId("boss-portrait")).toHaveCount(0);
    await expect(page.getByTestId("art-attribution")).toHaveCount(0);
  });
});

test.describe("on the pull page", () => {
  test.use({ user: "alice" });

  test("the heading shows the 96 by 48 portrait and the rail a thumbnail fallback", async ({ page }) => {
    await servePortraits(page, [{ encounter_id: SYNTH_ENCOUNTER, name: SYNTH_BOSS }]);
    await page.goto(PULL);
    const header = page.getByTestId("pull-header");
    const portrait = header.getByTestId("boss-portrait");
    await expect(portrait).toBeVisible();
    await expect.poll(() => loaded(portrait)).toBe(true);
    expect(await portrait.boundingBox()).toMatchObject({ width: 96, height: 48 });
    await expect(header.getByRole("heading", { level: 1 })).toContainText(SYNTH_BOSS);

    const group = page.locator(`#pull-list [data-group="${SYNTH_ENCOUNTER}"]`).first();
    const thumb = group.getByTestId("boss-thumbnail");
    await expect(thumb).toHaveAttribute("data-art", "fallback");
    expect(await thumb.boundingBox()).toMatchObject({ width: 28, height: 28 });
    await expect(group).toContainText(SYNTH_BOSS);
    await expect(page.getByTestId("art-attribution")).toBeVisible();
    await expectAccessible(page, { ready: () => expect(portrait).toBeVisible() });
  });

  test("a portrait that fails to load leaves the names alone, with no broken image", async ({ page }) => {
    await servePortraits(page, [{ encounter_id: SYNTH_ENCOUNTER, name: SYNTH_BOSS }]);
    await page.route(`${HOSTED_API}${PORTRAIT_PATH}`, (route) => route.fulfill({ status: 404, body: "" }));
    await page.goto(PULL);
    await expect(page.getByTestId("pull-header").getByRole("heading", { level: 1 })).toContainText(SYNTH_BOSS);
    await expect(page.getByTestId("boss-portrait")).toHaveCount(0);
    await expect(page.locator(`#pull-list [data-group="${SYNTH_ENCOUNTER}"]`).first()).toBeVisible();
  });
});
