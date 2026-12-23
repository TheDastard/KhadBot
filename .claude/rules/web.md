---
paths:
  - "apps/**"
  - "packages/**"
---

# Web and TypeScript

The TypeScript side is a pnpm workspace: `apps/web` (the dashboard), later `apps/desktop` and `apps/discord`, and `packages/api-client`, the client generated from `contracts/openapi.json` that every app uses.

- Data views are client components over the hosted API (TanStack Query). Don't fetch report data in server components.
- The browser talks to the KhadBot API, with two stated exceptions. First, Wowhead's tooltip script (`https://wow.zamimg.com/js/tooltips.js`), which turns ability links (`https://www.wowhead.com/spell=<id>`) into tooltips and icons, as Warcraft Logs does; it is the only third-party script or image host. The server fetches and stores no Wowhead content. Every other game image (portraits, boss thumbnails, spell and mechanic icons) is a path on the API's origin from `GET /v1/art/encounters` or `GET /v1/art/spells`, made absolute in `components/shared/boss-art.tsx`; show the listing's `attribution` line wherever one is drawn. The embed config and the Content-Security-Policy hosts are in `docs/game-art.md`. Every image has a fallback and the app passes its tests with all of them missing. Second, error reports: a build with `NEXT_PUBLIC_SENTRY_DSN` sends client-side errors to that DSN's ingest host (`lib/error-reporting.ts`, started by `instrumentation-client.ts`; HOST-26), tagged with `NEXT_PUBLIC_KHADBOT_ENV` (`unset` when empty) and `NEXT_PUBLIC_KHADBOT_VERSION` as environment and release, scrubbed of cookies, headers, bodies and query strings; without it the SDK never loads. The app declares no CSP yet; when it gets one, `connect-src` must allow the ingest host.
- Types come only from the generated client. Never hand-write a type for an API payload and never edit the generated files; regenerate them after `mise run gen:contracts`.
- Build to the dashboard design canvas: https://claude.ai/artifact/GJLAo3qYdKq24Ro79bN7cr (read it with the Artifact tool).
- Every status (kill or wipe, pass or fail, running or done) has a text label. Colour alone never carries meaning.
- Add packages with `pnpm --filter <package> add` at an exact version. Never hand-merge `pnpm-lock.yaml`; run `pnpm install`.

## Capabilities

The app runs only against the hosted API: in development the dev loop (hosted mode on your own machine), which `docs/hosting/` documents. Local mode is the CLI and serves no API. The API says what it offers; the app does not guess.

- Read `GET /v1/health` at start, before the first screen. Its `features` (`sign_in`, `ingest_jobs`, `live_watch`, `budget`, `reviews`, `chat`, `report_lookup`, `raid_search`) say which areas exist, each true only when that area's routes are mounted. Branch only on `features`: never on the API base URL, the environment or a 404.
- Hide navigation to any area whose feature is off. A direct link to one shows "Not available on this server yet", not a blank page or an error.
- `NEXT_PUBLIC_API_BASE` picks the API in every environment; assume no `localhost` default in code.
- A new optional area adds its flag to `Features` in the same change that mounts its routes; the app shows it only when the flag is true.

## The workspace

- `package.json` (private, `packageManager` pins pnpm), `pnpm-workspace.yaml` and `pnpm-lock.yaml` at the root. The chosen versions and the reasons are in `docs/decisions/web.md` (web workspace).
- `packages/api-client` (`@khadbot/api-client`): `src/schema.d.ts` generated from `contracts/openapi.json` (`mise run gen:types`; `check:web` fails when it drifts), `createApiClient` (openapi-fetch; the cookie, and the `X-KhadBot-CSRF` header on every POST, PUT, PATCH and DELETE), `unwrap` (data, or an `ApiError` with `status`, `code`, `message`, `retryAfterS` and `requestId`, the response's `X-Request-ID` when valid; `api_unreachable` when nothing answered) and `apiUrl` / `openEventStream`. Type a response as `ApiGet<"/v1/...">`, not `Schema<"...">`: openapi-fetch reads tuples more loosely than the schema. `Schema<"...">` is for request bodies and enums.
- `apps/web` (`@khadbot/web`): Next.js App Router, strict TypeScript, Tailwind v4, shadcn/ui components written into `components/ui/` by hand from shadcn's source (its CLI fetches from its own registry), TanStack Query. Pages are client components; `app/layout.tsx` is the only server component that matters.
- In the app, reach the API only through `lib/api.ts` (`api()`, `apiHref`, `apiEvents`). It reads `/v1/health` without the cookie and sends the cookie afterwards only when `features.sign_in` is on.
- Gate: `mise run check:web` (drift check, ESLint with no warnings, `tsc`, Vitest); `mise run check:all` runs it after `mise run check`.

## Who owns what in apps/web/src

Each area works in its own directories; wiring into someone else's file is a few lines at a marked slot. A change an area needs in `components/shared/` or `lib/` after the shell has landed goes in its own small commit.

| Path | Owner |
|---|---|
| Workspace root files, `packages/api-client/`, `app/layout.tsx`, `app/providers.tsx`, `app/fonts.ts`, `app/page.tsx`, `app/r/[code]/p/[fight]/` (route shells and slots), `lib/`, `styles/`, `components/ui/`, `components/shared/` | Shell |
| `components/account/` (and the top bar's account slot) | Sign-in and account menu |
| `components/raids/` (and the `raids-page` slot, filled; its Guild and Character tab slots are `raids-guild` and `raids-character`) | Raids page and log search |
| `components/raids/guild/`, `components/raids/character/` (and the Guild and Character tab slots) | Guild and character search |
| `components/open-pull/` (and the `pull-not-loaded` slot) | Opening a pull |
| `components/pull/`, `components/panel/` (and the `pull-body` slot) | The pull's frame, tabs and pages, and the context panel |
| `components/timeline/`, `components/events/` (placed on Replay) | Timeline and zoomed events |
| `components/replay/` (placed on Replay through `ReplayAndTimeline`) | Replay |
| `components/review/` (and the pull header's `review-button` slot) | Pull reviews |

## Route shells and slots

A slot is a spot marked `Slot: <name>` in a comment, where one area's component goes; a new slot starts as a `<SlotPlaceholder slot="...">` (a dashed box with `data-slot`) until its area replaces that line. Every slot of the first round is filled. Marked spots with nothing in them yet: the night overview's links (`views` in the top bar, `night-overview` on the night card, and the breadcrumb's report code, plain text until then).

- `/` (`app/page.tsx`): `raids-page` inside the page column under the top bar. The Raids page renders its own "Raids" heading. With `features.report_lookup` off it shows "Not available on this server yet" instead of the search.
- `/r/[code]/p/[fight]` and its tabs (`/deaths`, `/mechanics`, `/throughput`, `/replay`; Summary is the bare address): `layout.tsx` holds the shell (`pull-route.tsx`), which reads the digest (`usePullDigest`) and picks a branch; `[[...view]]/page.tsx` is `PullView` (`components/pull/pull-view.tsx`), which picks the page from the path. Digest written: `pull-body` (`PullFrame`, `components/pull/pull-frame.tsx`): the rail (240 px, or a 52 px strip collapsed: `rail-state.ts`; held folded on Replay in the Beside layout), the one-row header (`header.tsx`, with Pull details, `pull-details.tsx`), the tabs (`tabs.tsx`: a tab's number is its `numbers` prop, nothing passing one yet), the pull strip (`pull-strip.tsx`), the page, and the detail window (`components/panel/context-panel.tsx`, open while `?ref=` is set: a modal dialog that pops out into a non-modal inspector; the replay selects a ref quietly, leaving it closed until "Open evidence" opens the inspector, through `components/panel/open-request.ts`). Digest 404 (`pull_not_found` or `report_not_found`) and `features.ingest_jobs` on: `pull-not-loaded` (`PullNotLoaded` from `components/open-pull/`, props `code`, `fight`); it invalidates `queryKeys.pull(code, fight)` when the digest is written, which swaps the pull in without a reload. With `ingest_jobs` off that branch shows "Not available on this server yet".
- A section marks the focus player's rows with `useFocusName(code)` (`components/pull/focus-player.tsx`) and never hides the others.
- The pages (`components/pull/pages.tsx`) are compositions of sections that read the pull from `usePull()` (`pull-context.ts`). A new tab is a row in `PULL_TABS` (`lib/pull-route.ts`), a page there and a case in `PullView`; a page about one subject of a tab uses `SubjectPage` (`subject.tsx`). Change tab only through `openTab` (`tab-navigation.ts`), never `router.push`, which waits for the server (WEB-75). Replay is `ReplayView` and `PullTimeline` in the reader's layout (`components/replay/layout.tsx`, `layout-state.ts`: remembered per browser, never in the URL; `useReplayLayout()` gives the timeline its following window and the replay the Moments slot).
- Top bar (`components/shared/top-bar.tsx`): pages pass `breadcrumb` (`<Breadcrumb items=...>`); the views slot is empty this round (the night overview's tab returns there); `AccountSlot` renders only with `features.sign_in`.

## Shared code

- `lib/capabilities.tsx`: `CapabilitiesGate` (reads `/v1/health` first), `useFeatures()`, `useFeature(name)`, `<RequireFeature feature area>` (the "Not available on this server yet" notice when off).
- `lib/focus.ts`: the pull page's focus in the URL: `ref`, `c` (a mechanic's 1-based cluster, dropped by any `ref` change that doesn't set it), `f` (likewise its 1-based failure outside clusters; `c` and `f` exclude each other), `t` (fight-relative ms: a window `start-end`, or one moment, the playhead), `full` (`1`) and `follow` (the focus player's actor ID, which the replay follows; `setFollow` remembers it per report and `useRememberedFocus` puts it into an address without one, WEB-80); each change replaces the current history entry (`replaceState`, no server round trip), so Back and Forward move between pages (a pull's tabs are pages), never between selections. Read it through a slice (`useFocusRef`, `useFocusCluster`, `useFocusFailure`, `useFocusFull`, `useFocusWindow`, `useFocusPlayhead`, `useFocusFollow`, `useIsFocusedRef`, `useFocusBaseSearch`, `useFocusCarried`) so a component re-renders only when its part changes, and change it with `useFocusActions()` (`setRefAtCluster` and `setRefAtFailure` set a mechanic's ref and its cluster or failure in one replace); `useFocus()` returns everything and re-renders on every change. `<FocusSync />` (in the pull's frame) passes on Next.js's own URL changes. `windowAround(ms)` gives the 10 s zoom.
- `lib/pull-route.ts`: the addresses of a pull's pages (`PULL_TABS`, `parsePullPath`, `pullTabPath`) and what the query keeps on another tab (`tabSearch`) or pull (`pullSearch`).
- `lib/playhead.ts`: the one playhead the replay and the timeline share. `?t` holds it (a window's is its start); playback moves it live (`setLivePlayhead`, no URL write per frame) and writes it on pause (`commitPlayhead`, which keeps a window it stops inside). Read it with `currentPlayhead` and `subscribePlayhead` when drawing outside React, `usePlayhead(stepMs)` in components.
- `lib/errors.ts`: `requestLimit(error)` (the title and body for the API's own limits: 429 `rate_limited` with a status, too many requests from one address, and any 413) and `isApiRateLimit`. Every screen that shows an error checks it first, so the API's limit never reads as WarcraftLogs being busy (`budget_exhausted`, or a job's `rate_limited`, which has no status).
- `lib/refs.ts`: `parseRef` / `buildRef` (the API's ref shapes), `pullPath`, `pullRef`, `refShortLabel`.
- `lib/format.ts`: `formatClock` (m:ss), `formatClockTenths` (m:ss.s), `formatPct` (one decimal, `<0.1%` above zero), `formatNumber`, `formatCompact`, `formatCountdown`.
- `lib/quality.ts`: the fight % bands (`qualityOf`, `barFill`, labels); `lib/classes.ts`: class to colour token.
- `lib/queries.ts`: `queryKeys` (prefixes by report and pull), `useHealth`, `usePullDigest` (the layout's, once per open pull: it holds `pullTimelineQuery` too and decides when both are old, WEB-78), `usePlayers`. Area queries live with their components and build keys from these prefixes.
- `components/shared/`: `BossThumbnail`, `BossPortrait`, `useBossArt` and `ArtFooter` (boss art and its attribution; `useEncounterArt` in `lib/queries.ts`), `useSpellIconUrls` and `SpellIcon` (a spell's icon from `GET /v1/art/spells`, the neutral square without one), `StatusBadge` (every status a word; loading uses Waiting, Loading, Ready, Stopped, Failed), `FightPct` and `FightPctBar`, `PlayerName`, `AbilityName` (a Wowhead spell link; fallback square and name-and-ID tooltip while the script is absent), `MechanicTooltip`, `MechanicName` and `MechanicIcon` (a mechanic's own tooltip, its name and its icon; see "Tooltips" below), `EvidenceChip` (passes other props on, so it can be a tooltip trigger), `ErrorState` (title, body, action, the `where · code` label; given the thrown `error`, a 5xx `ApiError` with a `requestId` adds a muted "Reference: <first 8>" line with a copy button for the full ID, `request-reference.tsx`), `RouteError` (what `app/error.tsx` and `app/global-error.tsx` render: an `ErrorState` with "Try again" and the reference, reporting the error), `Notice` (inline `role="status"`, no toasts), `NotAvailable`, skeletons (`SkeletonBlock`, `SkeletonText`, `SkeletonCard`), `TopBar`, `Breadcrumb`, `PageColumn`, `ThemeMenu`.
- Tooltips: one per element, chosen by what it names. A spell (an ability ID) is an `AbilityName`, with Wowhead's tooltip; a mechanic (an encounter-file ID) gets KhadBot's: the compact ink `MechanicTooltip` on chips, names and lane labels, a card on timeline markers. A spell that belongs to a mechanic stays an `AbilityName` with a mechanic chip beside it. No tooltip holds a link; mechanic icons are plain images, never Wowhead links.
- Colours, fonts and radius come only from the tokens in `styles/globals.css` (`bg-s1`, `text-mut`, `text-q-epic-text`, `bg-q-epic`, `text-cls-druid`, ...). Never write a literal colour in a component. Fight % text uses the `-text` tokens, bars the plain ones.

## Tests

- Vitest for logic and small components: `src/**/*.test.ts(x)` beside the code, jsdom.
- Playwright (`apps/web/e2e/`), with `test` and `expect` from `e2e/support/fixtures.ts`: it aborts every request off the machine (so Wowhead's script and any third-party image are missing, as the rules require the app to handle) and `test.use({ user: "alice" })` signs in as a test user (`alice`, `bob` and `carol`, sessions from `main.py test-session`, made in `e2e/support/global-setup.ts`; the storage-state files in `e2e/.auth/` are gitignored). `expectAccessible(page)` (`e2e/support/axe.ts`) runs axe in light and dark at 1440 and fails on serious or critical violations: every screen calls it.
- Tests that measure latency carry `{ tag: "@budget" }` and assert their budget. `pnpm e2e` (`e2e/run.mjs`) runs everything else on `E2E_WORKERS` parallel workers (default 4, `e2e/support/env.ts`; never Playwright's default, which overloads the one dev server and API) (project `chromium`), then the tagged tests on one worker (project `budgets`), because a budget measured beside parallel tests measures the load. Never loosen a budget to cope with load; tag the test. `expectAccessible` takes a `ready` check that runs after each theme's reload, so axe never scans a screen whose data has not arrived.
- Hosted suite: `mise run test:e2e`, against the dev loop (`mise run dev:all` with WCL replay on in `deploy/dev.env`, then `mise run dev:seed -- --only SYNTH01`). Reports the tests may read are `E2E_REPORTS` in `e2e/support/env.ts`. Global setup marks each of them readable by the test users and not public, so a report a test uses as public (the Raids spec's `QkVa6GHRK8yfrTbw`) must never be in `E2E_REPORTS`. A spec that reads a pull the stack may not have loaded calls `ensurePullLoaded` (`e2e/support/pulls.ts`) in a `beforeAll`, so it does not depend on another spec having opened it first. `docs/hosting/local.md`, "The web app", has the steps.
