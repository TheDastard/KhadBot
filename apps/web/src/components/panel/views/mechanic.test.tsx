// apps/web/src/components/panel/views/mechanic.test.tsx
//
// The mechanic card, its tables, strip and deaths.

import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MechanicView } from "./mechanic";
import { MECH, names, renderIn } from "./test-setup";

vi.mock("next/navigation", async () => (await import("./test-setup")).navigationMock);
vi.mock("@/lib/queries", async () => (await import("./test-setup")).queriesMock);
vi.mock("@/components/pull/queries", async () => (await import("./test-setup")).pullQueriesMock);

afterEach(cleanup);

describe("MechanicView", () => {
  it("lists the mechanic's abilities as Wowhead links with their IDs", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const list = screen.getByTestId("mechanic-abilities");
    const links = within(list).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "https://www.wowhead.com/spell=1301007",
      "https://www.wowhead.com/spell=1301009",
    ]);
    expect(links[0]!.textContent).toBe("Unchecked Rage");
    expect(links[1]!.textContent).toBe("Spell 1301009");
    expect(list.textContent).toContain("1301009");
  });

  it("says what it is, how failures count, and draws the blame context", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(screen.getByText("The boss hits the raid when nobody is in melee.")).toBeTruthy();
    expect(screen.getByTestId("mechanic-rule").textContent).toContain("last held the NPC's aggro");
    expect(screen.getByText("Avoidable")).toBeTruthy();
    expect(screen.getByText("Severity high")).toBeTruthy();
    expect(screen.getByText(/Mechanic not yet verified/)).toBeTruthy();
    const clusters = screen.getByRole("region", { name: "Clusters" });
    expect(within(clusters).getByText("Charged to")).toBeTruthy();
    expect(within(clusters).getByText("Beyond reach")).toBeTruthy();
    expect(within(clusters).getByText("26.8 yd of 21")).toBeTruthy();
    expect(within(clusters).getByText("Dead")).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "Failures by player" })).getAllByRole("listitem")).toHaveLength(2);
  });

  it("chips each cluster's start time to its first hit", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const rows = within(screen.getByRole("region", { name: "Clusters" })).getAllByRole("row").slice(1);
    const chips = rows.map((r) => within(r).getByRole("link", { name: /open evidence ev:A:1:event:/ }));
    expect(chips.map((c) => c.textContent)).toEqual(["1:12.4", "4:02.1"]);
    expect(chips.map((c) => c.getAttribute("data-ref"))).toEqual(["ev:A:1:event:812", "ev:A:1:event:2930"]);
    expect(new URL(chips[0]!.getAttribute("href")!, "http://x").searchParams.get("ref")).toBe("ev:A:1:event:812");
    expect(rows[0]!.textContent).toContain("1:12.4–1:12.9");
  });

  it("chips the deaths in its window, from the overview", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const deaths = within(screen.getByTestId("mechanic-deaths")).getAllByRole("link");
    expect(deaths.map((d) => d.textContent)).toEqual(["Stage One · death 3 · Fay", "death 5 · Hal"]);
    expect(deaths.every((d) => !d.hasAttribute("data-in-cluster"))).toBe(true);
  });

  it("lays out in two columns from 720 px of its own width, one below", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const left = screen.getByTestId("mechanic-left");
    const right = screen.getByTestId("mechanic-right");
    const grid = left.parentElement!;
    expect(grid).toBe(right.parentElement);
    expect(grid.parentElement!.classList.contains("@container")).toBe(true);
    expect(grid.className).toContain("grid-cols-1");
    expect(grid.className).toContain("@[720px]:grid-cols-2");
    expect(within(left).getByTestId("mechanic-rule")).toBeTruthy();
    expect(within(left).getByRole("list", { name: "Failures by player" })).toBeTruthy();
    expect(within(right).getByRole("region", { name: "Clusters" })).toBeTruthy();
    expect(within(right).getByTestId("mechanic-deaths")).toBeTruthy();
  });

  it("heads each table's columns, the clusters' by whether anyone is blamed", () => {
    const heads = (name: string) =>
      within(screen.getByRole("region", { name })).getAllByRole("columnheader").map((h) => h.textContent);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(heads("Clusters")).toEqual(["#", "Time", "Hits", "Fail", "Charged to", "At the hit"]);
    expect(heads("Failures outside clusters")).toEqual(["#", "Time", "Charged to", "On"]);
    cleanup();
    const cluster_rows = MECH.cluster_rows.map((c) => ({ ...c, blamed: null, blame_state: null, failed_players: ["Ana", "Bob"] }));
    renderIn(<MechanicView record={{ ...MECH, cluster_rows }} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(heads("Clusters")).toEqual(["#", "Time", "Hits", "Fail", "Failed"]);
    expect(within(screen.getByRole("region", { name: "Clusters" })).getAllByRole("row")[1]!.textContent).toContain("Ana, Bob");
  });

  it("highlights no cluster without ?c=", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(document.querySelector("tr[aria-current]")).toBeNull();
  });
});

describe("MechanicView failures outside clusters", () => {
  afterEach(() => window.history.replaceState(null, "", "/r/A/p/1"));

  it("lists each with its time opening its own log row, who it is charged to and whom it landed on", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const table = screen.getByRole("region", { name: "Failures outside clusters" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.getAttribute("data-failure"))).toEqual(["1", "2"]);
    const chip = within(rows[1]!).getByRole("link", { name: "3:00.0: open evidence ev:A:1:event:2100" });
    expect(decodeURIComponent(chip.getAttribute("href")!)).toContain("ref=ev:A:1:event:2100");
    expect(rows[1]!.textContent).toContain("—");
    expect(rows[0]!.textContent).toContain("Cy");
  });

  it("is left out when every failure is a hit", () => {
    renderIn(<MechanicView record={{ ...MECH, failure_rows: [] }} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(screen.queryByTestId("mechanic-failures")).toBeNull();
  });

  it("opened at a failure, highlights its row", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&f=2`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const row = document.querySelector('tr[data-failure="2"]')!;
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(document.querySelector('tr[data-cluster][aria-current]')).toBeNull();
    expect(screen.getByText("Failures outside clusters · opened at failure 2")).toBeTruthy();
  });
});

describe("MechanicView strip", () => {
  afterEach(() => window.history.replaceState(null, "", "/r/A/p/1"));

  it("draws the phases, a tick per cluster and a diamond per failure outside clusters, each named", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const strip = screen.getByRole("group", { name: "Where on the pull" });
    expect(Array.from(strip.querySelectorAll("[data-strip-phase]")).map((p) => p.getAttribute("data-strip-phase"))).toEqual([
      "p1",
      "p2",
    ]);
    const ticks = within(strip).getAllByRole("button");
    expect(ticks.map((t) => t.getAttribute("aria-label"))).toEqual([
      "Cluster 1, 1:12.4, 1 failure",
      "Cluster 2, 4:02.1, 1 failure",
      "Failure 1 outside clusters, 2:00.3, charged to Cy",
      "Failure 2 outside clusters, 3:00.0, on Dee",
    ]);
    expect(ticks[3]!.style.left).toBe("60%");
    expect(ticks.every((t) => t.getAttribute("aria-pressed") === "false")).toBe(true);
  });

  it("focuses a tick's row when pressed, and outlines the focused one", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    fireEvent.click(screen.getByRole("button", { name: /^Failure 2 outside clusters/ }));
    let params = new URLSearchParams(window.location.search);
    expect([params.get("ref"), params.get("c"), params.get("f")]).toEqual([MECH.ref, null, "2"]);
    const diamond = screen.getByRole("button", { name: /^Failure 2 outside clusters/ });
    expect(diamond.getAttribute("aria-pressed")).toBe("true");
    expect(diamond.className).toContain("outline-acc");
    expect(document.querySelector('tr[data-failure="2"]')!.getAttribute("aria-current")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: /^Cluster 1,/ }));
    params = new URLSearchParams(window.location.search);
    expect([params.get("c"), params.get("f")]).toEqual(["1", null]);
    expect(document.querySelector('tr[data-cluster="1"]')!.getAttribute("aria-current")).toBe("true");
  });

  it("is one tab stop, at the focused tick, and the arrow keys walk the ticks in time order", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&f=1`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const ticks = within(screen.getByRole("group", { name: "Where on the pull" })).getAllByRole("button");
    expect(ticks.filter((t) => t.tabIndex === 0).map((t) => t.dataset.tick)).toEqual(["f1"]);
    const walk = (key: string) => {
      fireEvent.keyDown(document.activeElement!, { key });
      return (document.activeElement as HTMLElement).dataset.tick;
    };
    ticks.find((t) => t.dataset.tick === "f1")!.focus();
    expect([walk("ArrowRight"), walk("ArrowRight"), walk("ArrowRight"), walk("ArrowLeft"), walk("Home"), walk("End")]).toEqual(
      ["f2", "c2", "c2", "f2", "c1", "c2"],
    );
  });

  it("puts the first tick in time in the tab order when none is focused", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const ticks = within(screen.getByRole("group", { name: "Where on the pull" })).getAllByRole("button");
    expect(ticks.filter((t) => t.tabIndex === 0).map((t) => t.dataset.tick)).toEqual(["c1"]);
  });
});

describe("MechanicView opened at a cluster", () => {
  const scrolled = vi.fn();
  beforeEach(() => {
    scrolled.mockClear();
    Element.prototype.scrollIntoView = scrolled;
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&c=2`);
  });
  afterEach(() => {
    window.history.replaceState(null, "", "/r/A/p/1");
    // jsdom has no scrollIntoView; take the stub away again.
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  });

  it("highlights that cluster's row and scrolls it into view", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const row = document.querySelector('tr[data-cluster="2"]')!;
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(row.className).toContain("bg-acct");
    expect(row.querySelector("td")!.className).toContain("shadow-[inset_3px_0_0_var(--acc)]");
    expect(document.querySelector('tr[data-cluster="1"]')!.hasAttribute("aria-current")).toBe(false);
    expect(screen.getByText("Clusters · opened at cluster 2")).toBeTruthy();
    expect(scrolled).toHaveBeenCalledTimes(1);
    expect(scrolled.mock.contexts[0]).toBe(row);
  });

  it("outlines the deaths inside the cluster's window", () => {
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    const deaths = within(screen.getByTestId("mechanic-deaths")).getAllByRole("link");
    const inside = deaths.filter((d) => d.getAttribute("data-in-cluster") === "true");
    expect(inside.map((d) => d.textContent)).toEqual(["death 5 · Hal · in cluster 2"]);
    expect(inside[0]!.className).toContain("outline-acc");
    expect(deaths[0]!.className).not.toContain("outline-acc");
  });

  it("scrolls to a failure's row, and on to a cluster's when the strip moves there", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&f=2`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(scrolled.mock.contexts).toEqual([document.querySelector('tr[data-failure="2"]')]);
    fireEvent.click(within(screen.getByRole("group", { name: "Where on the pull" })).getByRole("button", { name: /^Cluster 1,/ }));
    const row = document.querySelector('tr[data-cluster="1"]')!;
    expect(row.getAttribute("aria-current")).toBe("true");
    expect(scrolled.mock.contexts[1]).toBe(row);
    expect(document.querySelector('tr[data-failure="2"]')!.hasAttribute("aria-current")).toBe(false);
  });

  it("ignores a c that names none of its clusters", () => {
    window.history.replaceState(null, "", `/r/A/p/1?ref=${encodeURIComponent(MECH.ref)}&c=9`);
    renderIn(<MechanicView record={MECH} evidenceRef={MECH.ref} code="A" fight={1} names={names} />);
    expect(document.querySelector("tr[aria-current]")).toBeNull();
    expect(scrolled).not.toHaveBeenCalled();
  });
});
