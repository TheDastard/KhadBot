// apps/web/e2e/replay-moments.spec.ts
//
// Moments on the replay's floor, on SYNTH01 fight 1 (the dev loop with WCL replay; generated positions on a plain
// grid):
//   - a finding's ref chip on Summary moves the playhead, so Replay opens at its moment and spot; the spot clicked on
//     the floor selects it quietly (the Moments card), and "Open evidence" opens the record in the inspector;
//   - every placed marker kind opens at its spot: deaths are SYNTH01's own; a cluster with a hit, a failed hit judged
//     by nearest_carrier blame and an enemy cast are added to its real timeline response here, beside its own
//     mechanics' markers;
//   - a failure judged by position writes the distance its record holds;
//   - the lens dims who the moment doesn't involve, is remembered in the browser and not the URL, and works from the
//     keyboard; axe passes with a moment selected, in both themes;
//   - Moments opens on the key moments: every step the Summary shows is one, and choosing one moves the playhead, opens
//     no window and says why it mattered, in both layouts, with the Raid and Layers tabs beside it;
//   - the budget (@budget): a ref opened on the page to the replay drawn at its moment.
//
// The findings come from a route that answers SYNTH01's findings request with one finding citing a real death:
// reviews in this suite write and delete findings for SYNTH01 (review.spec.ts), so this spec scripts its own.
//
// The canvas reports what it drew last (`data-ms`, `data-selection`, `data-spots` as JSON screen points with roles,
// `data-distance`, `data-dimmed`), which the tests read instead of pixels.

import type { Page, Route } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { INPUT_BUDGET_MS } from "./support/env";
import { expect, test } from "./support/fixtures";

test.use({ user: "alice" });

const SUMMARY = "/r/SYNTH01/p/1";
const SYNTH = `${SUMMARY}/replay`;
const DEATH = "ev:SYNTH01:1:death:2"; // Gammadps at 0:23, placed from their latest sample
const MECH = "ev:SYNTH01:1:mech:e2e_prey";
const CAST = "ev:SYNTH01:1:mech:e2e_bolt";
const FAILED_HIT = "ev:SYNTH01:1:event:900001";
const MAP = 900001;
const place = (x: number, y: number) => ({ x, y, uimap_id: MAP, sample_age_ms: 0 });

/** One cluster (first hit, a failed hit judged by nearest_carrier blame) and one placed enemy cast, near the raid. */
const ADDED = {
  mechanics: [
    {
      mechanic_id: "e2e_prey",
      name: "E2E Prey",
      cluster: 1,
      t_ms: 33_000,
      end_ms: 33_400,
      hits: 2,
      failures: 1,
      failed_players: ["Healz"],
      ref: MECH,
      blame_state: "alive",
      place: place(1019, 514),
      failed_hits: [
        {
          event_ref: FAILED_HIT,
          t_ms: 33_200,
          target: "Betadps",
          player: "Healz",
          place: place(1023, 519),
          distance_yd: 2.4,
          blamed_place: place(1027, 523),
        },
      ],
    },
  ],
  failures: [
    {
      t_ms: 36_000,
      mechanic_id: "e2e_bolt",
      player: null,
      target: null,
      ref: CAST,
      failure: 1,
      event_ref: "ev:SYNTH01:1:event:999001",
      place: place(1030, 516),
    },
  ],
};

async function withAddedMarkers(page: Page) {
  await page.route(/\/v1\/reports\/SYNTH01\/pulls\/1\/timeline/, async (route: Route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.mechanics = [...body.mechanics, ...ADDED.mechanics];
    body.failures = [...body.failures, ...ADDED.failures];
    await route.fulfill({ response, json: body });
  });
}

async function withFinding(page: Page) {
  await page.route(/\/v1\/reports\/SYNTH01\/pulls\/1\/findings/, (route) =>
    route.fulfill({
      json: {
        total: 1,
        truncated: false,
        findings: [
          {
            cache_key: "e2e-replay-moments",
            created_at: "2026-12-20T00:00:00Z",
            pull_key: "SYNTH01:1",
            stale: false,
            flagged: false,
            unknowns: [],
            produced_by: { encfile_hash: null, events_hashes: {}, graph_version: "e2e", model_id: "fake", prompt_version: "e2e" },
            findings: [
              { id: "e2e-1", claim: "Gammadps died with nothing pressed", confidence: "high", refs: [DEATH], scope: "pull" },
            ],
          },
        ],
      },
    }),
  );
}

const canvas = (page: Page) => page.getByTestId("replay-canvas");
const urlParam = (page: Page, name: string) => new URL(page.url()).searchParams.get(name);

async function openReplay(page: Page, url = SYNTH) {
  await page.goto(url);
  await expect(page.getByTestId("pull-header")).toBeVisible();
  await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
}

/** Moments opens on the key ones; the markers added here are in All. */
const showAll = (page: Page) => page.getByRole("group", { name: "Show moments" }).getByRole("button", { name: /^All/ }).click();

type DrawnSpot = { role: string; x: number; y: number };
const spots = async (page: Page): Promise<DrawnSpot[]> => JSON.parse((await canvas(page).getAttribute("data-spots")) ?? "[]");

/** Click the canvas at a point in its own pixels. */
async function clickFloor(page: Page, x: number, y: number) {
  await canvas(page).scrollIntoViewIfNeeded();
  const box = (await canvas(page).boundingBox())!;
  await page.mouse.click(box.x + x, box.y + y);
}

test.describe("SYNTH01", () => {
  test("a finding's ref chip moves the replay to its spot, and the floor leads back to the inspector", async ({ page }) => {
    await withFinding(page);
    await page.goto(`${SUMMARY}?t=5000`);
    const chip = page.getByTestId("section-findings").locator(`a[data-ref="${DEATH}"]`);
    await chip.click();
    // The chip opens the record over Summary and moves the playhead to the death; popped out, the record stays open
    // while Replay opens on the death at the player's place.
    await expect(page.getByRole("dialog", { name: "Death 2" })).toBeVisible();
    await expect.poll(() => urlParam(page, "t")).toBe("23000");
    await page.getByRole("button", { name: "Pop out" }).click();
    await page.getByRole("navigation", { name: "Pull pages" }).getByRole("link", { name: "Replay" }).click();
    await expect(page).toHaveURL(/\/p\/1\/replay\?/);
    await expect(page.getByTestId("context-panel")).toHaveAttribute("data-mode", "inspector");
    await expect(canvas(page)).toHaveAttribute("data-ms", "23000");
    await expect(canvas(page)).toHaveAttribute("data-selection", DEATH);
    const [spot] = await spots(page);
    expect(spot).toMatchObject({ role: "death" });
    // Out to the floor: the inspector leaves the page live.
    await page.getByRole("button", { name: "Close" }).click();
    await expect(page.getByTestId("context-panel")).toHaveCount(0);
    // The death's mark, clicked on its ring, selects it quietly: the Moments card, no window.
    await clickFloor(page, spot!.x + 15, spot!.y);
    await expect.poll(() => urlParam(page, "ref")).toBe(DEATH);
    const card = page.getByTestId("replay-moment-card");
    await expect(card).toContainText("Gammadps");
    await expect(card).toContainText("Shown on the floor at 0:23.0");
    await expect(page.getByTestId("context-panel")).toHaveCount(0);
    await expect(page.getByTestId("replay-moments").getByRole("button", { pressed: true })).toContainText("Gammadps");
    // And back to the evidence, beside the replay.
    await card.getByRole("button", { name: "Open evidence" }).click();
    const inspector = page.getByTestId("context-panel");
    await expect(inspector).toHaveAttribute("data-mode", "inspector");
    await expect(page.getByRole("dialog", { name: "Death 2" })).toBeVisible();
    expect(urlParam(page, "t")).toBe("23000");
  });

  test("every placed marker kind opens at its spot", async ({ page }) => {
    await withAddedMarkers(page);
    const cases: Array<{ ref: string; c?: number; t: string; roles: string[] }> = [
      { ref: "ev:SYNTH01:1:death:1", t: "8000", roles: ["death"] },
      { ref: MECH, c: 1, t: "33000", roles: ["hit", "failed", "blamed"] },
      { ref: FAILED_HIT, t: "33200", roles: ["failed", "blamed"] },
      { ref: CAST, t: "36000", roles: ["cast"] },
    ];
    for (const k of cases) {
      const query = new URLSearchParams({ ref: k.ref, ...(k.c ? { c: String(k.c) } : {}) });
      await openReplay(page, `${SYNTH}?${query}`);
      await expect.poll(() => urlParam(page, "t"), { message: k.ref }).toBe(k.t);
      await expect(canvas(page)).toHaveAttribute("data-selection", k.ref);
      expect((await spots(page)).map((s) => s.role), k.ref).toEqual(k.roles);
    }
  });

  test("a failure judged by position writes its record's distance, and its marks select it on the floor", async ({ page }) => {
    await withAddedMarkers(page);
    await openReplay(page, `${SYNTH}?t=30000`);
    // Select the cluster from its Moments row: the playhead moves and the spots show, the window stays closed.
    await showAll(page);
    await page.getByTestId("replay-moments").getByRole("button", { name: /E2E Prey/ }).click();
    await expect.poll(() => urlParam(page, "ref")).toBe(MECH);
    expect(urlParam(page, "c")).toBe("1");
    expect(urlParam(page, "t")).toBe("33000");
    await expect(page.getByTestId("context-panel")).toHaveCount(0);
    await expect(canvas(page)).toHaveAttribute("data-distance", "2.4 yd");
    await expect(page.getByTestId("replay-moment-check")).toHaveText("Measured by the rule: 2.4 yd");
    // The cast's ring on the floor selects the cast.
    await page.getByRole("button", { name: "Next moment" }).click();
    await expect.poll(() => urlParam(page, "ref")).toBe(CAST);
    expect(urlParam(page, "f")).toBe("1");
    const [cast] = await spots(page);
    expect(cast).toMatchObject({ role: "cast" });
    // Back at the cast's moment with nothing selected, its ring (22 px out at its first frame) selects it.
    await page.goto(`${SYNTH}?t=36000`);
    await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
    await clickFloor(page, cast!.x + 22, cast!.y);
    await expect.poll(() => urlParam(page, "ref")).toBe(CAST);
    expect(urlParam(page, "f")).toBe("1");
    await expect(page.getByTestId("replay-moment-card")).toContainText(/e2e bolt/i);
  });

  test("the lens dims who the moment doesn't involve, from the keyboard, remembered in the browser", async ({ page }) => {
    await withAddedMarkers(page);
    await openReplay(page, `${SYNTH}?t=30000`);
    await showAll(page);
    await page.getByTestId("replay-moments").getByRole("button", { name: /E2E Prey/ }).click();
    await expect(canvas(page)).toHaveAttribute("data-ms", "33000");
    const lens = page.getByTestId("replay-lens");
    await expect(lens.getByRole("button", { name: "Everyone" })).toHaveAttribute("aria-pressed", "true");
    await expect(canvas(page)).toHaveAttribute("data-dimmed", "0");
    await lens.getByRole("button", { name: "This moment" }).focus();
    await page.keyboard.press("Enter");
    await expect(lens.getByRole("button", { name: "This moment" })).toHaveAttribute("aria-pressed", "true");
    // Betadps (hit) and Healz (charged) stay bright; everyone else alive and drawn is dimmed.
    await expect(canvas(page)).toHaveAttribute("data-dimmed", /^[1-9]/);
    const players = Number(await canvas(page).getAttribute("data-players"));
    expect(Number(await canvas(page).getAttribute("data-dimmed"))).toBe(players - 2);
    expect(new URL(page.url()).search).not.toContain("lens");
    await page.goto(`${SYNTH}?t=33000`);
    await expect(page.getByTestId("replay-lens").getByRole("button", { name: "This moment" })).toHaveAttribute("aria-pressed", "true");
    // Followed with nobody followed dims nobody, and says why.
    await page.getByTestId("replay-lens").getByRole("button", { name: "Followed" }).click();
    await expect(page.getByTestId("replay-lens-note")).toHaveText("Follow a player to dim everyone else");
    await expect(canvas(page)).toHaveAttribute("data-dimmed", "0");
    await page.getByTestId("replay-lens").getByRole("button", { name: "Everyone" }).click();
  });

  test("the key moments hold every step of the Summary, and choosing one opens no window, in both layouts", async ({ page }) => {
    await page.goto(SUMMARY);
    const steps = page.getByTestId("summary-steps").locator("[data-step]");
    await expect(steps.first()).toBeVisible();
    const count = await steps.count();
    await openReplay(page, `${SYNTH}?t=0`);
    const rows = page.getByTestId("replay-moments").getByRole("button");
    await expect(page.locator('[data-key^="step:"]')).toHaveCount(count);
    expect(await rows.count()).toBeLessThanOrEqual(12);
    for (const layout of ["Stacked", "Beside"]) {
      await page.getByTestId("layout-switch").getByRole("button", { name: layout }).click();
      const last = page.locator('[data-key^="step:"]').last();
      for (const row of [last, rows.first()]) {
        const key = await row.getAttribute("data-key");
        const before = urlParam(page, "t");
        await row.click();
        await expect.poll(() => urlParam(page, "t")).not.toBe(before);
        await expect(row).toHaveAttribute("aria-pressed", "true");
        await expect(page.locator(`[data-why="${key}"]`)).toBeVisible();
        await expect(row).toBeInViewport({ ratio: 0.95 });
        await expect(canvas(page)).toHaveAttribute("data-ms", urlParam(page, "t")!);
        await expect(page.getByTestId("context-panel")).toHaveCount(0);
      }
      await page.getByRole("tab", { name: "Raid" }).click();
      await expect(page.getByTestId("replay-roster")).toBeVisible();
      await page.getByRole("tab", { name: "Layers" }).click();
      await expect(page.getByRole("checkbox", { name: /All names/ })).toBeVisible();
      if (layout === "Stacked") await page.getByRole("tab", { name: "Moments" }).click();
    }
  });

  test("the key moments and the Why card have no serious accessibility violations", async ({ page }) => {
    await openReplay(page, `${SYNTH}?t=0`);
    const choose = () => page.getByTestId("replay-moments").getByRole("button").last().click();
    await choose();
    await expectAccessible(page, {
      include: "[data-testid=replay]",
      ready: async () => {
        await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
        await page.keyboard.press("Escape");
        await choose();
        await expect(page.locator("[data-why]")).toBeVisible();
      },
    });
  });

  test("a moment's card has no serious accessibility violations", async ({ page }) => {
    await withAddedMarkers(page);
    await openReplay(page, `${SYNTH}?t=30000`);
    await showAll(page);
    await page.getByTestId("replay-moments").getByRole("button", { name: /E2E Prey/ }).click();
    await expect(page.getByTestId("replay-moment-card")).toBeVisible();
    // A reload with ?ref opens the window as always; the scan is of the replay, with its card, behind it.
    await expectAccessible(page, {
      include: "[data-testid=replay]",
      ready: async () => {
        await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
        await page.keyboard.press("Escape");
        await showAll(page);
        await page.getByTestId("replay-moments").getByRole("button", { name: /E2E Prey/ }).click();
        await expect(page.getByTestId("replay-moment-card")).toBeVisible();
      },
    });
  });
});

test.describe("budgets", () => {
  test("a ref opened on the page to the replay at its moment", { tag: "@budget" }, async ({ page }, info) => {
    await openReplay(page, `${SYNTH}?t=5000`);
    await expect(page.locator(`[data-marker="${DEATH}"]`)).toBeVisible();
    // Click the death's timeline marker in the page and time it to the canvas drawing its moment with its spot.
    const times = await page.evaluate(async (ref) => {
      const c = document.querySelector<HTMLCanvasElement>("[data-testid=replay-canvas]")!;
      const marker = document.querySelector<HTMLElement>(`[data-marker="${ref}"]`)!;
      const out: number[] = [];
      for (let i = 0; i < 5; i++) {
        // Away from it first: another moment, no ref.
        const url = new URL(window.location.href);
        url.search = "?t=5000";
        window.history.replaceState(null, "", url);
        window.dispatchEvent(new PopStateEvent("popstate"));
        await new Promise((r) => setTimeout(r, 300));
        const start = performance.now();
        const drawn = new Promise<void>((resolve) => {
          const o = new MutationObserver(() => {
            if (c.dataset.ms === "23000" && c.dataset.selection === ref) {
              o.disconnect();
              resolve();
            }
          });
          o.observe(c, { attributes: true, attributeFilter: ["data-ms", "data-selection"] });
        });
        marker.click();
        await drawn;
        out.push(performance.now() - start);
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
        await new Promise((r) => setTimeout(r, 300));
      }
      return out;
    }, DEATH);
    const max = Math.max(...times);
    info.annotations.push({ type: "budget", description: `replay_ref_jump_max_ms=${max.toFixed(2)}` });
    console.log(`BUDGET replay_ref_jump_ms=${times.map((t) => t.toFixed(1)).join(",")} max=${max.toFixed(2)}`);
    expect(max, "a ref to the replay drawn at its moment").toBeLessThan(INPUT_BUDGET_MS);
  });
});
