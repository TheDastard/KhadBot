import { ApiError } from "@khadbot/api-client";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LookupError } from "./lookup-error";

vi.mock("@/lib/session", () => ({ useSignedIn: () => true }));
vi.mock("@/components/account", () => ({ PrivateLogCard: () => null }));

afterEach(cleanup);

function show(status: number, code: string, retryAfterS: number | null = null) {
  const error = new ApiError({ status, code, message: "from the API", retryAfterS });
  render(<LookupError error={error} failedAt={Date.now()} onRetry={vi.fn()} onEditCode={vi.fn()} />);
  return screen.getByRole("alert");
}

describe("LookupError", () => {
  it("shows the API's own 429 as too many requests, with the retry countdown", () => {
    const card = show(429, "rate_limited", 30);
    expect(card.textContent).toContain("Too many requests");
    expect(card.textContent).not.toContain("WarcraftLogs is busy");
    expect(screen.getByRole("button", { name: /Retry in/ })).toHaveProperty("disabled", true);
  });

  it("keeps WarcraftLogs busy for a budget wait", () => {
    expect(show(429, "budget_exhausted", 30).textContent).toContain("WarcraftLogs is busy");
  });

  it("shows a 413 as too large instead of KhadBot not responding", () => {
    const card = show(413, "body_too_large");
    expect(card.textContent).toContain("That request is too large");
    expect(card.textContent).not.toContain("isn't responding");
  });
});
