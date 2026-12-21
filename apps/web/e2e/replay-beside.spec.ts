// apps/web/e2e/replay-beside.spec.ts
//
// The replay's raid frames and the Beside layout on the hosted API (the dev loop with WCL replay):
//   - SYNTH01 fight 1 (60 s, always seeded). The dev loop serves it without the synthetic encounter file, so its
//     positions carry no encounter debuff and its specs are synthetic (no role): each test here adds the debuff the
//     API gives it with that file (Curse, ability 900601, on Tankyboi from 0:14 to 0:30, as the API's own tests
//     check) and a tank role for Tankyboi to the real response, so the frames have something to show. Everything
//     else is the API's.
//       - the frames name each player's role, health and debuffs, and change with the playhead;
//       - the switch to Beside: the replay and the timeline in one row, the rail folded, the Moments list under the
//         timeline; a scrub moves the timeline's following window and the frames' debuffs; a reload keeps Beside and
//         the URL never names it; a narrow window shows Stacked;
//       - axe in Beside, light and dark;
//       - the switch's budget: under 100 ms from the click to the new layout drawn, with no request (@budget).
//   - H7z1fqDXjRTFnbtg fight 15 (when E2E_REPORTS includes it): real roles from the players' specs, as T and H tags.

import type { Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { E2E_REPORTS } from "./support/env";
import { expect, test } from "./support/fixtures";
import { ensurePullLoaded, LOAD_TIMEOUT_MS } from "./support/pulls";

test.use({ user: "alice" });

const SYNTH = "/r/SYNTH01/p/1";
const CURSE = 900601;

const canvas = (page: Page) => page.getByTestId("replay-canvas");
const urlT = (page: Page) => new URL(page.url()).searchParams.get("t");

/** The SYNTH01 positions as the API serves them, plus the curse on Tankyboi and his tank role (see the header). */
async function withCurse(page: Page) {
  await page.route(/\/v1\/reports\/SYNTH01\/pulls\/1\/positions/, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as {
      actors: Array<{ id: number; name: string; kind: string; role?: string | null }>;
      debuffs: Array<{ actor_id: number; intervals: unknown[] }>;
    };
    const tank = body.actors.find((a) => a.name === "Tankyboi")!;
    tank.role = "tank";
    if (!body.debuffs.some((d) => d.actor_id === tank.id)) {
      body.debuffs.push({
        actor_id: tank.id,
        intervals: [
          { ability_id: CURSE, mechanic_id: "curse", start_ms: 14_000, end_ms: 30_000, stacks: [{ t_ms: 14_000, n: 1 }] },
        ],
      });
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  });
}

async function openReplay(page: Page, url = SYNTH) {
  await page.goto(url);
  await expect(page.getByTestId("pull-header")).toBeVisible();
  await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
}

/** Move the playhead with the replay's slider, as a reader dragging it would. */
async function scrubTo(page: Page, ms: number) {
  await page.getByTestId("replay-slider").evaluate((el: HTMLInputElement, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, String(value));
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }, ms);
  await expect.poll(() => urlT(page)).toBe(String(ms));
}

const frame = (page: Page, name: string) =>
  page.getByTestId("replay-roster").getByRole("button", { name: new RegExp(`^${name},`) });

async function useBeside(page: Page) {
  await page.getByTestId("layout-switch").getByRole("button", { name: "Beside" }).click();
  await expect(page.locator("[data-replay-layout]")).toHaveAttribute("data-replay-layout", "beside");
}

test.beforeEach(async ({ page }) => {
  await withCurse(page);
});

test.describe("raid frames", () => {
  test("name each player's role, health and encounter debuffs at the playhead", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=20000`);
    await page.getByRole("tab", { name: "Raid" }).click();
    const tank = frame(page, "Tankyboi");
    await expect(tank).toHaveAccessibleName(/^Tankyboi, Tank, \d+% health, Curse, 10\.0 s left$/);
    await expect(tank.locator("[data-role-icon]")).toHaveAttribute("data-role-icon", "shield");
    await expect(tank.locator(`[data-icon-ability-id="${CURSE}"]`)).toBeVisible();
    await expect(frame(page, "Healz")).toHaveAccessibleName(/no encounter debuffs$/);
    // Alphadps dies at 0:08.
    await expect(frame(page, "Alphadps")).toHaveAccessibleName("Alphadps, dead");
    await expect(page.getByTestId("debuff-key")).toContainText("Curse");
    await expect(page.getByTestId("debuff-key")).toContainText("Player buffs and other debuffs are hidden");
    // Past the curse's end it's gone.
    await scrubTo(page, 35_000);
    await expect(tank).toHaveAccessibleName(/no encounter debuffs$/);
    // A click follows the player and shows their card.
    await tank.click();
    await expect(tank).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("followed-card")).toContainText("No encounter debuffs at 0:35");
    await expect(page.getByTestId("replay-follow-chip")).toContainText("Following Tankyboi");
  });
});

test.describe("Beside", () => {
  test("the timeline's window and the frames' debuffs follow the playhead", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=5000`);
    await useBeside(page);
    await expect(page.getByTestId("rail-folded")).toBeVisible();
    await expect(page.getByTestId("moments-beside")).toBeVisible();
    await expect(page.getByTestId("moments-slot").getByTestId("replay-moments")).toBeVisible();
    // A 30 s window on a 60 s pull, so it has room to move.
    await page.getByTestId("timeline-window").getByRole("button", { name: "30 s" }).click();
    const label = page.getByTestId("timeline-follow-label");
    await expect(label).toHaveAttribute("data-start", "0");
    await expect(page.getByTestId("timeline-viewport")).toHaveAttribute("data-zoom", "2");
    await expect(page.getByTestId("follow-strip")).toBeVisible();

    await scrubTo(page, 20_000);
    await expect(label).toHaveAttribute("data-start", "5000");
    await expect(label).toContainText("0:05 – 0:35, following the playhead");
    const tank = frame(page, "Tankyboi");
    await expect(tank).toHaveAccessibleName(/Curse, 10\.0 s left$/);
    const viewport = page.getByTestId("timeline-viewport");
    const scrollAt20 = await viewport.evaluate((el) => el.scrollLeft);
    expect(scrollAt20).toBeGreaterThan(0);

    await scrubTo(page, 45_000);
    await expect(label).toHaveAttribute("data-start", "30000");
    await expect(tank).toHaveAccessibleName(/no encounter debuffs$/);
    expect(await viewport.evaluate((el) => el.scrollLeft)).toBeGreaterThan(scrollAt20);
    await page.screenshot({ path: test.info().outputPath("beside.png"), fullPage: false });
  });

  test("is remembered in this browser, never in the URL, and falls back to Stacked when narrow", async ({ page }) => {
    await openReplay(page);
    await useBeside(page);
    expect(new URL(page.url()).search).not.toMatch(/beside|layout/i);
    await page.reload();
    await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
    await expect(page.locator("[data-replay-layout]")).toHaveAttribute("data-replay-layout", "beside");
    await expect(page.getByTestId("layout-switch").getByRole("button", { name: "Beside" })).toHaveAttribute("aria-pressed", "true");

    await page.setViewportSize({ width: 1200, height: 900 });
    await expect(page.locator("[data-replay-layout]")).toHaveAttribute("data-replay-layout", "stacked");
    await expect(page.getByTestId("layout-fallback")).toBeVisible();
    await expect(page.getByTestId("layout-switch").getByRole("button", { name: "Beside" })).toBeDisabled();
    await expect(page.getByTestId("rail-toggle")).toBeVisible();
    await expect(page.getByRole("tab", { name: "Moments" })).toBeVisible();

    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(page.locator("[data-replay-layout]")).toHaveAttribute("data-replay-layout", "beside");
    await page.getByTestId("layout-switch").getByRole("button", { name: "Stacked" }).click();
    await expect(page.locator("[data-replay-layout]")).toHaveAttribute("data-replay-layout", "stacked");
  });

  test("has no serious accessibility violations", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=20000`);
    await useBeside(page);
    await expectAccessible(page, {
      include: "main",
      ready: async () => {
        await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
        await expect(page.locator("[data-replay-layout]")).toHaveAttribute("data-replay-layout", "beside");
        await expect(frame(page, "Tankyboi")).toHaveAccessibleName(/Curse/);
      },
    });
  });

  test("switches layout in under 100 ms without a request", { tag: "@budget" }, async ({ page }, info) => {
    await openReplay(page, `${SYNTH}?t=20000`);
    await page.waitForLoadState("networkidle");
    const requests: string[] = [];
    page.on("request", (r) => {
      if (r.url().includes("/v1/")) requests.push(r.url());
    });
    // From the click to the frame after the new layout is in the DOM, measured in the page, each way, five times.
    const times = await page.evaluate(async () => {
      const root = document.querySelector("[data-replay-layout]")!;
      const button = (name: string) =>
        [...document.querySelectorAll<HTMLButtonElement>("[data-testid=layout-switch] button")].find((b) => b.textContent === name)!;
      const once = (target: string, name: string) =>
        new Promise<number>((resolve) => {
          const start = performance.now();
          const observer = new MutationObserver(() => {
            if (root.getAttribute("data-replay-layout") !== target) return;
            observer.disconnect();
            requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now() - start)));
          });
          observer.observe(root, { attributes: true, attributeFilter: ["data-replay-layout"] });
          button(name).click();
        });
      const out: number[] = [];
      for (let i = 0; i < 5; i++) {
        out.push(await once("beside", "Beside"));
        out.push(await once("stacked", "Stacked"));
      }
      return out;
    });
    await page.waitForTimeout(500);
    const max = Math.max(...times);
    info.annotations.push({ type: "budget", description: `layout_switch_max_ms=${max.toFixed(2)}` });
    console.log(`BUDGET layout_switch_ms=${times.map((t) => t.toFixed(1)).join(",")}`);
    console.log(`BUDGET layout_switch_max_ms=${max.toFixed(2)}`);
    console.log(`BUDGET layout_switch_requests=${requests.length}`);
    expect(requests, "requests while switching layouts").toEqual([]);
    expect(max, "layout switch, click to drawn").toBeLessThan(100);
  });
});

// ---------------------------------------------------------------------------
// Real roles on a recorded pull
// ---------------------------------------------------------------------------

const LONG = { code: "H7z1fqDXjRTFnbtg", fight: 15 };

test.describe("recorded roles", () => {
  test.skip(!E2E_REPORTS.includes(LONG.code), `needs E2E_REPORTS to include ${LONG.code}`);

  test.beforeAll(async ({ browser }) => {
    test.setTimeout(LOAD_TIMEOUT_MS);
    await ensurePullLoaded(browser, LONG.code, LONG.fight);
  });

  test("tanks and healers carry the shield and the cross from their specs", async ({ page }) => {
    await page.goto(`/r/${LONG.code}/p/${LONG.fight}?t=120000`);
    await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 60_000 });
    await page.getByRole("tab", { name: "Raid" }).click();
    const roster = page.getByTestId("replay-roster");
    await expect(roster.locator("[data-role-icon=shield]")).toHaveCount(2);
    expect(await roster.locator("[data-role-icon=cross]").count()).toBeGreaterThanOrEqual(2);
    await expect(roster.getByRole("button", { name: /, Tank, / })).toHaveCount(2);
    await page.screenshot({ path: test.info().outputPath("recorded-frames.png") });
  });
});
