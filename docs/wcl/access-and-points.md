# WarcraftLogs API: access and points

## Access

- **Endpoints.** A client-credentials token from `https://www.warcraftlogs.com/oauth/token` queries
  `/api/v2/client`. Private reports need a user token and `/api/v2/user`.
- **A refused app token is remembered.** `WarcraftLogsClient` shares one token request between concurrent callers.
  When the token endpoint refuses the client credentials (HTTP 400, 401 or 403), every client in the process with
  the same credentials fails without a request for `TOKEN_REFUSAL_TTL_SECONDS` (60 s); a 5xx or network error isn't
  remembered. User tokens are unaffected: a 401 on one still asks for a fresh token and retries once.
- **User sign-in** (`wcl/oauth.py`) is the OAuth 2.0 authorization code grant with PKCE:
  - The authorize page is `https://www.warcraftlogs.com/oauth/authorize`, with `client_id`, `redirect_uri`,
    `response_type=code`, `code_challenge`, `code_challenge_method=S256` and `state`. Reading reports needs no
    `scope`; `KHADBOT_WCL_SCOPE` sends one if a later use needs it.
  - The code is exchanged at the token URL with `grant_type=authorization_code`, `code`, `code_verifier`,
    `redirect_uri`, `client_id` and the client secret. WCL treats the client as confidential and refuses the
    exchange without the secret (HTTP 400, `invalid_request`). The response carries a refresh token alongside the
    access token.
  - Access tokens are renewed with the standard `refresh_token` grant. WCL doesn't document whether a refresh
    returns a new refresh token, so KhadBot keeps the old one when the response has none.
  - The signed-in user is `userData { currentUser { id name } }`, which works on the user endpoint only.
- **Whether a token can read a report:** `reportData { report(code) { startTime } }` (operation `ReportReadable`,
  `wcl/reports.py`). A null report or a GraphQL error means it can't; a network failure, an HTTP error or a rate
  limit leaves the answer unknown.
- **Unreadable reports.** WCL answers HTTP 200, a null `report` and one GraphQL error whose `path` is
  `["reportData", "report"]`. Recorded on the app token on 2026-12-12:

  | Report | Message | Client raises |
  |---|---|---|
  | Private (a public report its owner made private) | `You do not have permission to view this report.` | `WarcraftLogsPrivateReportError` |
  | No such code | `This report does not exist.` | `WarcraftLogsReportNotFoundError` |

  `WarcraftLogsClient` matches these messages (and the older guesses "private" and "forbidden") in lower case, by
  substring; any other GraphQL error stays a plain `WarcraftLogsAPIError`.
- **The point counter:** `rateLimitData` ("Reading the counter" below). A read costs 1 point (`probes.md`,
  "Budget probe results").

## Rate limits and point types

Source: WCL's API client settings page and its "Rate Limits" and "Point Types" documentation.

### Limits

- **Per account, per 60-minute window.** One allowance covers every API client the account owns; a second client
  on the same account adds no points.
- **Two schemes.** WCL is moving accounts from its current limits to new ones. An account opts in with "Use New
  Limits" on the client settings page; API keys created on or after 2026-09-29 start on the new scheme.
  `KHADBOT_WCL_LIMIT_SCHEME` tells the budget which one applies (`docs/hosting/configuration.md`).

| Points | Current limits | New limits |
|---|---|---|
| Request (application) points | 3,600 an hour | 1,000 an hour |
| ↳ split into app-only and user-eligible spending | not tracked | tracked |
| Database points | not tracked | 250 an hour |
| User points | not shown | a small pool per signed-in user |

- **Subscriptions raise the limits** of the account that owns the client: Silver ($2 a month) more database
  points, Gold ($5) 3x the API points, Platinum ($10) 9x, Archon Alchemical Society ($25) Platinum's benefits.

### Point types

- **Application points** are the default. Every request spends them unless user points cover it.
- **Database points** are application points spent on fields the schema labels `[Database Points]`: fields backed
  by expensive database queries, such as rankings and report filtering. They count toward the application limit
  and also have their own, smaller limit. When that runs out, labelled fields return errors until the window
  resets; other fields keep working.
- **User points** are spent in addition to application points, by requests made with a user's token (an
  authorization code or PKCE sign-in, sent to `/api/v2/user`) on fields the schema labels `[User-Eligible Points]`.
  - Eligible: most report data (events, tables, graphs) and many character and guild fields, such as guild
    attendance and membership lists and character name, server and region.
  - Never eligible: rankings, even a character's, and anything through the v1 API, which has no user sign-in. A
    client-credentials token never spends user points.
  - Each user's pool is small. WCL spends it first and falls back to the application's points when it is empty,
    so the user doesn't hit a 429 while the application has points left.
  - `@onlySpendUserPoints` on a query (`query @onlySpendUserPoints { ... }`) turns the fallback off: the request
    fails rather than spend application points.

### Charging rules

- Every request costs at least 1 point.
- Before running a request, WCL holds 1 application point. If the request succeeds and spends only user points,
  the hold is released and the minimum charge goes to the user. So a client needs at least 1 application point
  free to send any request, even one the user pays for in full.
- The limit applies per window; `rateLimitData.pointsResetIn` says when the current one ends.

### Reading the counter

`rateLimitData` (schema page `ratelimitdata.doc.html`; read on the app token):

- `limitPerHour`, `pointsSpentThisHour` and `pointsResetIn` (seconds) are the application counter.
- `databaseLimitPerHour` and `databasePointsSpentThisHour` are the database-point counter. KhadBot's account, on the
  current limits, reads a database limit of 250.
- `userHasRemainingPoints` and `userPointsResetIn` describe the signed-in user's pool.
- `currentRequest` is a JSON breakdown of the request the read is part of: `total` (application plus user points,
  including the 1-point minimum), `application`, `user` and `database`. Asked in the same request as a query, it
  gives that query's own cost. User and database figures show without opting in to the new limits. On the app token
  the `user` part is charged to the application: `total` is what `pointsSpentThisHour` grows by.

### Commercial use

An app that uses database-point fields needs WCL's explicit approval before it is commercialised.

## Open questions

- **The new limits.** The size of a user's pool, and whether it differs by the user's own subscription. Whether a
  `rateLimitData` read with a user token shows that user's pool or the application's. Answering it needs the budget
  probe (`probes.md`) on an account that has opted in.
- **Field labels.** The schema labels fields one by one; the point-type lists above are WCL's examples. Check a
  field's label on its type's schema page before relying on it.
- **Sign-in.** The refresh grant and `currentUser` follow WCL's documentation and haven't been exercised against WCL
  (`docs/follow-ups.md`).
- **The readability check's cost.** `ReportReadable` is not measured; every request costs at least 1 point.
- **A deleted report's answer.** Not recorded: it is taken to be the "does not exist" answer a code that never existed
  gets. Fetch a report after its owner deletes it to confirm.
