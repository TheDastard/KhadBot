// apps/web/src/lib/errors.ts
//
// The API's own request limits, told apart from WarcraftLogs being busy, for every screen that shows an error.
// The API's middleware answers 429 `rate_limited` (too many requests from one address, with `Retry-After`) and 413
// `body_too_large` on any route. WarcraftLogs being busy is a different answer: 429 `budget_exhausted` from a route,
// or a job whose error is `rate_limited`, which has no HTTP status. So the status decides: a `rate_limited` code
// with status 429 is KhadBot's own limit, the same code on a job is WarcraftLogs'.
//
//   const limit = requestLimit(error);
//   <ErrorState title={limit?.title ?? "These events couldn't be shown"} body={limit?.body ?? error.message} ... />

import { isApiError } from "@khadbot/api-client";

export interface RequestLimit {
  kind: "rate" | "size";
  title: string;
  body: string;
}

/** What `requestLimit` reads: an `ApiError`, or the code and status an error card was given. */
export interface ErrorLike {
  code: string;
  status?: number;
}

const RATE: RequestLimit = {
  kind: "rate",
  title: "Too many requests",
  body: "KhadBot has had too many requests from your address in the last minute. Wait a moment, then try again.",
};

const SIZE: RequestLimit = {
  kind: "size",
  title: "That request is too large",
  body: "What was sent is larger than KhadBot accepts. Shorten it, then try again.",
};

/** True for the API's own 429 (too many requests from this address), not for WarcraftLogs being busy. */
export function isApiRateLimit(error: unknown): boolean {
  const e = errorLike(error);
  return e?.status === 429 && e.code === "rate_limited";
}

/**
 * The copy for an answer the API's own limits gave (429 `rate_limited`, or any 413), or null for every other error,
 * WarcraftLogs being busy included.
 */
export function requestLimit(error: unknown): RequestLimit | null {
  const e = errorLike(error);
  if (!e) return null;
  if (e.status === 413) return SIZE;
  if (isApiRateLimit(e)) return RATE;
  return null;
}

function errorLike(error: unknown): ErrorLike | null {
  if (isApiError(error)) return { code: error.code, status: error.status };
  if (typeof error === "object" && error !== null && typeof (error as ErrorLike).code === "string") {
    const { code, status } = error as ErrorLike;
    return { code, status: typeof status === "number" ? status : undefined };
  }
  return null;
}
