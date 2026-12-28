// apps/web/e2e/timeline.spec.ts
//
// The pull timeline and the zoomed events on the longest fixture pull, H7z1fqDXjRTFnbtg:15 (618 s), on the hosted
// API with WCL replay. The report must be readable by the test users; the beforeAll below loads the pull through
// replay if it isn't loaded yet:
//
//   E2E_REPORTS=SYNTH01,H7z1fqDXjRTFnbtg mise run test:e2e -- timeline
//
// Screen text is compared with the API's own answers, never with fixed numbers. The last test measures the budgets
// (hover, click, keyboard step, first render) in the page, prints them as `BUDGET name=ms` and enforces them.

import { expectAccessible } from "./support/axe";
import { E2E_REPORTS, HOSTED_API, INPUT_BUDGET_MS } from "./support/env";
import { expect, test } from "./support/fixtures";
import { ensurePullLoaded, LOAD_TIMEOUT_MS } from "./support/pulls";

const CODE = "H7z1fqDXjRTFnbtg";
const FIGHT = 15;
const PULL = `/r/${CODE}/p/${FIGHT}/replay`;

test.use({ user: "alice" });
// The chart is client-only and draws about 980 markers on this pull; beside the parallel suite on a dev build its first
// render can take far longer than when the spec runs alone, so the waits for it and the tests' timeout are longer.
test.describe.configure({ timeout: 90_000 });
// The report is 230 MB of Git LFS pages that CI does not pull: without it in E2E_REPORTS the whole file skips, and the
// beforeAll below does not run.
test.skip(!E2E_REPORTS.includes(CODE), `needs E2E_REPORTS to include ${CODE}`);

test.beforeAll(async ({ browser }) => {
  test.setTimeout(LOAD_TIMEOUT_MS);
  await ensurePullLoaded(browser, CODE, FIGHT);
});

async function open(page: import("@playwright/test").Page) {
  await page.goto(PULL);
  await expect(page.locator("[data-marker]").first()).toBeVisible({ timeout: 30_000 });
  // The replay sits above the timeline and pushes it down once its positions load: wait for that, then bring the
  // chart's top to the top of the window, so the tests' pointer coordinates land on it.
  await expect(page.locator("canvas[data-ms]")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("timeline-viewport").evaluate((el) => el.scrollIntoView({ block: "start" }));
}

/** Opens the pull with every channel drawn (the Everything preset); the default, Mechanics, draws no casts. */
async function openEverything(page: import("@playwright/test").Page) {
  await open(page);
  await page.getByRole("group", { name: "Channel preset" }).getByRole("button", { name: "Everything" }).click();
  await expect(page.locator("[data-label-channel='raid-defensives']")).toBeVisible();
}

/** How many casts a cast channel's rows can't hold at this zoom ("+N more · zoom in"), 0 when none. */
const moreIn = async (page: import("@playwright/test").Page, channel: string) => {
  const more = page.locator(`[data-label-channel='${channel}'] [data-more]`);
  return (await more.count()) ? Number(await more.getAttribute("data-more")) : 0;
};

test("clicking a death marker selects it in the URL", async ({ page }) => {
  await open(page);
  // The last death stands alone; crowded earlier ones stack into rows, and past five rows they can still overlap.
  const death = page.locator("[data-lane=death]").last();
  const ref = await death.getAttribute("data-marker");
  await death.click();
  await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(ref!).replace(/%/g, "%")}`));
  await expect(death).toHaveAttribute("aria-pressed", "true");
});

test("arrow keys step between markers, Enter selects, Escape clears", async ({ page }) => {
  await open(page);
  const group = page.getByRole("group", { name: "Timeline markers" });
  const first = group.locator("[data-marker][tabindex='0']");
  await first.focus();
  const before = await first.getAttribute("data-marker");
  await page.keyboard.press("ArrowRight");
  const focused = page.locator("[data-marker]:focus");
  await expect(focused).toHaveCount(1);
  expect(await focused.getAttribute("data-marker")).not.toBe(before);
  // The group is one tab stop.
  await expect(group.locator("[data-marker][tabindex='0']")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/ref=/);
  await page.keyboard.press("Escape");
  await expect(page).not.toHaveURL(/ref=/);
});

test("Z zooms to 10 s and the events table matches the events response", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: /^Death 2,/ }).focus();
  await page.keyboard.press("z");
  await expect(page).toHaveURL(/t=\d+-\d+/);
  const [, from, to] = /t=(\d+)-(\d+)/.exec(page.url())!;
  expect(Number(to) - Number(from)).toBe(10_000);
  const region = page.getByTestId("zoomed-events");
  await expect(region.getByRole("heading", { name: /^Events / })).toBeVisible();

  const api = await page.request.get(
    `${HOSTED_API}/v1/reports/${CODE}/pulls/${FIGHT}/events?t_from_ms=${from}&t_to_ms=${to}&types=damage&types=death`,
  );
  expect(api.status()).toBe(200);
  const body = (await api.json()) as { rows: unknown[]; total: number };
  await expect(region.getByTestId("row-count")).toHaveText(`${body.rows.length} of ${body.total.toLocaleString("en-US")} row${body.total === 1 ? "" : "s"}`);
  await expect(region.locator("tbody tr")).toHaveCount(body.rows.length);

  await region.getByRole("button", { name: "Clear zoom" }).click();
  await expect(page).not.toHaveURL(/t=/);
  await expect(region).toHaveCount(0);
});

test("brushing a window on the phases band zooms to it, 30 s at most", async ({ page }) => {
  await open(page);
  const group = page.getByRole("group", { name: "Timeline markers" });
  const box = (await group.boundingBox())!;
  const y = box.y + 15; // the phases band: a drag there is the brush, not a pan
  await page.mouse.move(box.x + box.width * 0.3, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.5, y, { steps: 8 });
  await page.mouse.up();
  await expect(page).toHaveURL(/t=\d+-\d+/);
  const [, from, to] = /t=(\d+)-(\d+)/.exec(page.url())!;
  expect(Number(to) - Number(from)).toBeLessThanOrEqual(30_000);
  await expect(page.getByTestId("zoomed-events")).toBeVisible();
});

test("Shift + drag over the rows brushes a window too", async ({ page }) => {
  await open(page);
  const viewport = page.getByTestId("timeline-viewport");
  const box = (await viewport.boundingBox())!;
  const y = box.y + 80;
  await page.mouse.move(box.x + box.width * 0.4, y);
  await page.keyboard.down("Shift");
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.45, y, { steps: 6 });
  await page.mouse.up();
  await page.keyboard.up("Shift");
  await expect(page).toHaveURL(/t=\d+-\d+/);
  await expect(page).not.toHaveURL(/ref=/);
});

test("a window in the URL shows its events on load", async ({ page }) => {
  await page.goto(`${PULL}?t=420341-430341`);
  await expect(page.getByTestId("zoomed-events").getByRole("heading", { name: "Events 7:00.3 – 7:10.3" })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByTestId("zoom-window")).toBeVisible();
});

test("a mechanic marker's tooltip names who failed in its cluster", async ({ page }) => {
  const timeline = await page.request.get(`${HOSTED_API}/v1/reports/${CODE}/pulls/${FIGHT}/timeline`);
  expect(timeline.status()).toBe(200);
  const { mechanics } = (await timeline.json()) as { mechanics: Array<{ ref: string; failures: number }> };
  let found: { id: string; names: string[] } | null = null;
  for (const ref of [...new Set(mechanics.filter((m) => m.failures > 0).map((m) => m.ref))]) {
    const res = await page.request.get(`${HOSTED_API}/v1/evidence/${encodeURIComponent(ref)}`);
    if (res.status() !== 200) continue;
    const { record } = (await res.json()) as {
      record: { cluster_rows?: Array<{ cluster: number; failed_players: string[] }> };
    };
    const row = record.cluster_rows?.find((c) => c.failed_players.length > 0);
    if (row) {
      found = { id: `${ref}#${row.cluster}`, names: row.failed_players };
      break;
    }
  }
  test.skip(!found, "no mechanic cluster on this pull names a failed player");

  await open(page);
  // Keyboard focus shows the same tooltip as hover, and reaches a marker that crowded neighbours may cover.
  await page.locator(`[data-marker="${found!.id}"]`).focus();
  const tip = page.locator("#timeline-marker-tip");
  await expect(tip).toContainText(/Cluster \d+ of \d+/);
  await expect(tip).toContainText(`Failed: ${found!.names.join(", ")}`);
  await expect(tip).toContainText("Click to open");
  await expect(tip.locator("a, button")).toHaveCount(0);
});

test("the Mechanics channel folds to its strip and opens to a row per failing mechanic", async ({ page }) => {
  const res = await page.request.get(`${HOSTED_API}/v1/reports/${CODE}/pulls/${FIGHT}/timeline`);
  expect(res.status()).toBe(200);
  const { mechanics, failures } = (await res.json()) as {
    mechanics: Array<{ mechanic_id: string; failures: number }>;
    failures: Array<{ mechanic_id: string }>;
  };
  const failing = mechanics.filter((m) => m.failures > 0);
  const markers = failing.length + failures.length;
  const mechs = new Set([...failing.map((m) => m.mechanic_id), ...failures.map((f) => f.mechanic_id)]);
  test.skip(markers === 0, "no mechanic failed on this pull");

  await open(page);
  const row = page.locator("[data-row-channel='mechanics']");
  const label = page.locator("[data-label-channel='mechanics']");
  const toggle = page.getByTestId("mechanics-toggle");
  // The Mechanics preset opens it: a row per failing mechanic, a badge per failing cluster or failure outside them.
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(label.locator("[data-lane-label]:not([data-label-kind])")).toHaveCount(mechs.size);
  await expect(row.locator("[data-badge]")).toHaveCount(markers);
  await expect(row.locator("[data-tick-height]")).toHaveCount(0);

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(toggle).toHaveText("Show each mechanic");
  await expect(label.locator("[data-lane-label]")).toHaveCount(0);
  await expect(row.locator("[data-badge]")).toHaveCount(0);
  await expect(row.locator("[data-tick-height]")).toHaveCount(markers);
  // The fold is saved in this browser.
  await page.reload();
  await expect(page.getByTestId("mechanics-toggle")).toHaveAttribute("aria-expanded", "false", { timeout: 30_000 });

  await page.getByTestId("mechanics-toggle").click();
  await expect(row.locator("[data-badge]")).toHaveCount(markers);
});

type TimelineCast = {
  t_ms: number;
  ref: string;
  caster: string;
  category: string;
  target: string;
  role: string | null;
  recipient: string | null;
};
type TimelineBody = {
  cooldowns: TimelineCast[];
  deaths: Array<{ ref: string; name: string; after_cutoff: boolean; personals_ready: unknown[] }>;
  windows: Array<{ ref: string; ready_unused: unknown[] }>;
  burns: Array<{ ref: string; stakes: string; held: unknown[] }>;
  dispels: Array<{ t_ms: number; applied_ms: number | null }>;
  damage_taken_per_s: number[];
  healing_per_s: number[];
};

/** Whether the pull has damage taken or healing to plot (the damage taken vs healing channel). */
const hasSeries = (body: TimelineBody) =>
  body.damage_taken_per_s.some((v) => v > 0) || body.healing_per_s.some((v) => v > 0);

async function timelineBody(page: import("@playwright/test").Page): Promise<TimelineBody> {
  const res = await page.request.get(`${HOSTED_API}/v1/reports/${CODE}/pulls/${FIGHT}/timeline`);
  expect(res.status()).toBe(200);
  return (await res.json()) as TimelineBody;
}

/** How far the chart's scroll box overflows sideways, px: a label past the right edge makes it scroll. */
const sidewaysOverflow = (page: import("@playwright/test").Page) =>
  page
    .getByRole("group", { name: "Timeline markers" })
    .evaluate((g) => {
      const box = g.closest(".overflow-x-auto") as HTMLElement;
      return box.scrollWidth - box.clientWidth;
    });

test("dragging the label column's edge widens the labels for every row, and the width survives a reload", async ({ page }) => {
  await open(page);
  const handle = page.getByRole("separator", { name: "Label column width" });
  const label = page.locator("[data-label-channel='mechanics']");
  const viewport = page.getByTestId("timeline-viewport");
  // A label text cut off at the narrowest width, if this pull has one.
  const cut = () =>
    label.locator(".truncate").evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth + 0.5).length);
  await expect(handle).toHaveAttribute("aria-valuenow", "150");
  const trackBefore = (await viewport.boundingBox())!.width;
  const cutBefore = await cut();

  const box = (await handle.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 20);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 90, box.y + 20, { steps: 5 });
  await page.mouse.up();
  await expect(handle).toHaveAttribute("aria-valuenow", "240");
  // The track gives way, and nothing is more cut off than before.
  expect((await viewport.boundingBox())!.width).toBeLessThan(trackBefore - 80);
  expect(await cut()).toBeLessThanOrEqual(cutBefore);
  // Each failing mechanic's second line leads with its count, named for screen readers.
  const count = label.locator("[data-failure-count]").first();
  if (await count.count()) await expect(count).toHaveAttribute("aria-label", /^\d+ failures?$/);

  await page.reload();
  await expect(page.getByRole("separator", { name: "Label column width" })).toHaveAttribute("aria-valuenow", "240", {
    timeout: 30_000,
  });
  // Double-clicking fits the widest label, and Home goes back to the narrowest.
  await page.getByRole("separator", { name: "Label column width" }).dblclick();
  const fitted = Number(await page.getByRole("separator", { name: "Label column width" }).getAttribute("aria-valuenow"));
  if (fitted < 320) expect(await cut()).toBe(0); // at the widest a long list of names may still be cut off
  await page.getByRole("separator", { name: "Label column width" }).press("Home");
  await expect(page.getByRole("separator", { name: "Label column width" })).toHaveAttribute("aria-valuenow", "150");
});

test("the cooldown lanes draw each group, the toggles add rows, and nothing runs past the right edge", async ({
  page,
}) => {
  const body = await timelineBody(page);
  const is = (category: string, target: string) => (c: TimelineCast) => c.category === category && c.target === target;
  await openEverything(page);
  // Each lane draws at most four rows; what they can't hold is counted in "+N more".
  // Raid defensives are in two channels: those by known healers in lanes that fold nothing, the rest here.
  const raid = await page.locator("[data-group='raid'], [data-group='healer']").count();
  expect(raid + (await moreIn(page, "raid-defensives"))).toBe(body.cooldowns.filter(is("defensive", "raid")).length);
  const raidRows = await page
    .locator("[data-group='raid']")
    .evaluateAll((els) => new Set(els.map((e) => (e as HTMLElement).dataset.row)).size);
  expect(raidRows).toBeLessThanOrEqual(4);
  // Externals share their channel with battle rezzes.
  const externals = await page.locator("[data-group='external'], [data-group='rez']").count();
  expect(externals + (await moreIn(page, "externals"))).toBe(
    body.cooldowns.filter((c) => is("defensive", "external")(c) || c.role === "resurrect").length,
  );
  await expect(page.getByTestId("offensive-strip")).toBeVisible();
  expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);

  await page.getByRole("button", { name: "Offensives per player" }).click();
  await expect(page.locator("[data-offensive-row]")).toHaveCount(
    new Set(
      body.cooldowns
        .filter((c) => c.category === "offensive" && c.target !== "raid" && c.target !== "external")
        .map((c) => c.caster),
    ).size,
  );
  await page.getByRole("button", { name: "Every player's personals" }).click();
  await expect(page.locator("[data-personal-label]")).toHaveCount(
    new Set(body.cooldowns.filter(is("defensive", "personal")).map((c) => c.caster)).size,
  );
  expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);
});

test("the wheel zooms the time axis around the pointer, and the cast lanes re-pack for it", async ({ page }) => {
  await openEverything(page);
  const viewport = page.getByTestId("timeline-viewport");
  const box = (await viewport.boundingBox())!;
  const atPx = box.width * 0.75;
  // The fraction of the pull under the pointer.
  const under = () => viewport.evaluate((v, x) => (v.scrollLeft + x) / v.scrollWidth, atPx);
  const labels = () => page.locator("[data-group='raid'] [data-text], [data-group='external'] [data-text]").count();
  const before = await under();
  const labelsBefore = await labels();
  const raidRows = () =>
    page.locator("[data-group='raid']").evaluateAll((els) => new Set(els.map((e) => (e as HTMLElement).style.transform)).size);
  const rowsBefore = await raidRows();

  await page.mouse.move(box.x + atPx, box.y + 80);
  for (let i = 0; i < 4; i++) await page.mouse.wheel(0, -100);
  await expect(viewport).toHaveAttribute("data-zoom", String(1.25 ** 4));
  expect(await under()).toBeCloseTo(before, 2);
  // A pixel is less time, so casts that crowded have room: as many labels or more, as few rows or fewer.
  await expect.poll(labels).toBeGreaterThanOrEqual(labelsBefore);
  await expect.poll(raidRows).toBeLessThanOrEqual(rowsBefore);

  await page.getByRole("button", { name: "Whole pull" }).click();
  await expect(viewport).toHaveAttribute("data-zoom", "1");
  expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);
});

test("a selected death dims what it doesn't link to and shows the player's personals; closing clears both", async ({
  page,
}) => {
  const body = await timelineBody(page);
  const withPersonals = new Set(
    body.cooldowns.filter((c) => c.category === "defensive" && c.target === "personal").map((c) => c.caster),
  );
  const death = body.deaths.find((d) => !d.after_cutoff && withPersonals.has(d.name))!;
  expect(death, "a death before the cutoff of a player with personals").toBeDefined();
  await open(page);
  // By CSS, not role: while the modal detail window is open the page behind it is out of the accessibility tree.
  const group = page.locator("[role='group'][aria-label='Timeline markers']");
  await expect(group).not.toHaveAttribute("data-linking");

  await page.locator(`[data-marker="${death.ref}"]`).click();
  await expect(page.getByTestId("context-panel")).toBeVisible();
  await expect(group).toHaveAttribute("data-linking", "");
  await expect(page.locator(`[data-personal-label="${death.name}"]`)).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(page.getByTestId("context-panel")).toHaveCount(0);
  await expect(page).not.toHaveURL(/ref=/);
  await expect(group).not.toHaveAttribute("data-linking");
  await expect(page.locator(`[data-marker="${death.ref}"]`)).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("[data-personal-label]")).toHaveCount(0);
});

test("burn windows, ready counts and death caps match the timeline's availability lists", async ({ page }) => {
  const body = await timelineBody(page);
  await openEverything(page);
  await expect(page.locator("[data-lane=burn]")).toHaveCount(body.burns.length);
  for (const b of body.burns) {
    // Only a critical window counts its holds; through an optimal one they are questions.
    const held = b.stakes === "critical" ? b.held.length : 0;
    await expect(page.locator(`[data-marker="${b.ref}"]`)).toHaveAttribute("data-held", String(held));
  }
  for (const w of body.windows) {
    const count = page.locator(`[data-marker="${w.ref}"] [data-ready]`);
    if (w.ready_unused.length) await expect(count).toHaveAttribute("data-ready", String(w.ready_unused.length));
    else await expect(count).toHaveCount(0);
  }
  // A wipe's deaths fold into one marker and aren't drawn (WEB-53): unfold them so every death's cap counts.
  const fold = page.locator("[data-wipe=folded]");
  if (await fold.count()) await fold.click();
  await expect(page.locator("[data-lane=death] [data-cap]")).toHaveCount(
    body.deaths.filter((d) => d.personals_ready.length).length,
  );
  const burn = body.burns[0];
  if (burn) {
    await page.locator(`[data-marker="${burn.ref}"]`).click();
    await expect(page.getByTestId("context-panel")).toContainText("Burn window");
  }
});

test("windows are spans from their first hit to their last, shaded across every row", async ({ page }) => {
  const res = await page.request.get(`${HOSTED_API}/v1/reports/${CODE}/pulls/${FIGHT}/timeline`);
  const { windows, duration_ms } = (await res.json()) as {
    windows: Array<{ ref: string; t_ms: number; end_ms: number }>;
    duration_ms: number;
  };
  test.skip(!windows.length, "this pull has no damage windows");
  await openEverything(page);
  const viewport = page.getByTestId("timeline-viewport");
  const trackWidth = await viewport.evaluate((v) => v.scrollWidth);
  for (const w of windows.slice(0, 5)) {
    const block = page.locator(`[data-marker="${w.ref}"]`);
    const width = await block.evaluate((el) => el.getBoundingClientRect().width);
    // At least the 2 px hairline, otherwise the span's share of the track.
    expect(width).toBeCloseTo(Math.max(2, ((w.end_ms - w.t_ms) / duration_ms) * trackWidth), 0);
  }
  // The shading spans every drawn row, from under the phases to the axis.
  const band = page.locator(`[data-window-band="${windows[0]!.ref}"]`);
  await expect(band).toHaveAttribute("y", "30");
});

test("presets pick the rows, the menu says what the pull lacks, and the choice survives a reload", async ({ page }) => {
  const body = await timelineBody(page);
  await open(page);
  const labels = () =>
    page.locator("[data-label-channel]").evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.labelChannel));
  // The default, Mechanics: mechanics open, deaths, damage taken vs healing and dispels; each only when the pull has it.
  expect(await labels()).toEqual([
    "mechanics",
    ...(body.deaths.length ? ["deaths"] : []),
    ...(hasSeries(body) ? ["taken-vs-healing"] : []),
    ...(body.dispels.length ? ["dispels"] : []),
  ]);
  const presets = page.getByRole("group", { name: "Channel preset" });
  await presets.getByRole("button", { name: "Damage" }).click();
  // Damage: burn windows, raid buffs & Power Infusion, offensives, deaths; each only when the pull has it.
  const onOthers = (c: TimelineCast) => c.category === "offensive" && (c.target === "raid" || c.target === "external");
  const damage = [
    ...(body.burns.length ? ["burn-windows"] : []),
    ...(body.cooldowns.some(onOthers) ? ["raid-buffs"] : []),
    ...(body.cooldowns.some((c) => c.category === "offensive" && !onOthers(c)) ? ["offensives"] : []),
    ...(body.deaths.length ? ["deaths"] : []),
  ];
  await expect.poll(labels).toEqual(damage);
  // The marker group stays one tab stop across the new rows.
  await expect(page.locator("[role='group'][aria-label='Timeline markers'] [data-marker][tabindex='0']")).toHaveCount(1);

  await page.getByRole("button", { name: /^Channels/ }).click();
  // At this width the list is beside the chart, not over it.
  const menu = page.getByRole("region", { name: "Channels" });
  const [list, track] = await Promise.all([menu.boundingBox(), page.getByTestId("timeline-viewport").boundingBox()]);
  expect(track!.x + track!.width).toBeLessThan(list!.x);
  if (!body.burns.length) await expect(menu.locator("li[data-channel='burn-windows']")).toContainText("Not in this pull");
  await expect(menu.locator("li[data-channel='deaths']")).toContainText(
    `${body.deaths.length} death${body.deaths.length === 1 ? "" : "s"}`,
  );
  await page.keyboard.press("Escape");

  await page.reload();
  await expect(page.locator("[data-marker]").first()).toBeVisible({ timeout: 30_000 });
  await expect(presets.getByRole("button", { name: "Damage" })).toHaveAttribute("aria-pressed", "true");
  await expect.poll(labels).toEqual(damage);
});

test("Survival draws damage taken vs healing and the dispels, each with its tail back to the debuff", async ({
  page,
}) => {
  const body = await timelineBody(page);
  test.skip(!hasSeries(body) || !body.dispels.length, "this pull has no damage taken or no dispels");
  await open(page);
  await page.getByRole("group", { name: "Channel preset" }).getByRole("button", { name: "Survival" }).click();
  const series = page.locator("[data-row-channel='taken-vs-healing']");
  await expect(series).toBeVisible();
  const plot = series.getByRole("img", { name: /^Damage taken vs healing per second/ });
  await expect(plot).toBeVisible();
  await expect(plot.locator("polyline")).toHaveCount(2);
  await expect(page.locator("[data-label-channel='taken-vs-healing'] [data-readout]")).toBeVisible();
  // Every dispel is drawn or counted in "+N more"; one with an application has a tail.
  const drawn = page.locator("[data-row-channel='dispels'] [data-lane='dispel']");
  await expect(drawn.first()).toBeVisible();
  expect((await drawn.count()) + (await moreIn(page, "dispels"))).toBe(body.dispels.length);
  if (body.dispels.some((d) => d.applied_ms !== null && d.applied_ms < d.t_ms))
    expect(await page.locator("[data-row-channel='dispels'] [data-tail]").count()).toBeGreaterThan(0);
  // A dispel's tooltip says what was removed from whom.
  await drawn.first().hover();
  await expect(page.getByRole("tooltip")).toContainText("removed");
  // Nothing runs past the right edge.
  expect(await sidewaysOverflow(page)).toBeLessThanOrEqual(1);
});

test("rows move with the shared motion, not on the first render, and not at all under reduced motion", async ({ page }) => {
  await open(page);
  const row = page.locator("[data-row-channel='mechanics']");
  const animations = () => page.getByTestId("timeline-chart").evaluate((el) => el.getAnimations({ subtree: true }).length);
  const timing = () =>
    row.evaluate((el) => {
      const s = getComputedStyle(el);
      return `${s.transitionDuration} ${s.transitionTimingFunction}`;
    });
  // The first render, and what lands just after it (the mechanics' facts reshape the channel), animate nothing:
  // motion starts with the reader's first press, key or wheel.
  for (let i = 0; i < 5; i++) {
    expect(await animations()).toBe(0);
    await page.waitForTimeout(100);
  }
  expect(await timing()).toBe("0s cubic-bezier(0.2, 0, 0, 1)");
  // Folding the channel shrinks its row over the shared motion.
  await page.getByTestId("mechanics-toggle").click();
  await expect
    .poll(() => row.evaluate((el) => el.getAnimations().map((a) => (a as CSSTransition).transitionProperty)))
    .toContain("height");
  expect(await timing()).toBe("0.2s cubic-bezier(0.2, 0, 0, 1)");
  await page.getByTestId("mechanics-toggle").click();

  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect.poll(animations).toBe(0);
  expect(await timing()).toMatch(/^0s /);
  await page.getByTestId("mechanics-toggle").click();
  expect(await animations()).toBe(0);
  await page.getByTestId("mechanics-toggle").click();
});

test("the timeline passes axe in both themes, with the events table open", async ({ page }) => {
  await page.goto(`${PULL}?t=420341-430341`);
  await expect(page.getByTestId("zoomed-events").locator("tbody tr").first()).toBeVisible();
  await expectAccessible(page, { include: "[data-slot='pull-timeline'], [data-testid='zoomed-events']" });
});

test("budgets: first render, hover, click and step", { tag: "@budget" }, async ({ page }) => {
  await page.addInitScript(() => {
    const w = window as unknown as Record<string, number>;
    new MutationObserver(() => {
      if (w.__first === undefined && document.querySelector("[data-marker]")) w.__first = performance.now();
    }).observe(document, { childList: true, subtree: true });
  });
  await page.goto(PULL);
  await expect(page.locator("[data-marker]").first()).toBeVisible({ timeout: 30_000 });
  const first = await page.evaluate(() => (window as unknown as Record<string, number>).__first!);

  // Time from an input event's own timestamp to the DOM showing its result.
  const measure = (kind: "hover" | "click" | "step") =>
    page.evaluate(
      (k) =>
        new Promise<number>((resolve) => {
          let start = 0;
          const stamp = (e: Event) => (start = e.timeStamp || performance.now());
          const done = () => resolve(performance.now() - start);
          const check = () => {
            if (k === "hover" && document.querySelector("[data-slot='tooltip-content']")) return true;
            if (k === "click" && document.querySelector("[data-lane='death'][aria-pressed='true']")) return true;
            if (k === "step") {
              const el = document.activeElement as HTMLElement | null;
              return !!el?.dataset.marker && el.dataset.marker !== (window as unknown as { __from?: string }).__from;
            }
            return false;
          };
          const type = k === "hover" ? "pointermove" : k === "click" ? "click" : "keydown";
          document.addEventListener(type, stamp, { capture: true, once: true });
          const poll = () => {
            if (start && check()) done();
            else requestAnimationFrame(poll);
          };
          requestAnimationFrame(poll);
        }),
      kind,
    );

  const death = page.locator("[data-lane=death]").last();
  const hoverP = measure("hover");
  await page.waitForTimeout(100); // let the listener arm before the input
  await death.hover();
  const hover = await hoverP;

  // Five clicks, judged by their median: a click also opens the detail window, and on a dev server the first one after
  // a load runs code no other has, so a single click swings by half its time from run to run.
  const clicks: number[] = [];
  for (let i = 0; i < 5; i++) {
    const clickP = measure("click");
    await page.waitForTimeout(100); // let the listener arm before the input
    await death.click();
    clicks.push(await clickP);
    // The click opened the detail dialog, which is modal: close it before the next click, or stepping on the timeline.
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("context-panel")).toHaveCount(0);
  }
  const click = clicks.toSorted((a, b) => a - b)[2]!;

  await death.focus();
  await page.evaluate(() => {
    (window as unknown as { __from?: string }).__from = (document.activeElement as HTMLElement).dataset.marker;
  });
  const stepP = measure("step");
  await page.waitForTimeout(100); // let the listener arm before the input
  await page.keyboard.press("ArrowLeft");
  const step = await stepP;

  const fixed = (n: number) => Math.round(n);
  console.log(`BUDGET first_render_ms=${fixed(first)} hover_ms=${fixed(hover)} click_ms=${fixed(click)} (of ${clicks.map(fixed).join(", ")}) step_ms=${fixed(step)}`);
  expect(first).toBeLessThan(1500);
  expect(hover).toBeLessThan(INPUT_BUDGET_MS);
  expect(click).toBeLessThan(INPUT_BUDGET_MS);
  expect(step).toBeLessThan(INPUT_BUDGET_MS);
});

/**
 * Zooms the axis in `steps` steps with the button (above the chart), then scrolls the strip to the window's top once it
 * has opened, so the chart under it is in view.
 */
async function zoomIn(page: import("@playwright/test").Page, steps: number) {
  const button = page.getByRole("button", { name: "Zoom in", exact: true });
  for (let i = 0; i < steps; i++) await button.click();
  await expect(page.getByTestId("timeline-viewport")).toHaveAttribute("data-zoom", String(1.25 ** steps));
  await expect(page.getByRole("slider", { name: /^Visible: / })).toBeVisible();
  await page.getByTestId("whole-pull-strip").evaluate(async (el) => {
    await Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished));
    el.scrollIntoView({ block: "start" });
  });
}

test("the crosshair follows the pointer and the series readout follows it", async ({ page }) => {
  await open(page);
  const viewport = page.getByTestId("timeline-viewport");
  const box = (await viewport.boundingBox())!;
  const crosshair = page.getByTestId("crosshair");
  const readout = page.locator("[data-label-channel='taken-vs-healing'] [data-readout]");
  await expect(crosshair).toBeHidden();
  await page.mouse.move(box.x + box.width * 0.2, box.y + 60);
  await expect(crosshair).toBeVisible();
  const first = await readout.getAttribute("data-readout");
  await page.mouse.move(box.x + box.width * 0.7, box.y + 60, { steps: 4 });
  await expect(readout).not.toHaveAttribute("data-readout", first!);
  await expect(readout).not.toContainText("Peak");
  await page.mouse.move(box.x + box.width / 2, box.y - 200);
  await expect(crosshair).toBeHidden();
});

test("dragging the zoomed track pans it and selects nothing", async ({ page }) => {
  await open(page);
  await zoomIn(page, 6);
  const viewport = page.getByTestId("timeline-viewport");
  const box = (await viewport.boundingBox())!;
  const scroll = () => viewport.evaluate((v) => v.scrollLeft);
  const before = await scroll();
  const y = box.y + 80; // over the rows, under the phases band
  const x = box.x + box.width / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 200, y, { steps: 8 });
  await page.mouse.up();
  await expect.poll(scroll).toBeCloseTo(before + 200, -1);
  await expect(page).not.toHaveURL(/ref=/);
});

test("the whole-pull strip shows while zoomed, and dragging its box moves the track", async ({ page }) => {
  await open(page);
  const strip = page.getByTestId("whole-pull-strip");
  await expect(strip).not.toHaveAttribute("data-shown");
  await zoomIn(page, 6);
  await expect(strip).toHaveAttribute("data-shown", "");
  const viewBox = page.getByRole("slider", { name: /^Visible: / });
  await expect(viewBox).toBeVisible();
  const viewport = page.getByTestId("timeline-viewport");
  const scroll = () => viewport.evaluate((v) => v.scrollLeft);
  const name = await viewBox.getAttribute("aria-label");
  const before = await scroll();
  const b = (await viewBox.boundingBox())!;
  const x = b.x + b.width / 2;
  const y = b.y + b.height / 2;
  const dx = b.x > 300 ? -150 : 150;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx, y, { steps: 6 });
  await page.mouse.up();
  await expect(viewBox).not.toHaveAttribute("aria-label", name!);
  expect(Math.sign((await scroll()) - before)).toBe(Math.sign(dx));
  // The keys move it too.
  const named = await viewBox.getAttribute("aria-label");
  await viewBox.focus();
  await page.keyboard.press("Home");
  await expect(viewBox).not.toHaveAttribute("aria-label", named!);
  expect(await scroll()).toBe(0);
  await page.getByRole("button", { name: "Whole pull" }).click();
  await expect(strip).not.toHaveAttribute("data-shown");
});

test("Zoom in brings the whole-pull strip it opens into view", async ({ page }) => {
  await open(page);
  const button = page.getByRole("button", { name: "Zoom in", exact: true });
  // The zoom buttons at the window's bottom edge: the strip opens below them, outside the window.
  await button.evaluate((el) => window.scrollBy(0, el.getBoundingClientRect().bottom - window.innerHeight + 2));
  await button.click();
  const strip = page.getByTestId("whole-pull-strip");
  await expect(strip).toHaveAttribute("data-shown", "");
  await expect(page.getByRole("slider", { name: /^Visible: / })).toBeInViewport({ ratio: 1 });
  await expect(button).toBeInViewport();
});
