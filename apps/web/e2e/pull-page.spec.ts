// apps/web/e2e/pull-page.spec.ts
//
// The pull page on the hosted API (the dev loop with WCL replay): the rail, header, each tab's sections and the
// detail window (`data-testid="context-panel"`, a modal dialog that pops out into a non-modal inspector). Two targets:
//   - SYNTH01 fight 1 (always seeded): the page renders, the dialog opens and closes, it pops out into the inspector
//     (the page stays clickable, the grip and title bar move it), Open in timeline goes on with its marker, axe passes with either open.
//   - H7z1fqDXjRTFnbtg fight 15 (the longest recorded pull; E2E_REPORTS=SYNTH01,H7z1fqDXjRTFnbtg lets the test users
//     read it, and the describe's beforeAll loads the pull through replay if it isn't loaded): every section's rows
//     match the digest response, each chip kind opens its view in the dialog, reload restores it, Back leaves the
//     tab rather than stepping through selections, a mechanic's timeline marker opens the mechanic at its cluster
//     (and so does a reload of that URL), and the budgets are measured and enforced (they are printed as test
//     annotations).

import type { APIRequestContext, Page } from "@playwright/test";

import { expectAccessible } from "./support/axe";
import { E2E_REPORTS, HOSTED_API, INPUT_BUDGET_MS } from "./support/env";
import { expect, test } from "./support/fixtures";
import { ensurePullLoaded, LOAD_TIMEOUT_MS } from "./support/pulls";

test.use({ user: "alice" });

const LONG = { code: "H7z1fqDXjRTFnbtg", fight: 15 };
const hasLong = E2E_REPORTS.includes(LONG.code);

async function getJson<T>(request: APIRequestContext, path: string): Promise<T> {
  const res = await request.get(`${HOSTED_API}${path}`);
  expect(res.status(), path).toBe(200);
  return (await res.json()) as T;
}

type Tab = "summary" | "deaths" | "mechanics" | "throughput" | "replay";
/** What each tab shows first. */
const SHOWS: Record<Tab, string> = {
  summary: "summary-verdict",
  deaths: "section-deaths",
  mechanics: "section-mechanics",
  throughput: "throughput-answer",
  replay: "replay",
};

const pullUrl = (code: string, fight: number, tab: Tab = "summary", query = "") =>
  `/r/${code}/p/${fight}${tab === "summary" ? "" : `/${tab}`}${query}`;

async function waitForPage(page: Page, tab: Tab = "summary") {
  await expect(page.getByTestId("pull-header")).toBeVisible();
  await expect(page.getByTestId(SHOWS[tab])).toBeVisible();
}

/** Open a tab with its link, as a reader does. */
async function openTab(page: Page, tab: Tab) {
  await page.locator(`[data-tab="${tab}"]`).click();
  await waitForPage(page, tab);
}

test.describe("SYNTH01", () => {
  test("renders the rail, header and sections; rail rows open a pull without a ref", async ({ page }) => {
    await page.goto(pullUrl("SYNTH01", 1));
    await waitForPage(page);
    await expect(page.getByRole("complementary", { name: "Pulls" }).locator('[aria-current="page"]')).toHaveCount(1);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("·");
    await expect(page.locator('[data-slot="review-button"]')).toHaveCount(1);
    await expect(page.getByTestId("context-panel")).toHaveCount(0);
    const rows = page.getByRole("complementary", { name: "Pulls" }).locator("a");
    for (const href of await rows.evaluateAll((links) => links.map((a) => a.getAttribute("href") ?? ""))) {
      expect(href).not.toContain("ref=");
    }
    await rows.first().click();
    await waitForPage(page);
    await expect(page).not.toHaveURL(/ref=/);
    await expect(page.getByTestId("context-panel")).toHaveCount(0);
  });

  test("an unresolvable ref and a plan ref show their views", async ({ page }) => {
    await page.goto(pullUrl("SYNTH01", 1, "summary", "?ref=ev%3ASYNTH01%3A1%3Adeath%3A999"));
    await expect(page.getByTestId("context-panel").locator('[data-panel-kind="error"]')).toBeVisible();
    await expect(page.getByTestId("context-panel")).toContainText("unresolvable_ref");
    await page.goto(pullUrl("SYNTH01", 1, "summary", "?ref=plan%3Aabc%3A0"));
    await expect(page.getByTestId("context-panel")).toContainText("Raid plans aren't available yet");
  });

  test("the dialog opens over the dimmed page; Escape and a click outside close it", async ({ page }) => {
    const pullRefUrl = pullUrl("SYNTH01", 1, "summary", `?ref=${encodeURIComponent("ev:SYNTH01:1:pull")}`);
    for (const width of [1024, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto(pullUrl("SYNTH01", 1, "deaths"));
      await waitForPage(page, "deaths");
      const dialog = page.getByRole("dialog");
      await expect(dialog).toHaveCount(0);
      // The sections take the main column's full width.
      const header = (await page.getByTestId("pull-header").boundingBox())!;
      const sections = (await page.getByTestId("section-deaths").boundingBox())!;
      expect(Math.abs(sections.x + sections.width - (header.x + header.width))).toBeLessThanOrEqual(1);

      const chip = page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]').first();
      await chip.focus();
      await page.keyboard.press("Enter");
      await expect(dialog).toHaveAttribute("data-testid", "context-panel");
      await expect(dialog.locator('[data-panel-kind="death"]')).toBeVisible();
      // Centred, at most 964 px wide with 32 px either side, and the overlay takes the page's clicks.
      const box = (await dialog.boundingBox())!;
      expect(box.width).toBeLessThanOrEqual(Math.min(964, width - 64) + 1);
      expect(Math.abs(box.x + box.width / 2 - width / 2)).toBeLessThanOrEqual(1);
      expect(box.height).toBeLessThanOrEqual(800 - 128 + 1);
      await expect(page.locator('[data-slot="dialog-overlay"]')).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
      await expect(page).not.toHaveURL(/ref=/);
      await expect(chip).toBeFocused();

      await page.goto(pullRefUrl);
      await expect(dialog.locator('[data-panel-kind="pull"]')).toBeVisible();
      await page.mouse.click(8, 400); // the dimmed page, left of the dialog
      await expect(dialog).toHaveCount(0);
      await expect(page).not.toHaveURL(/ref=/);
    }
  });

  test("Pop out turns the dialog into an inspector beside the live page", async ({ page }) => {
    const width = 1440;
    await page.setViewportSize({ width, height: 900 });
    await page.goto(pullUrl("SYNTH01", 1, "deaths"));
    await waitForPage(page, "deaths");
    const win = page.getByTestId("context-panel");
    // Deaths' chips: a mechanic's has a tooltip, which takes the first Escape while it shows.
    const chips = page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]');
    const first = chips.first();
    const firstRef = (await first.getAttribute("data-ref"))!;
    await first.click();
    await expect(win).toHaveAttribute("data-mode", "dialog");
    await expect(win.getByRole("button", { name: "Move window" })).toHaveCount(0);

    await win.getByRole("button", { name: "Pop out" }).click();
    await expect(win).toHaveAttribute("data-mode", "inspector");
    await expect(page.locator('[data-slot="dialog-overlay"]')).toHaveCount(0);
    await expect(win.getByRole("button", { name: "Move window" })).toBeFocused();
    await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(firstRef)}`));
    // Clear of the row it was opened from, which grows a little as its chip reads "Selected" and moves the window.
    const row = first.locator("xpath=ancestor::li[1]");
    await expect
      .poll(async () => {
        const [w, r] = [(await win.boundingBox())!, (await row.boundingBox())!];
        return w.y >= r.y + r.height || w.y + w.height <= r.y;
      })
      .toBe(true);
    // 448 px wide at the viewport's right edge, inside the viewport.
    const box = (await win.boundingBox())!;
    expect(box.width).toBeLessThanOrEqual(449);
    expect(Math.abs(box.x + box.width - (width - 16))).toBeLessThanOrEqual(1);
    expect(box.y + box.height).toBeLessThanOrEqual(900 - 16 + 1);

    // The grip moves it by keyboard (16 px, 64 with Shift) and the title bar by mouse.
    const grip = win.getByRole("button", { name: "Move window" });
    await grip.focus();
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("Shift+ArrowDown");
    const moved = (await win.boundingBox())!;
    expect(Math.round(moved.x - box.x)).toBe(-16);
    expect(Math.round(moved.y - box.y)).toBe(64);
    const title = win.getByRole("heading").first();
    const at = (await title.boundingBox())!;
    await page.mouse.move(at.x + 4, at.y + at.height / 2);
    await page.mouse.down();
    await page.mouse.move(at.x - 196, at.y + at.height / 2 + 100, { steps: 4 });
    await page.mouse.up();
    const dragged = (await win.boundingBox())!;
    expect(Math.round(dragged.x - moved.x)).toBe(-200);
    expect(Math.round(dragged.y - moved.y)).toBe(100);
    // Dragged far away, the title bar stays inside the viewport.
    await page.mouse.move(at.x - 196, at.y + at.height / 2 + 100);
    await page.mouse.down();
    await page.mouse.move(0, 0, { steps: 4 });
    await page.mouse.up();
    const clamped = (await win.boundingBox())!;
    expect(clamped.x).toBeGreaterThanOrEqual(0);
    expect(clamped.y).toBeGreaterThanOrEqual(0);

    // The page is live: with the inspector at the left edge, a chip right of it (the deaths' evidence column) opens
    // in it and keeps focus.
    const refs = await chips.evaluateAll(
      (links, edge) =>
        links
          .filter((a) => a.getBoundingClientRect().left > edge && a.getBoundingClientRect().width > 0)
          .map((a) => a.getAttribute("data-ref") ?? ""),
      clamped.x + clamped.width,
    );
    const otherRef = refs.find((r) => r !== firstRef);
    expect(otherRef, "SYNTH01 shows a second chip right of the moved inspector").toBeTruthy();
    const other = page.getByTestId("section-deaths").locator(`a[data-ref="${otherRef}"]`);
    await other.click();
    await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(otherRef!)}`));
    await expect(win).toHaveAttribute("data-mode", "inspector");
    await expect(other).toBeFocused();

    // Back to dialog keeps the ref and the Back list; close and reopen gives a dialog.
    await win.getByRole("button", { name: "Back to dialog" }).click();
    await expect(win).toHaveAttribute("data-mode", "dialog");
    await expect(page.locator('[data-slot="dialog-overlay"]')).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(otherRef!)}`));
    await expect(win.getByRole("button", { name: "Back" })).toBeEnabled();
    await page.keyboard.press("Escape");
    await expect(win).toHaveCount(0);
    await first.click();
    await expect(win).toHaveAttribute("data-mode", "dialog");

    // Escape on a chip of the page closes the inspector it opened in, and focus stays on the chip.
    await win.getByRole("button", { name: "Pop out" }).click();
    await other.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(otherRef!)}`));
    await page.keyboard.press("Escape");
    await expect(win).toHaveCount(0);
    await expect(page).not.toHaveURL(/ref=/);
    await expect(other).toBeFocused();
  });

  test("Open in timeline closes the window and goes on with the record's marker, ringed, focused and in view", async ({ page }) => {
    await page.goto(pullUrl("SYNTH01", 1, "deaths"));
    await waitForPage(page, "deaths");
    const win = page.getByTestId("context-panel");
    await page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]').first().click();
    await win.getByRole("button", { name: "Open in timeline" }).click();
    await expect(page).toHaveURL(/\/p\/1\/replay\?.*t=\d+-\d+.*preset=survival&from=deaths/);
    await expect(win).toHaveCount(0);
    const marker = page.locator('[data-lane="death"][aria-pressed="true"]');
    await expect(marker).toBeFocused();
    await expect(page.getByRole("tooltip")).toBeVisible();
    await expect(page.getByTestId("zoomed-events")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Timeline" })).toBeInViewport();
    await expect(marker).toBeInViewport();
    // The marker opens the record again.
    await page.keyboard.press("Enter");
    await expect(win.locator('[data-panel-kind="death"]')).toBeVisible();
    await page.goBack();
    await waitForPage(page, "deaths");
  });

  test("the record stays selected with the window closed after Open in timeline, on Back, Forward and reload", async ({ page }) => {
    await page.goto(pullUrl("SYNTH01", 1, "deaths"));
    await waitForPage(page, "deaths");
    const win = page.getByTestId("context-panel");
    const chip = page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]').first();
    await chip.click();
    await win.getByRole("button", { name: "Open in timeline" }).click();
    const pressed = page.locator('[data-lane="death"][aria-pressed="true"]');
    await expect(pressed).toBeVisible();
    await page.goBack();
    await waitForPage(page, "deaths");
    await expect(page).toHaveURL(/ref=/);
    await expect(win).toHaveCount(0);
    await page.goForward();
    await expect(pressed).toBeVisible();
    await page.reload();
    await expect(pressed).toBeVisible();
    await expect(win).toHaveCount(0);
  });

  test("passes axe in both themes with the inspector open", async ({ page }) => {
    await page.goto(pullUrl("SYNTH01", 1, "summary", `?ref=${encodeURIComponent("ev:SYNTH01:1:pull")}`));
    // Each theme's reload opens a dialog, so pop it out again every time.
    const settled = async () => {
      await waitForPage(page);
      const win = page.getByTestId("context-panel");
      await expect(win.locator('[data-panel-kind="pull"]')).toBeVisible();
      await win.getByRole("button", { name: "Pop out" }).click();
      await expect(win).toHaveAttribute("data-mode", "inspector");
    };
    await settled();
    await expectAccessible(page, { ready: settled });
  });

  test("passes axe in both themes with the dialog open", async ({ page }) => {
    await page.goto(pullUrl("SYNTH01", 1, "summary", `?ref=${encodeURIComponent("ev:SYNTH01:1:pull")}`));
    const settled = async () => {
      await waitForPage(page);
      await expect(page.getByTestId("context-panel").locator('[data-panel-kind="pull"]')).toBeVisible();
    };
    await settled();
    await expectAccessible(page, { ready: settled });
  });

});

test.describe("H7z1fqDXjRTFnbtg fight 15", () => {
  test.skip(!hasLong, "needs E2E_REPORTS to include H7z1fqDXjRTFnbtg");
  test.beforeAll(async ({ browser }) => {
    test.setTimeout(LOAD_TIMEOUT_MS);
    await ensurePullLoaded(browser, LONG.code, LONG.fight);
  });
  const base = `/v1/reports/${LONG.code}/pulls/${LONG.fight}`;

  test("Back and Forward in the title bar walk the refs opened in the dialog", async ({ page }) => {
    await page.goto(pullUrl(LONG.code, LONG.fight, "deaths"));
    await waitForPage(page, "deaths");
    const dialog = page.getByRole("dialog");
    // A death whose view links another record on this pull (a mechanic chip) opens it in the same dialog.
    const chips = page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]');
    const inner = dialog.locator(`a[data-ref^="ev:${LONG.code}:${LONG.fight}:"]`);
    let first = "";
    for (let i = 0; i < (await chips.count()); i++) {
      await chips.nth(i).click();
      await expect(dialog.locator('[data-panel-kind="death"]')).toBeVisible();
      if (await inner.count()) {
        first = page.url();
        break;
      }
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
    }
    expect(first, "a death view on this pull links another record").not.toBe("");
    const history = await page.evaluate(() => window.history.length);
    const back = dialog.getByRole("button", { name: "Back" });
    const forward = dialog.getByRole("button", { name: "Forward" });
    await expect(back).toBeDisabled();
    const next = (await inner.first().getAttribute("data-ref"))!;
    await inner.first().click();
    await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(next)}`));
    await back.click();
    await expect(dialog.locator('[data-panel-kind="death"]')).toBeVisible();
    expect(page.url()).toBe(first);
    await expect(back).toBeDisabled();
    await forward.click();
    await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(next)}`));
    await expect(forward).toBeDisabled();
    expect(await page.evaluate(() => window.history.length)).toBe(history);
  });


  test("every section's rows match the digest", async ({ page }) => {
    const digest = await getJson<{
      coverage_windows: unknown[];
      defensive_cooldowns: Array<{ ref: string }>;
      offensive_cooldowns?: Array<{ ref: string }>;
      utility_cooldowns?: Array<{ ref: string }>;
      unregistered: unknown[];
      aggro?: unknown[];
    }>(page.request, `${base}/digest`);
    await page.goto(pullUrl(LONG.code, LONG.fight));
    await waitForPage(page);
    await openTab(page, "mechanics");
    // Every mechanic of the encounter file is on the page once: in a row, or named with why it has none.
    const { mechanics } = await getJson<{ mechanics: Array<{ mechanic_id: string }> }>(page.request, `${base}/mechanics`);
    const drawn = page.getByTestId("section-mechanics").locator("[data-mechanic]");
    await expect(drawn).toHaveCount(mechanics.length);
    const ids = await drawn.evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.mechanic!));
    expect(ids.sort()).toEqual(mechanics.map((m) => m.mechanic_id).sort());
    await openTab(page, "throughput");
    // The covered windows, and any after the wipe, are folded under a line each.
    const windows = page.getByTestId("section-windows");
    await expect(windows.locator("li").first()).toBeVisible();
    const folds = windows.locator("button[aria-expanded='false']");
    while (await folds.count()) await folds.first().click();
    await expect(windows.locator("li")).toHaveCount(digest.coverage_windows.length);
    // The digest holds only the first casts, so no page lists them: every one is in the timeline, which holds them all.
    const { cooldowns } = await getJson<{ cooldowns: Array<{ ref: string }> }>(page.request, `${base}/timeline`);
    const all = new Set(cooldowns.map((c) => c.ref));
    const listed = [digest.defensive_cooldowns, digest.offensive_cooldowns ?? [], digest.utility_cooldowns ?? []].flat();
    expect(listed.filter((c) => !all.has(c.ref))).toEqual([]);
    expect(all.size).toBeGreaterThan(listed.length);
    await page.getByRole("navigation", { name: "Throughput views" }).getByRole("link", { name: "Tanks" }).click();
    await expect(page.getByTestId("tanks-answer")).toBeVisible();
    await expect(page.locator("[data-tank-boss]")).toHaveCount(digest.aggro?.length ?? 0);
  });

  test("each chip kind opens its view in the dialog; reload restores it and Back leaves the tab", async ({ page }) => {
    await page.goto(pullUrl(LONG.code, LONG.fight));
    await waitForPage(page);
    const panel = page.getByTestId("context-panel");
    for (const [tab, section, kind] of [
      ["deaths", "section-deaths", "death"],
      ["mechanics", "section-mechanics", "mech"],
      ["throughput", "section-windows", "win"],
      ["throughput", "section-big-hits", "cd"],
    ] as const) {
      await openTab(page, tab);
      await page.getByTestId(section).locator(`a[data-ref*=":${kind}:"]`).first().click();
      await expect(panel.locator(`[data-panel-kind="${kind}"]`)).toBeVisible();
      if (kind !== "cd") {
        // The dialog is modal: close it before the next chip.
        await page.keyboard.press("Escape");
        await expect(panel).toHaveCount(0);
      }
    }
    // Reload keeps the current focus. Selections add no history entries, so Back returns to the tab before this one and
    // Forward to this one with its last selection.
    const url = page.url();
    await page.reload();
    await expect(panel.locator('[data-panel-kind="cd"]')).toBeVisible();
    expect(page.url()).toBe(url);
    await page.goBack();
    await waitForPage(page, "mechanics");
    await expect(panel).toHaveCount(0);
    await page.goForward();
    await expect(panel.locator('[data-panel-kind="cd"]')).toBeVisible();
    expect(page.url()).toBe(url);
  });

  test("a mechanic marker opens the mechanic at its cluster, and a reload of its URL does too", async ({ page }) => {
    const timeline = await getJson<{
      mechanics: Array<{ ref: string; cluster: number; t_ms: number; failures: number }>;
    }>(page.request, `${base}/timeline`);
    // The second cluster in time of the first mechanic whose second cluster failed (only failing clusters are
    // markers), so `c` is not just the default first row.
    const byRef = new Map<string, Array<{ cluster: number; t_ms: number; failures: number }>>();
    for (const m of timeline.mechanics) byRef.set(m.ref, [...(byRef.get(m.ref) ?? []), m]);
    const secondOf = (cs: Array<{ cluster: number; t_ms: number; failures: number }>) =>
      [...cs].sort((a, b) => a.t_ms - b.t_ms)[1];
    const [ref, clusters] = [...byRef].find(([, cs]) => (secondOf(cs)?.failures ?? 0) > 0)!;
    const second = secondOf(clusters)!;
    await page.goto(pullUrl(LONG.code, LONG.fight, "replay"));
    await waitForPage(page, "replay");
    const marker = page.locator(`[data-marker="${ref}#${second.cluster}"]`);
    // Enter rather than a click: a marker can sit under its neighbours on a long pull.
    await marker.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`[?&]c=2(&|$)`));
    expect(new URL(page.url()).searchParams.get("ref")).toBe(ref);
    const panel = page.getByTestId("context-panel");
    const atCluster = async () => {
      await expect(panel.locator('[data-panel-kind="mech"]')).toBeVisible();
      await expect(panel.locator('tr[aria-current="true"]')).toHaveAttribute("data-cluster", String(second.cluster));
    };
    await atCluster();
    await expect(panel.locator('tr[aria-current="true"]')).toBeInViewport();
    // On Replay already, Open in timeline goes back to the cluster's marker, its span zoomed, in the layout on screen.
    await expect(panel).toHaveAttribute("data-mode", "dialog");
    await panel.getByRole("button", { name: "Open in timeline" }).click();
    await expect(page).toHaveURL(/[?&]t=\d+-\d+/);
    await expect(page).not.toHaveURL(/preset=/);
    await expect(panel).toHaveCount(0);
    await expect(marker).toBeFocused();
    await page.reload();
    await waitForPage(page, "replay");
    await atCluster();
    test.slow(); // the longest pull, reloaded twice and scanned twice by axe
    await expectAccessible(page, { ready: atCluster });
  });

  test("Include after the wipe opens the deaths that get no verdict", async ({ page }) => {
    const served = await getJson<{ deaths: unknown[]; counts: { not_judged: number } }>(page.request, `${base}/deaths`);
    expect(served.counts.not_judged).toBeGreaterThan(0);
    await page.goto(pullUrl(LONG.code, LONG.fight, "deaths"));
    await waitForPage(page, "deaths");
    const after = page.getByTestId("deaths-after");
    await expect(after.locator("li")).toHaveCount(0);
    await page.getByRole("switch", { name: "Include after the wipe" }).click();
    await expect(page).toHaveURL(/full=1/);
    await expect(after.locator("li").first()).toBeVisible();
    // Every served death is there once: a row of its own, or a name in a folded row.
    const refs = await page
      .getByTestId("section-deaths")
      .locator("[data-death-ref]")
      .evaluateAll((links) => links.map((a) => a.getAttribute("data-death-ref")));
    expect(new Set(refs).size).toBe(served.deaths.length);
  });

  test("the page does not scroll sideways at 1024 px", async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 800 });
    await page.goto(pullUrl(LONG.code, LONG.fight));
    for (const tab of Object.keys(SHOWS) as Tab[]) {
      await openTab(page, tab);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, tab).toBeLessThanOrEqual(0);
    }
  });

  test("on a phone each burn window is lines in view, not a table to scroll", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${pullUrl(LONG.code, LONG.fight, "throughput")}/burns`);
    const rows = page.getByRole("table", { name: "Each burn window" }).getByRole("row");
    await expect(rows.first()).toBeVisible();
    const boxes = await rows.evaluateAll((els) => els.map((el) => ({ wide: el.scrollWidth - el.clientWidth, height: el.getBoundingClientRect().height })));
    for (const box of boxes) {
      expect(box.wide).toBeLessThanOrEqual(0);
      expect(box.height).toBeLessThan(260);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });

  test("measures first paint and chip to dialog", { tag: "@budget" }, async ({ page }, testInfo) => {
    const t0 = Date.now();
    await page.goto(pullUrl(LONG.code, LONG.fight, "deaths"));
    await expect(page.getByTestId("pull-header")).toBeVisible();
    const paint = Date.now() - t0;
    await expect(page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]').first()).toBeVisible();
    const chips = page.getByTestId("section-deaths").locator('a[data-ref*=":death:"]');
    // Measured in the page: from the click event to the dialog showing the chip's ref in its record view. The dialog
    // is modal, so each measurement closes it again.
    const timeChip = async (index: number) => {
      const ref = await chips.nth(index).getAttribute("data-ref");
      await page.evaluate((expected) => {
        const w = window as unknown as { __chipMs?: number };
        w.__chipMs = undefined;
        let start = 0;
        document.addEventListener("click", () => (start = performance.now()), { capture: true, once: true });
        const seen = new MutationObserver(() => {
          const dialog = document.querySelector("[data-testid=context-panel]");
          const loading = dialog?.querySelector('[data-panel-kind="loading"]');
          if (start && dialog && !loading && dialog.textContent?.includes(expected as string)) {
            w.__chipMs = performance.now() - start;
            seen.disconnect();
          }
        });
        seen.observe(document.body, { childList: true, subtree: true, characterData: true });
      }, ref);
      await chips.nth(index).click();
      await page.waitForFunction(() => (window as unknown as { __chipMs?: number }).__chipMs !== undefined);
      const ms = await page.evaluate(() => (window as unknown as { __chipMs: number }).__chipMs);
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("context-panel")).toHaveCount(0);
      return ms;
    };
    const uncached = await timeChip(0);
    await timeChip(1);
    const cached = await timeChip(0);
    testInfo.annotations.push({
      type: "dd11",
      description: `first paint ${paint} ms; chip to dialog uncached ${uncached.toFixed(0)} ms, cached ${cached.toFixed(0)} ms`,
    });
    console.log(testInfo.annotations.at(-1)?.description);
    // The budgets (docs/decisions/web.md): first paint under 1.5 s, chip to dialog under 500 ms uncached and 100 ms cached.
    expect(paint).toBeLessThan(1500);
    expect(uncached).toBeLessThan(500);
    expect(cached).toBeLessThan(INPUT_BUDGET_MS);
  });

  test("passes axe in both themes", async ({ page }) => {
    await page.goto(pullUrl(LONG.code, LONG.fight, "deaths", `?ref=${encodeURIComponent(`ev:${LONG.code}:${LONG.fight}:death:2`)}`));
    const settled = async () => {
      await waitForPage(page, "deaths");
      await expect(page.getByTestId("context-panel").locator('[data-panel-kind="death"]')).toBeVisible();
      await expect(page.getByTestId("section-deaths").locator("li[data-death]").first()).toBeVisible();
    };
    await settled();
    test.slow(); // the longest pull, reloaded twice and scanned twice by axe: three times the time under load
    await expectAccessible(page, { ready: settled });
  });
});
