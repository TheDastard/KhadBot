// apps/web/e2e/tabs.spec.ts
//
// Moving around a pull's pages, on SYNTH01 (the dev loop with WCL replay; fight 1 is a 60 s wipe, fight 2 an 80 s kill):
//   - a tab change asks for neither the overview nor the timeline again, however long the page has been open, and keeps
//     the playhead, the followed player and an open inspector; leaving Replay stops playback;
//   - links to a pull made before it had tabs open their record over Summary;
//   - the rail keeps the tab, the moment and the followed player, and says so when the new pull lacks the subject;
//   - Back and Forward across tabs, pulls and reports keep the address, the open tab and the page in step, and a list's
//     scroll comes back;
//   - every tab's address loads directly; tab and rail links carry a whole address for a new tab or a copy;
//   - the budget (@budget): click to the new tab's first painted frame, on SYNTH01, and on H7z1fqDXjRTFnbtg fight 15
//     (the longest recorded pull) when E2E_REPORTS includes it.
//
// SYNTH01 is the only report the suite can count on, so the report boundary is crossed to SYNTH02, a name under which
// this spec answers with SYNTH01's own responses.

import type { Locator, Page } from "@playwright/test";

import { E2E_REPORTS, INPUT_BUDGET_MS } from "./support/env";
import { expect, test } from "./support/fixtures";
import { ensurePullLoaded, LOAD_TIMEOUT_MS } from "./support/pulls";

test.use({ user: "alice" });

const PULL = "/r/SYNTH01/p/1";
const OTHER_PULL = "/r/SYNTH01/p/2";

/** Each tab's segment and what it shows once its data is in. */
const TABS = {
  summary: { path: "", shows: "summary-verdict" },
  deaths: { path: "/deaths", shows: "section-deaths" },
  mechanics: { path: "/mechanics", shows: "section-mechanics" },
  throughput: { path: "/throughput", shows: "section-windows" },
  players: { path: "/players", shows: "players-list" },
  replay: { path: "/replay", shows: "replay-canvas" },
} as const;
type Tab = keyof typeof TABS;
const ORDER = Object.keys(TABS) as Tab[];

const tabLink = (page: Page, tab: Tab) => page.locator(`[data-tab="${tab}"]`);
const railRow = (page: Page, fight: number) =>
  page.getByRole("complementary", { name: "Pulls" }).locator(`a[data-fight="${fight}"]`);
const canvas = (page: Page) => page.getByTestId("replay-canvas");
const param = (page: Page, name: string) => new URL(page.url()).searchParams.get(name);

/** The address, the lit tab, the lit pull and the page shown all say the same. */
async function expectAt(page: Page, pull: string, tab: Tab, query: Record<string, string | null> = {}) {
  await expect.poll(() => new URL(page.url()).pathname).toBe(`${pull}${TABS[tab].path}`);
  await expect(page.locator('[data-pull-tabs] [aria-current="page"]')).toHaveAttribute("data-tab", tab);
  await expect(page.locator('#pull-list [aria-current="page"]')).toHaveAttribute("data-fight", pull.split("/").at(-1)!);
  await expect(page.getByTestId(TABS[tab].shows)).toBeVisible();
  for (const other of ORDER) if (other !== tab) await expect(page.getByTestId(TABS[other].shows)).toHaveCount(0);
  for (const [name, value] of Object.entries(query)) expect(param(page, name), name).toBe(value);
}

async function openTab(page: Page, tab: Tab) {
  await tabLink(page, tab).click();
  await expect(page.getByTestId(TABS[tab].shows)).toBeVisible();
}

test("a tab change never asks for the overview or the timeline again, minutes later either", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (r) => {
    const read = /\/v1\/reports\/[^/]+\/pulls\/1(\/timeline)?$/.exec(r.url());
    if (read) asked.push(read[1] ? "timeline" : "overview");
  });
  // A review ending does ask again (lib/queries.test.tsx), and the review spec runs some on this pull beside this test.
  await page.route(/\/pulls\/1\/review$/, (route) => route.abort());
  await page.clock.install();
  await page.goto(PULL);
  await expect(page.getByTestId("section-findings")).toBeVisible();
  for (const tab of [...ORDER, "summary" as const]) await openTab(page, tab);
  expect(asked.sort()).toEqual(["overview", "timeline"]);
  // Past the default stale time, and past the time a query nothing reads is kept.
  await page.clock.fastForward("06:00");
  for (const tab of [...ORDER, "summary" as const]) await openTab(page, tab);
  expect(asked).toEqual(["overview", "timeline"]);
});

test("the playhead, the followed player and an open inspector stay across tabs", async ({ page }) => {
  await page.goto(`${PULL}/replay?t=20000`);
  await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
  await page.getByRole("tab", { name: "Raid" }).click();
  await page.getByTestId("replay-roster").getByRole("button", { name: /^Tankyboi,/ }).click();
  await expect.poll(() => param(page, "follow")).toBe("1");
  for (const tab of ["throughput", "mechanics", "deaths", "summary"] as const) {
    await openTab(page, tab);
    await expectAt(page, PULL, tab, { t: "20000", follow: "1", ref: null });
  }
  // A record opened off Replay moves the playhead, and popped out it stays open on the way there.
  await openTab(page, "deaths");
  await page.getByTestId("section-deaths").locator('a[data-ref="ev:SYNTH01:1:death:2"]').click();
  await expect.poll(() => param(page, "t")).toBe("23000");
  await page.getByRole("button", { name: "Pop out" }).click();
  await openTab(page, "replay");
  await expect(canvas(page)).toHaveAttribute("data-ms", "23000");
  await expect(canvas(page)).toHaveAttribute("data-selection", "ev:SYNTH01:1:death:2");
  await expect(page.getByTestId("replay-follow-chip")).toContainText("Following Tankyboi");
  await expect(page.getByTestId("context-panel")).toHaveAttribute("data-mode", "inspector");
});

test("leaving Replay stops playback at that moment", async ({ page }) => {
  await page.goto(`${PULL}/replay?t=5000`);
  await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
  await page.getByRole("button", { name: "Play", exact: true }).click();
  await expect.poll(async () => Number(await canvas(page).getAttribute("data-ms"))).toBeGreaterThan(5500);
  await openTab(page, "deaths");
  const left = param(page, "t")!;
  expect(Number(left)).toBeGreaterThan(5500);
  await openTab(page, "replay");
  await expect(page.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await expect(canvas(page)).toHaveAttribute("data-ms", left);
  // Both entries hold it: Back to Deaths, Back to the Replay that was left.
  await page.goBack();
  await expectAt(page, PULL, "deaths", { t: left });
  await page.goBack();
  await expectAt(page, PULL, "replay", { t: left });
});

test("a link from before the tabs opens its record over Summary", async ({ page }) => {
  for (const [query, kind, t] of [
    ["ref=ev:SYNTH01:1:death:2", "death", "23000"],
    ["ref=ev:SYNTH01:1:mech:swirl&c=2", "mech", "8000"],
    ["ref=ev:SYNTH01:1:win:cataclysm:2", "win", "40000"],
    ["ref=ev:SYNTH01:1:event:39", "event", "5000"],
    ["ref=ev:SYNTH01:1:pull", "pull", null],
    ["ref=ev:SYNTH01:1:death:2&t=30000", "death", "30000"],
  ] as const) {
    await page.goto(`${PULL}?${query}`);
    await expect(page.getByTestId("context-panel").locator(`[data-panel-kind="${kind}"]`), query).toBeVisible();
    await expect(page.getByTestId("section-findings")).toBeVisible();
    await expect.poll(() => param(page, "t"), query).toBe(t);
    expect(new URL(page.url()).pathname).toBe(PULL);
  }
});

test("the rail keeps the tab, the moment and the followed player, and no ref", async ({ page }) => {
  test.slow(); // every tab loaded, then a change of pull on each: close to the default 30 s on a slow machine
  for (const tab of ORDER) {
    await page.goto(`${PULL}${TABS[tab].path}?t=20000&follow=1`);
    await expect(page.getByTestId(TABS[tab].shows)).toBeVisible();
    await railRow(page, 2).click();
    await expectAt(page, OTHER_PULL, tab, { t: "20000", follow: "1", ref: null });
  }
  // 1:10 is inside fight 2 (80 s) and past the end of fight 1 (60 s).
  await page.goto(`${OTHER_PULL}/deaths?t=70000&follow=1&ref=ev:SYNTH01:2:death:1`);
  await expect(page.getByTestId("context-panel")).toBeVisible();
  await page.getByRole("button", { name: "Pop out" }).click();
  await railRow(page, 1).click();
  await expectAt(page, PULL, "deaths", { t: null, follow: "1", ref: null });
  await expect(page.getByTestId("context-panel")).toHaveCount(0);
});

test("a mechanic keeps its page from pull to pull", async ({ page }) => {
  await page.goto(`${PULL}/mechanics/shadow_bolt`);
  const card = page.getByTestId("mechanic-pull");
  await expect(card.locator("[data-mark=failed]").first()).toBeVisible();
  await railRow(page, 2).click();
  await expect(card).toContainText("Clean all 3 times it came up.");
  expect(new URL(page.url()).pathname).toBe(`${OTHER_PULL}/mechanics/shadow_bolt`);
  await railRow(page, 1).click();
  await expect.poll(() => new URL(page.url()).pathname).toBe(`${PULL}/mechanics/shadow_bolt`);
  await expect(card.locator("[data-mark=failed]").first()).toBeVisible();
});

// An answer still on its way when a test ends would fail the run.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

/** Answer for SYNTH02 with SYNTH01's responses, and cite one of its deaths in fight 1's findings. */
async function withSecondReport(page: Page) {
  await page.route(/SYNTH02/, async (route) => {
    const url = route.request().url();
    if (!/\/v1\//.test(url)) return route.fallback();
    const response = await route.fetch({ url: url.replaceAll("SYNTH02", "SYNTH01") });
    await route.fulfill({ response, body: (await response.text()).replaceAll("SYNTH01", "SYNTH02") });
  });
  await page.route(/\/v1\/reports\/SYNTH01\/pulls\/1\/findings/, (route) =>
    route.fulfill({
      json: {
        total: 1,
        truncated: false,
        findings: [
          {
            cache_key: "e2e-tabs",
            created_at: "2026-12-20T00:00:00Z",
            pull_key: "SYNTH01:1",
            stale: false,
            flagged: false,
            unknowns: [],
            produced_by: { encfile_hash: null, events_hashes: {}, graph_version: "e2e", model_id: "fake", prompt_version: "e2e" },
            findings: [
              { id: "e2e-1", claim: "Also died last night", confidence: "high", refs: ["ev:SYNTH02:2:death:1"], scope: "cross_pull" },
            ],
          },
        ],
      },
    }),
  );
}

test("Back and Forward across tabs, pulls and reports keep the address and the page in step", async ({ page }) => {
  await withSecondReport(page);
  const REPORT = "/r/SYNTH02/p/2";
  const chip = page.getByTestId("section-findings").locator('a[data-ref="ev:SYNTH02:2:death:1"]');
  const steps: Array<{ go: () => Promise<unknown>; at: [string, Tab, Record<string, string | null>] }> = [
    { go: () => page.goto(`${PULL}/deaths?t=20000`), at: [PULL, "deaths", { t: "20000" }] },
    { go: () => tabLink(page, "replay").click(), at: [PULL, "replay", { t: "20000" }] },
    { go: () => railRow(page, 2).click(), at: [OTHER_PULL, "replay", { t: "20000" }] },
    { go: () => tabLink(page, "throughput").click(), at: [OTHER_PULL, "throughput", { t: "20000" }] },
    { go: () => railRow(page, 1).click(), at: [PULL, "throughput", { t: "20000" }] },
    { go: () => tabLink(page, "summary").click(), at: [PULL, "summary", { t: "20000", ref: null }] },
    // Another report's record: that pull, on the same tab, with the record open.
    { go: () => chip.click(), at: [REPORT, "summary", { ref: "ev:SYNTH02:2:death:1" }] },
    {
      go: async () => {
        await page.keyboard.press("Escape");
        await expect(page.getByTestId("context-panel")).toHaveCount(0);
        await tabLink(page, "mechanics").click();
      },
      at: [REPORT, "mechanics", { ref: null }],
    },
  ];
  for (const step of steps) {
    await step.go();
    await expectAt(page, ...step.at);
  }
  // Leaving the report's Summary closed its record first, which its entry keeps.
  steps[6]!.at[2] = { ref: null };
  for (const step of [...steps].reverse().slice(1)) {
    await page.goBack();
    await expectAt(page, ...step.at);
  }
  for (const step of steps.slice(1)) {
    await page.goForward();
    await expectAt(page, ...step.at);
  }
  // The same after a reload in the middle of the list.
  await page.goBack();
  await page.goBack();
  await page.reload();
  await expectAt(page, ...steps[5]!.at);
  await page.goBack();
  await expectAt(page, ...steps[4]!.at);
  await page.goForward();
  await page.goForward();
  await expectAt(page, ...steps[6]!.at);
});

test("a click starts a tab at its top and Back restores the scroll it was left at", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 400 });
  await page.goto(`${PULL}/replay`);
  await expect(canvas(page)).toHaveAttribute("data-players", /^[1-9]/, { timeout: 30_000 });
  await page.evaluate(() => window.scrollTo(0, 700));
  const y = () => page.evaluate(() => Math.round(window.scrollY));
  expect(await y()).toBe(700);
  // Reached from the keyboard: the tabs are off the screen.
  await tabLink(page, "mechanics").evaluate((el: HTMLElement) => el.click());
  await expectAt(page, PULL, "mechanics");
  expect(await y()).toBe(0);
  // Mechanics is too short to scroll as far.
  expect(await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight)).toBeLessThan(700);
  await page.goBack();
  await expectAt(page, PULL, "replay");
  await expect.poll(y).toBe(700);
});

test("every tab's address loads directly and reloads; an address that is no page says so", async ({ page }) => {
  test.slow(); // every tab loaded twice, which outlasts the default 30 s under parallel load
  for (const tab of ORDER) {
    await page.goto(`${PULL}${TABS[tab].path}`);
    await expectAt(page, PULL, tab);
    await page.reload();
    await expectAt(page, PULL, tab);
  }
  for (const path of ["/players/nobody", "/replay/3", "/deaths/1/2"]) {
    await page.goto(`${PULL}${path}`);
    await expect(page.getByRole("heading", { name: "This pull has no such page" })).toBeVisible();
    await expect(page.locator('[data-pull-tabs] [aria-current="page"]')).toHaveCount(0);
  }
  await page.getByRole("link", { name: "Open the summary" }).click();
  await expectAt(page, PULL, "summary");
});

test("tab and rail links carry a whole address for a new browser tab or a copy", async ({ page, context }) => {
  await page.goto(`${PULL}/deaths?t=20000&follow=1`);
  await expect(page.getByTestId("section-deaths")).toBeVisible();
  const opened = async (link: Locator, how: "middle" | "ctrl") => {
    const [other] = await Promise.all([
      context.waitForEvent("page"),
      how === "middle" ? link.click({ button: "middle" }) : link.click({ modifiers: ["ControlOrMeta"] }),
    ]);
    return other;
  };
  for (const how of ["middle", "ctrl"] as const) {
    const replay = await opened(tabLink(page, "replay"), how);
    await expectAt(replay, PULL, "replay", { t: "20000", follow: "1" });
    await replay.close();
    const pull = await opened(railRow(page, 2), how);
    await expectAt(pull, OTHER_PULL, "deaths", { t: "20000", follow: "1" });
    await pull.close();
  }
  // The page they were opened from hasn't moved.
  await expectAt(page, PULL, "deaths", { t: "20000", follow: "1" });
  // What the browser's "Copy link" reads, after the press that opens its menu.
  await tabLink(page, "mechanics").click({ button: "right" });
  expect(await tabLink(page, "mechanics").evaluate((a: HTMLAnchorElement) => a.href)).toMatch(
    /\/r\/SYNTH01\/p\/1\/mechanics\?t=20000&follow=1$/,
  );
});

test("the synthetic pulls have mechanics and damage windows", async ({ page }) => {
  await page.goto(`${PULL}/mechanics`);
  await expect(page.getByTestId("section-mechanics")).toContainText("Synth Swirl");
  await openTab(page, "throughput");
  await expect(page.getByTestId("section-windows").locator("li").first()).toContainText("Cataclysm");
});

// ---------------------------------------------------------------------------
// The budget
// ---------------------------------------------------------------------------

/** Five rounds over every tab: ms from the click to the tab's page painted, and for Replay to its chart painted. */
async function measureTabs(page: Page) {
  return page.evaluate(
    async ({ order, shows }) => {
      const painted = () =>
        new Promise<number>((resolve) => requestAnimationFrame(() => setTimeout(() => resolve(performance.now()), 0)));
      const until = (there: () => boolean) =>
        new Promise<void>((resolve) => {
          if (there()) return resolve();
          const o = new MutationObserver(() => {
            if (!there()) return;
            o.disconnect();
            resolve();
          });
          o.observe(document.body, { childList: true, subtree: true, attributes: true });
        });
      const seen = (id: string) => !!document.querySelector(`[data-testid="${id}"]`);
      const page: Record<string, number[]> = {};
      const chart: number[] = [];
      for (let round = 0; round < 5; round++) {
        for (const tab of [...order.slice(1), order[0]!]) {
          const start = performance.now();
          document.querySelector<HTMLElement>(`[data-tab="${tab}"]`)!.click();
          await until(() => seen(shows[tab]!));
          (page[tab] ??= []).push((await painted()) - start);
          if (tab === "replay") {
            await until(() => !!document.querySelector("[data-marker]"));
            chart.push((await painted()) - start);
          }
          await new Promise((r) => setTimeout(r, 150));
        }
      }
      return { page, chart };
    },
    { order: ORDER, shows: Object.fromEntries(ORDER.map((t) => [t, TABS[t].shows])) },
  );
}

async function checkBudget(page: Page, label: string, pull: string) {
  await page.goto(pull);
  // Every tab once first: the budget is a change with the data loaded.
  for (const tab of ORDER) await openTab(page, tab);
  await expect(page.locator("[data-marker]").first()).toBeVisible({ timeout: 30_000 });
  await openTab(page, "summary");
  await page.waitForLoadState("networkidle");
  const { page: times, chart } = await measureTabs(page);
  const show = (ms: number[]) => ms.map((t) => t.toFixed(0)).join(",");
  console.log(
    `BUDGET tab_change_ms ${label}: ${Object.entries(times).map(([tab, ms]) => `${tab}=${show(ms)}`).join(" ")} · replay chart=${show(chart)}`,
  );
  // Each tab's middle round: about one change in a hundred waits 100 to 400 ms for the machine, on any tab and with
  // the page's own thread idle, which says nothing about the page.
  const middle = Object.entries(times).map(([tab, ms]) => [tab, [...ms].sort((a, b) => a - b)[2]!] as const);
  const [slowest, ms] = middle.reduce((a, b) => (b[1] > a[1] ? b : a));
  test.info().annotations.push({ type: "budget", description: `tab_change_ms ${label} ${slowest}=${ms.toFixed(1)}` });
  expect(ms, `click to ${slowest} painted`).toBeLessThan(INPUT_BUDGET_MS);
}

test("a tab change paints within 100 ms", { tag: "@budget" }, async ({ page }) => {
  await checkBudget(page, "SYNTH01:1", PULL);
});

test.describe("the longest pull", () => {
  test.skip(!E2E_REPORTS.includes("H7z1fqDXjRTFnbtg"), "needs E2E_REPORTS to include H7z1fqDXjRTFnbtg");
  test.beforeAll(async ({ browser }) => {
    test.setTimeout(LOAD_TIMEOUT_MS);
    await ensurePullLoaded(browser, "H7z1fqDXjRTFnbtg", 15);
  });
  test("a tab change paints within 100 ms on the longest pull", { tag: "@budget" }, async ({ page }) => {
    await checkBudget(page, "H7z1fqDXjRTFnbtg:15", "/r/H7z1fqDXjRTFnbtg/p/15");
  });
});
