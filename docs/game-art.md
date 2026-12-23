# Game art

Where the dashboard's game images and spell tooltips come from, what each source allows, and what the server does
and doesn't do with them. The decision behind it is in `docs/decisions/game-data.md` (game art); the web rules
(`.claude/rules/web.md`) name the one third-party script the browser loads.

| Image | Source | Where it is drawn |
|---|---|---|
| Spell tooltip and icon | Wowhead's tooltip script, in the browser | Every ability link |
| Cooldown and dispel spell icon | The spell's client icon file, served by the KhadBot API (path in `GET /v1/art/spells`); the spell's initials without one | The timeline's cast and dispel markers (20 px) |
| Mechanic icon | The client icon file of the mechanic's icon ability (`icon_ability_id` on `GET /v1/encounters/{id}/names`), served by the KhadBot API (path in `GET /v1/art/spells`); a plain image, never a Wowhead link; a neutral square without one | Mechanic names, chips, the timeline's mechanic row labels, the mechanic panel |
| Ability icon name | WCL's `ReportAbility.icon` (`GET /v1/reports/{code}/abilities`) | Anywhere that wants an icon without the script |
| Boss portrait | The journal portrait's client file, fetched from wago.tools and served by the KhadBot API (path in `GET /v1/art/encounters`); nothing is drawn until uploaded | Pull heading (96 by 48), search results' encounter rows (48 by 24) |
| Boss thumbnail | The client icon file of the boss's Mythic kill achievement, fetched from wago.tools and served by the KhadBot API (path in `GET /v1/art/encounters`); a neutral square without one | Rail group headers (28 px), the opening-a-pull tile (72 px); the night overview when built |
| Arena background | Rendered from the installed game client, uploaded by `upload_arenas.py` and served by the KhadBot API ([arena backgrounds](arena-backgrounds/README.md)); paths in `GET /v1/art/floors` | The positions replay's backdrop, where the boss has one |
| Floor map, minimap | The floor registry's client tiles stitched by `upload_art.py` and served by the KhadBot API (paths in `GET /v1/art/floors`); the world map where the minimap is blank | The same backdrop, for a boss without one |
| Raid image, class icon | Not drawn; class colours on player names. Blizzard's Game Data API has both (below) | Nowhere |
| Faction mark | Drawn by KhadBot | Guild results |
| Logo | KhadBot's own asset | Header |

Every component that shows an image has a fallback, and the web app passes its tests with every image missing.

## Spell tooltips and icons

Ability names are links to Wowhead, and Wowhead's own script, running in the visitor's browser, adds the tooltip and
icon on hover, as on Warcraft Logs. The KhadBot server fetches and stores nothing from Wowhead.

Source: https://www.wowhead.com/tooltips, which documents including the script and linking to Wowhead pages (links
"will now sport a tooltip and an icon") and names Warcraft Logs and Raider.IO among the sites that do so. It
documents no data endpoint, no server-side use and no rate limit.

### Embed config

Before any link renders, in the page head:

```html
<script>const whTooltips = {colorLinks: true, iconizeLinks: true, renameLinks: false, iconSize: 'small'};</script>
<script src="https://wow.zamimg.com/js/tooltips.js"></script>
```

- `colorLinks` colours a link by quality; `iconizeLinks` adds the spell icon.
- `renameLinks` replaces the link text with Wowhead's name. It stays off: the dashboard shows its own ability names.
  `data-wh-rename-link="true"` renames one link.
- `iconSize` is `tiny` (the default), `small`, `medium` or `large`; `data-wh-icon-size` overrides it per link.
- The script also reads the same object under the name `wowhead_tooltips` (from its code).

### Links

- An ability name is `<a href="https://www.wowhead.com/spell=<spellId>">`, opened in a new tab with
  `rel="noopener"`. The spell ID is the game ID in WCL events and in `GET /v1/reports/{code}/abilities`.
- `www` is the live game. Other versions use another domain (`ptr`, `classic`, a locale), set with
  `data-wowhead="domain=<d>"`; the dashboard doesn't need one.
- A link that must not go to Wowhead can still get a tooltip: `<a href="#" data-wowhead="spell=<id>">`.

### Client-rendered pages

The script scans for links when it loads. The dashboard renders after load, so it asks the script to scan again after
each render with `WH.Tooltips.refreshLinks(element)`. That function is in the script's code (`tooltips.js`), not on
the tooltips page, so the web app keeps the call in one component. In a browser on the dev loop, a spell link added
after load and passed to it gets its icon and, on hover, its tooltip.

### Content-Security-Policy

The hosts the script talks to, read from `tooltips.js`:

- `script-src https://wow.zamimg.com`: the script itself.
- `connect-src https://nether.wowhead.com`: tooltip data, `GET /tooltip/spell/<id>?dataEnv=1&locale=0` (CORS `*`),
  and spell scaling data, `GET /data/spell-scaling&dataEnv=1&json`.
- `img-src https://wow.zamimg.com`: icons, `/images/wow/icons/<size>/<name>.jpg` (`tiny` is a gif).
- `style-src https://wow.zamimg.com`: it adds `/css/universal.css`. The script also sets inline styles (icons are
  background images) and inserts style rules, so `style-src` needs `'unsafe-inline'` or a nonce.

Other hosts in the script (`use.typekit.net` fonts) serve Diablo titles only; WoW tooltips need no `font-src`
addition. These come from the script's code, not documentation, so Wowhead may change them; a browser showing a
tooltip on the dev loop requested nothing from any other host. Every other game image
comes from the KhadBot API's origin ([Serving them](#serving-them)), so it adds no host. The web app declares no
Content-Security-Policy yet; these hosts wait for the deploy pipeline (`docs/follow-ups.md`, "Not deployed").

### Privacy and terms

- The tooltip request goes from the visitor's browser to Wowhead, so the visitor's IP address and the spell ID reach
  Wowhead; the dashboard's privacy notice must say so.
- Wowhead's site terms (https://corp.fanbyte.com/legal/terms) grant a personal, non-commercial licence and bar
  downloading its content with any tool other than a general-purpose browser or Wowhead's own, and mirroring the
  service. That is why the server fetches and caches nothing and the script runs in the browser, the way Wowhead
  documents. Questions go to feedback@wowhead.com, the address the tooltips page gives.

## WCL ability icons

`ReportAbility.icon` (https://www.warcraftlogs.com/v2-api-docs/warcraft/reportability.doc.html: "An icon to use for
the ability", `String`). The report metadata query asks for it (`masterData.abilities.icon`, `docs/wcl/report-data.md`)
and `GET /v1/reports/{code}/abilities` serves it, lowercased and without a file extension, beside each ability's game
ID and name. The recorded fixtures' metadata predates the field, so it is null for them. While Wowhead's script draws
the icons nothing in the dashboard needs it; it is there for a place that wants an icon name without the script.

## Boss portraits: the game client's journal art

The Dungeon Journal's boss button images, the portraits the design canvas draws. No API serves them: the Game Data
API has no journal-encounter media, and a forum reply in 2021 said an image missing from the media endpoints "is not
provided by the API" (https://us.forums.blizzard.com/en/blizzard/t/journal-encounter-media/16364).

### Getting them

Each boss's portrait is a client file the [art manifest](#the-art-manifest-wagotools-client-files) names by file ID,
fetched from wago.tools with every other image KhadBot stores: 128×64 BLP2, RGBA with a transparent background, the
only size. A boss whose journal encounter has no portrait file in any build uses the fallback.

Never extract client files with a third-party tool such as a CASC reader; see
[Game client data and Blizzard's terms](#game-client-data-and-blizzards-terms).

The converted portraits are pixel-identical to the same files from the client's own export
(`exportInterfaceFiles art`, client 12.1.5.70783), all ten Venomous Abyss bosses compared (RGBA, Pillow), and the
design canvas's portraits match the export within 7/255 per channel (BLP decoding).

### The registry and the upload

`config/registries/boss_art.yaml` holds every raid boss's art references by WCL encounter ID: the journal encounter
ID, the Mythic kill achievement ID and `verified`, true once a person confirmed the entry (the file's header says what
each field covers). `khadbot.api.boss_art.load_boss_art` loads it and fails at load on a malformed file. The manifest
turns those IDs into client file IDs, so no file is matched by name.

`uv run python scripts/data/upload_art.py` uploads every file the manifest names, portraits, achievement icons and
spell icons alike:

1. It fetches each file from wago.tools (`GET /api/casc/<fdid>`), four at a time, retrying 429, 5xx and network
   errors with backoff. Downloads are cached under `KHADBOT_DATA_DIR/wago/files/<fdid>.blp` and reused.
2. It converts each to an RGBA PNG (Pillow, in the `dev` group) and writes it to the blob store as
   `art/files/<fdid>.png`: the local data directory, or the bucket with `KHADBOT_STORAGE=s3`. A PNG whose bytes match
   the stored object is left alone.
3. Last, it writes `art/index.json` for every manifest file now stored, so a run cut short never indexes a file that
   isn't there.

A file that fails is reported and the run goes on, exiting 1 (2 when the manifest or Pillow can't be loaded). A
failed file an earlier run stored stays indexed; the summary ends with a `PARTIAL UPLOAD` line naming every manifest
file the index lacks, which the dashboard draws as fallbacks until a rerun uploads it. Stored files the manifest no
longer names are listed, never deleted. `--dry-run` fetches and converts but writes nothing to the store. Records cleanup
(`jobs/retention.py`) lists only `records/`, and the bucket lifecycle rules cover only `raw/` and `annotated/`, so
nothing removes `art/`.

A first run of the manifest built from build 12.1.7.71401 (464 files: 10 portraits, 10 achievement icons, 444 spell
icons) took about 5 minutes and stored 2.6 MB of PNGs; a rerun with the cache filled fetched nothing and took
about 4 seconds (`upload_art.py`'s summary line, on the maintainer's machine).

### Uploading to the dev loop's bucket

The dev loop's API reads art from the SeaweedFS bucket that `deploy/dev.env` names, not from `KHADBOT_DATA_DIR`, so a
plain run, which uses `.env`'s store (the local data directory unless `KHADBOT_STORAGE=s3`), leaves the dashboard
drawing fallbacks. With the bucket up (`mise run dev:all` or `dev:infra`), run it with the dev loop's settings:

    uv run --env-file deploy/dev.env python scripts/data/upload_art.py

`uv` sets dev.env's values first and the script's `load_dotenv` never overrides a set variable, so dev.env wins over
`.env`. The download cache is shared, so after any earlier run nothing is fetched from wago.tools. The local stack
(`stack:up`) uses the same bucket volume. `mise run stack:reset` deletes the bucket, art included, so upload again
after a reset.

### Uploading to a hosted bucket

Run the script from a checkout with that environment's storage settings (`docs/hosting/configuration.md`):
`KHADBOT_STORAGE=s3`, `KHADBOT_S3_BUCKET`, `KHADBOT_S3_ENDPOINT` (R2's `https://<account-id>.r2.cloudflarestorage.com`),
`KHADBOT_S3_REGION=auto`, and the same `KHADBOT_S3_PREFIX` as the API, since the store puts every key under it. The
credentials are an R2 API token with write access to the bucket, as `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`.

1. Regenerate the manifest first if bosses, cooldowns or mechanics were added (see "Building and regenerating").
2. `--dry-run` reports what would be written without touching the bucket; then run it for real. The download cache
   is shared with local runs, so a second environment fetches nothing from wago.tools.
3. The API rereads `art/index.json` every five minutes, so uploads appear without a restart.
4. `GET /v1/art/encounters` on that environment shows a `portrait_url` and a `thumbnail_url` for every boss.

### Serving them

Every stored image (portraits, boss thumbnails, spell icons) is a client file named by the
[art manifest](#the-art-manifest-wagotools-client-files), converted to PNG and stored as `art/files/<fdid>.png`, with
the upload index `art/index.json` (file ID to the first 16 hex digits of the PNG's SHA-256) written after the PNGs
(`khadbot.api.art_files`). The hosted bucket is private (it also holds raw WCL pages), so three public routes in
`api/art.py` serve them, always mounted, with no capability flag:

- `GET /v1/art/encounters`: one entry per boss art registry entry, in registry order, `verified` or not:
  `encounter_id`, `name`, `portrait_url` (the manifest's `portraits` file for its `journal_encounter_id`) and
  `thumbnail_url` (the `achievements` file for its `kill_achievement_id`), and one `attribution` line.
- `GET /v1/art/spells`: every manifest spell (cooldown files' spells, dispel spells and encounter mechanics' icon
  abilities, boss spells included) by spell ID, with the `attribution` line.
- `GET /v1/art/files/<fdid>.png`: the stored PNG with `Cache-Control: public, max-age=31536000, immutable`. A name
  that is not digits and `.png`, a file ID the manifest doesn't name, or one not in the blob store is 404
  `art_not_found`, so no visitor can read another blob.

Each listed URL is a path on the API's own origin, `/v1/art/files/<fdid>.png?v=<hash>`, null (or, for spells, left
out) until its file is in the index; the hash comes from the index, so a changed image changes the URL. The routes
read the index at most every five minutes and never hash PNGs themselves, so an upload shows without a restart. A
missing or malformed index means nothing is stored, with one warning in the log. An index that lacks some manifest
files (a partial upload) logs one warning with how many are missing and their file IDs (the first 20, then how many
more); a re-read of the same index stays quiet, and a changed index that still lacks files warns again. Listings are
cacheable for an hour.
The attribution reads: "Game art is the property of Blizzard Entertainment, Inc. KhadBot is not affiliated with or
endorsed by Blizzard Entertainment."

The web app reads each listing once per session and prefixes the API base to every path
(`components/shared/boss-art.tsx`: `useBossArt` by `encounter_id`, `useSpellIconUrls` by spell ID). Every image falls
back on a missing URL or a load error: a neutral square for a thumbnail or a mechanic icon, nothing for a portrait, the
spell's initials for a cast or dispel marker. Images have `alt=""` because a name is always beside them. The `attribution`
line is shown at the foot of each screen that draws art (the Raids page, the pull page and the opening-a-pull screen),
once a listing it reads holds any art; the pull page counts spell icons too.

Size: 7 to 12 KB a portrait, 3 to 8 KB an icon, 2.6 MB for the whole manifest (`upload_art.py`, above), inside
R2's free storage, and browsers cache each image, so the cost is nil at this scale
(https://developers.cloudflare.com/r2/pricing/, as of 2026-11). A public bucket would need a custom domain on
Cloudflare (`r2.dev` is rate-limited and not for production,
https://developers.cloudflare.com/r2/buckets/public-buckets/); the route can return such a URL later instead.

### Terms

No Blizzard policy grants showing client art on a website: the EULA keeps the artwork Blizzard's, and the trademark
guidelines (https://www.blizzard.com/legal/38fd0408-8431-469a-99bc-2cd9eb9462c8) cover marks, not art. Warcraft
Logs, Wowhead, Raider.IO and warcraft.wiki.gg show the same images. KhadBot shows them on these terms of its own:

- Free and non-commercial; never part of a paid feature.
- Served by KhadBot, never hotlinked from Wowhead's or Warcraft Logs' copies (Wowhead's terms bar
  mirroring, and the 2021 forum reply calls using Wowhead's CDN unauthorised).
- Kept out of this repository. Finished arena backgrounds, which no script can fetch again, are versioned in a private
  one ([arena backgrounds](arena-backgrounds/README.md)).
- Pages that show them name Blizzard as the source, and they come down if Blizzard asks.

## Raid and class images: Blizzard's Game Data API

No art uses it now: the art routes serve the manifest's client files instead, which also cover boss spells and
portraits the API lacks. `khadbot.blizzard.BlizzardClient` (an achievement's and a spell's `icon` asset) is kept for
what only the API offers, raid tiles and class and spec icons (`docs/follow-ups.md` asks whether to keep it). The facts
marked "probed" come from live calls against namespace `static-12.1.5_70077-us`.

Sources: the endpoint list at https://develop.battle.net/documentation/world-of-warcraft/game-data-apis, the guides
at https://community.developer.battle.net/documentation/guides/getting-started and
https://community.developer.battle.net/documentation/world-of-warcraft/guides/namespaces, and the API terms at
https://www.blizzard.com/en-us/legal/a2989b50-5f16-43b1-abec-2ae17cc09dd6/blizzard-developer-api-terms-of-use.

### Access

- Hosts: `{region}.api.blizzard.com` for `us`, `eu`, `kr` and `tw`; `gateway.battlenet.com.cn` for China.
- Every WoW request carries a namespace, as `?namespace=` or the `Battlenet-Namespace` header. Static game data
  (journal, media, spells, achievements, classes) is `static-{region}`.
- Auth is the OAuth client credentials flow (`POST https://oauth.battle.net/token`,
  `grant_type=client_credentials`), which gives a bearer token for these public endpoints.
- **The client is the maintainer's:** a Battle.net account with an authenticator, the API terms accepted, and a
  client registered in the developer portal. Its ID and secret are the settings `BLIZZARD_CLIENT_ID` and
  `BLIZZARD_CLIENT_SECRET` (and `BLIZZARD_REGION`, default `us`), optional and read by nothing the API serves now.
  With either empty there is no client, never an error at start. A token lasts 24 hours (probed).
- Limits: 36,000 requests an hour per client and 100 a second. Over the hourly quota service slows; over the
  per-second limit the API answers 429 until the next second.

### Terms

- Allowed: use the key in a registered application, and distribute the Data to end users for their personal use
  through it.
- **At most 30 days.** Nothing obtained through the APIs may be kept longer than 30 days.
- **No premium features.** Applications may not offer paid versions or charge for features that use the API, so
  anything that shows Blizzard Data stays outside any future paid tier.
- Name Blizzard as the source of the Data, without implying endorsement; no Blizzard trademark in the application's
  title or URL; post a privacy policy; no marketing or advertising use; don't sell or transfer the Data; content
  suits a "T for Teen" audience.
- Scraping Blizzard sites is barred except through the APIs, so the API is how media URLs are learned. The terms say
  nothing specific about hotlinking the image URLs it returns, and Blizzard may change or revoke access at any time.

### Endpoints

| Image | Endpoint (namespace `static-{region}`) | Notes |
|---|---|---|
| Achievement icon | `GET /data/wow/media/achievement/{achievementId}` | `icon` asset, 56×56 JPG, `/us/icons/56/<fileId>.jpg`, the only size (probed) |
| Raid image | `GET /data/wow/media/journal-instance/{journalInstanceId}` | `tile` asset, `/us/zones/<raid-slug>-small.jpg` (probed) |
| Class icon | `GET /data/wow/media/playable-class/{playableClassId}`; specs: `GET /data/wow/media/playable-specialization/{specId}` | Class IDs from `GET /data/wow/playable-class/index`; about 13 calls |
| Boss render | `GET /data/wow/journal-encounter/{id}` lists `creatures`, each with `creature_display.id`; `GET /data/wow/media/creature-display/{id}` gives a `zoom` render | 600×600 JPG of the whole model, small, on flat dark grey (probed). Not the journal portrait; unused |
| Spell icon | `GET /data/wow/media/spell/{spellId}` | `icon` asset, 56×56 JPG, `/us/icons/56/<fileId>.jpg`, the only size. Player spells only: every encounter file's icon and damage-window ability answers 404, and so does `GET /data/wow/spell/{id}` (probed, 215 mechanic and 11 window IDs) |

- **Encounter mapping.** A journal encounter ID is not WCL's encounter ID. WCL's `Encounter` type has `journalID`
  (`docs/wcl/search.md`, "Fields"), which gives the mapping; it goes into the boss art registry, `null` with
  `verified: false` when unknown. `GET /data/wow/journal-instance/index` lists the raids, and
  `GET /data/wow/journal-instance/{id}` lists each raid's encounters (probed). A raid may be split across several
  journal instances.
- **Achievement mapping.** Nothing links an encounter to its achievement: the achievement's `criteria` carry only a
  description. `GET /data/wow/achievement-category/index` names one "<expansion> Raid" category per expansion, and that
  category lists a `Mythic: <journal encounter name>` achievement for each boss (probed), so a script proposes each ID
  by name and a person confirms it into the boss art registry.
- **Media URLs.** The media endpoints return URLs on `render.worldofwarcraft.com`, which need no credential (probed).

### Without them

- Boss portraits and raid images: nothing in their place.
- Class icons: class colours on player names (`GET /v1/reports/{code}/players`).

## The art manifest: wago.tools client files

`config/registries/art_files.yaml` maps every ID KhadBot draws art for to the game client file (FileDataID) holding
the image: journal encounter ID to portrait, achievement ID to icon (the boss thumbnails), spell ID to icon. A null is
an ID no build has a file for. It holds IDs only; the images never go in git. `khadbot.api.art_files.load_art_files`
loads it and fails at load on a malformed file; the same module defines the blob keys converted files go under
(`art/files/<fdid>.png`) and the index of uploaded files (`art/index.json`).

The same script writes the floor registry, `config/registries/floors.yaml`: for each floor (`UiMap`) of the raids with
encounter files, its world bounds, the 12 file IDs of its world map art and the file IDs of the minimap textures under
the bounds ([wcl/positions.md](wcl/positions.md), "Map coordinates and floor art"). `khadbot.api.floors.load_floors`
loads it, the API app loads it at startup, and a floor without bounds or a minimap tile outside them fails the load.
Floors are found by the raid's name; Nymrissa Wavecaller's floor, "The Tidebound Grotto" (`UiMap` 2632), has another
name and is listed by ID in the script. `upload_art.py` stitches the floors' images ([Floor art](wcl/positions.md#floor-art)).

### Source

wago.tools publishes the client's tables and files and documents its API at https://wago.tools/apis:

- `GET /db2/<Table>/csv?build=<build>`: a table as CSV; `GET /api/builds` lists each product's builds (`wow` is
  live, `wowxptr` the PTR). `scripts/data/wago.py` reads them for the data scripts.
- `GET /api/casc/<fdid>`: a client file by FileDataID, as raw bytes (BLP2 for images); `GET /api/info/<fdid>` gives
  its `filename`.

Which columns give the file, from the tables of build 12.1.7.71401:

| Section | Table and column | Row |
|---|---|---|
| `portraits` | `JournalEncounterCreature.FileDataID` | The encounter's one row with a non-zero file (`OrderIndex` 0); for every Venomous Abyss boss it is that boss's `UI-EJ-BOSS-*` journal portrait |
| `achievements` | `Achievement.IconFileID` | The achievement's row |
| `spells` | `SpellMisc.SpellIconFileDataID` | The row with `DifficultyID` 0, else the lowest `DifficultyID` |

Measured on that build (`build_art_manifest.py`'s cached tables, and `/api/casc` headers of six files):

- A spell has one to seven `SpellMisc` rows, one per difficulty. 24 spells' rows disagree on the icon, none of them
  one KhadBot draws; every spell in the manifest has a `DifficultyID` 0 row, and its rows agree, in this build and
  PTR build 12.2.0.71371, so the row choice doesn't matter yet.
- Spell and achievement icons are 64×64 BLP2 files under `interface/icons/` (about 3 to 7 KB); achievement icon IDs
  come back from `/api/casc` like any other file. Portraits are 128×64 under `interface/encounterjournal/`.

### Building and regenerating

`uv run python scripts/data/build_art_manifest.py` rewrites the manifest. It looks up a fixed set of IDs, so no
visitor can drive a lookup: every `journal_encounter_id` and `kill_achievement_id` in the boss art registry, every
cooldown file's `spell_id`, every spell in `config/registries/dispel_spells.yaml` and every encounter file mechanic's
icon ability. Each is looked up in the newest live
build, then in the newest PTR build for what live lacks (PTR-only raids' abilities); `--live-build` and `--ptr-build`
pin them, and the header records both. Tables are cached under `KHADBOT_DATA_DIR/wago/<build>/`. Output is sorted, so
a rerun on the same builds changes nothing. Rerun it after adding a boss, a cooldown, a dispel spell or a mechanic:
`tests/unit/api/test_art_files.py` fails while the manifest lacks an ID and names the command.

### Terms

wago.tools has no terms of its own. The wago.io terms (https://wago.io/terms-of-service, last updated March 16th,
2021) restrict republishing wago's own copyrighted material and allow personal non-commercial use; they say nothing
on API use or game files. The files are Blizzard's art (DATA-8, DATA-9), and they are shown on the terms in
[Boss portraits](#terms): free, credited, out of git, taken down on request.

## Faction mark

No API offers a faction emblem: the guild crest endpoints (`/data/wow/media/guild-crest/border/{id}`,
`/emblem/{id}`) are one guild's customisable crest parts, and `playable-race` names a faction without media. The
dashboard draws its own neutral mark for Alliance and Horde (a coloured shield, or the word), using no Blizzard asset.

## Game client data and Blizzard's terms

What KhadBot may take from the game client, for art and for game data (journal entries, spell IDs). Sources: the
Blizzard End User License Agreement, last revised March 21, 2024
(https://www.blizzard.com/en-us/legal/fba4d00f-c7e4-4883-b8b9-1b4500a402ea/blizzard-end-user-license-agreement,
read 2026-12-03), and the UI Add-On Development Policy
(https://us.forums.blizzard.com/en/wow/t/ui-add-on-development-policy/24534).

| EULA clause | Says |
|---|---|
| 1.C.1 Derivative Works | No copying, reverse engineering, disassembling, decompiling or derivative works of the Platform |
| 1.C.6 Data Mining | No "unauthorized process or software" that reads or mines information the Platform generates or stores; Blizzard may allow certain third-party user interfaces |
| 1.C.9 Unauthorized Connections | No connection to the Platform through third-party programs or tools Blizzard has not authorised |
| 1.B | The licence is for personal, non-commercial entertainment |
| 2 (Blizzard's Ownership) | Blizzard owns the artwork, names, "all data and communications generated by" the Platform and its works of authorship; no work based on the Platform except as the EULA or Blizzard's Fan Policies allow |

Section 1.C binds the licensee's own conduct ("you agree that you will not"). It says nothing about a third party
publishing data derived from the client; section 2 still makes that data Blizzard's.

**Extraction from the maintainer's own install** with community tools (wow.export, CASC readers, DB2 dumpers) is
allowed (DATA-8): it reads files the client stores, as Wowhead, Warcraft Logs, SimulationCraft, add-ons and
machinima do, and the risk 1.C.1 and 1.C.6 put on the Battle.net licence is accepted. Memory readers and
modified clients stay out. Exports live under `KHADBOT_DATA_DIR`, never in git, and images extracted this way keep
the terms in [Boss portraits](#terms). Blizzard's own routes stay open too: the client's `exportInterfaceFiles`
console command and in-game add-ons (free, with visible code, under the add-on policy).

**Published data derived from the client** (SimulationCraft's generated tables, Wowhead, wago.tools) may be read
for facts: spell and NPC IDs, journal section structure, difficulty and role flags. The data stays Blizzard's under
section 2, which is the footing SimulationCraft data and Wowhead already have here. Entries taken from it carry `verified: false` until WCL logs
confirm them and the logs stay the authority. Full journal text may be kept while a raid's encounter files are
drafted, so a paraphrase doesn't change a mechanic's meaning: it lives only under `KHADBOT_DATA_DIR/journal/`
(gitignored), never in git, encounter files or fixtures, which quote or summarise it in a line at most, and it is
deleted once the raid's files are drafted. Images, wago.tools' client files among them
([the art manifest](#the-art-manifest-wagotools-client-files)), keep the terms in [Boss portraits](#terms) above. Each site's own terms still apply to how it is read.

## Open questions

- `WH.Tooltips.refreshLinks` and the Content-Security-Policy hosts and inline-style allowance are read from the
  script's code; confirm them in a browser when the web app builds ability links (`docs/follow-ups.md`).
- WCL's `ReportAbility.icon` value is not in any recording; look at it on the first live report.
