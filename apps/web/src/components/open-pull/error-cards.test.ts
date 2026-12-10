// apps/web/src/components/open-pull/error-cards.test.ts
//
// Which card each API error or failed job gets on the opening-a-pull screen.

import { describe, expect, it } from "vitest";

import { errorCard } from "./error-cards";

describe("errorCard", () => {
  it("offers sign-in when too many visitors' pulls are loading", () => {
    const card = errorCard({ code: "visitor_queue_full", message: "Many pulls are being opened right now." });
    expect(card.action).toBe("sign-in");
    expect(card.tone).toBe("info");
    expect(card.title).toMatch(/many pulls are loading/i);
  });

  it.each(["rate_limited", "budget_wait", "budget_exhausted"])("shows the busy card with retry for %s", (code) => {
    const card = errorCard({ code, message: "" });
    expect(card).toMatchObject({ code, action: "retry", tone: "warn" });
  });

  it("tells the API's own rate limit apart from WarcraftLogs being busy", () => {
    expect(errorCard({ code: "rate_limited", message: "" }).title).toBe("WarcraftLogs is busy");
    const own = errorCard({ code: "rate_limited", message: "Too many requests from this address.", status: 429 });
    expect(own).toMatchObject({ code: "rate_limited", title: "Too many requests", action: "retry", tone: "warn" });
    expect(errorCard({ code: "budget_exhausted", message: "", status: 429 }).title).toBe("WarcraftLogs is busy");
  });

  it("gives a 413 its own card", () => {
    const card = errorCard({ code: "body_too_large", message: "The request body is larger than 65536 bytes.", status: 413 });
    expect(card).toMatchObject({ code: "body_too_large", title: "That request is too large", action: "retry" });
  });

  it("answers a job that is gone, or on a report that can no longer be read, with start again", () => {
    expect(errorCard({ code: "job_not_found", message: "No such job." }).action).toBe("start-again");
  });

  it("falls back to the server's message for an unknown code", () => {
    const card = errorCard({ code: "something_new", message: "Details from the server." });
    expect(card).toMatchObject({ body: "Details from the server.", action: "start-again" });
  });
});
