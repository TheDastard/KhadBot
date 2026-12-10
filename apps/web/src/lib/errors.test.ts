import { ApiError } from "@khadbot/api-client";
import { describe, expect, it } from "vitest";

import { isApiRateLimit, requestLimit } from "./errors";

const apiError = (status: number, code: string) => new ApiError({ status, code, message: "from the API" });

describe("requestLimit", () => {
  it("names the API's own 429 as too many requests", () => {
    const error = apiError(429, "rate_limited");
    expect(isApiRateLimit(error)).toBe(true);
    expect(requestLimit(error)).toMatchObject({ kind: "rate", title: "Too many requests" });
  });

  it("names any 413 as too large", () => {
    expect(requestLimit(apiError(413, "body_too_large"))).toMatchObject({ kind: "size", title: "That request is too large" });
  });

  it.each([
    ["WarcraftLogs out of points", apiError(429, "budget_exhausted")],
    ["the visitor queue", apiError(429, "visitor_queue_full")],
    ["the review quota", apiError(429, "quota_exceeded")],
    ["a job WarcraftLogs rate limited (no status)", { code: "rate_limited", message: "" }],
    ["another error", apiError(500, "internal_error")],
    ["something that isn't an error", "nope"],
    ["nothing", null],
  ])("leaves %s alone", (_, error) => {
    expect(isApiRateLimit(error)).toBe(false);
    expect(requestLimit(error)).toBeNull();
  });

  it("reads the code and status an error card was given", () => {
    expect(requestLimit({ code: "rate_limited", status: 429 })?.kind).toBe("rate");
  });
});
