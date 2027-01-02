---
name: draft-encounters
description: Draft a new raid's encounter files from WarcraftLogs PTR (or early live) reports and the Dungeon Journal, before guides exist. Dumps the journal from the installed PTR client, lists and ingests the reports (asking before spending WCL points), scaffolds the raid's folder, commit sub-tag and follow-ups file, sends one subagent per boss with the brief in brief.md, checks their drafts, and gathers them into one commit per boss. Use when the user asks to draft, start or set up encounter files for a new raid, or to process a night of PTR logs.
---

# Draft encounter files from PTR logs

The facts this relies on (sources, costs, how PTR data differs from live) are in `docs/encounter/ptr-drafting.md`;
read it first. The goal is a head start on each boss's mechanics, not a finished analysis: every entry is
`verified: false` and the user reviews each boss before it lands.

Hard limits, from the project rules:

- Never invent a spell ID, timing or mechanic. Every ability ID comes from the logs.
- Journal text stays under `KHADBOT_DATA_DIR`, never in git; files describe abilities in their own words.
- Never pass a WCL bot check or CAPTCHA yourself: hand it to the user.
- Never name players from the logs, in files, follow-ups or commit messages.
- Ask before spending WCL points, with an estimate. Commit, push and land only when the user asks.

## 1. Journal

Skip if the installed PTR build's `KHADBOT_DATA_DIR/journal/<build>/index.tsv` already covers the raid. The journal
changes between PTR builds: when `--builds` lists a newer one than the dump, dump it and diff each boss against the build
its file cites (`docs/encounter/ptr-drafting.md`, "The journal", says which older builds can still be read).

    uv run python scripts/data/dump_journal.py --builds
    uv run python scripts/data/dump_journal.py --list-instances
    uv run python scripts/data/dump_journal.py --instance <id> [--instance <id>]

If the PTR build is missing or older than the patch being drafted, tell the user to install or update the PTR in the
Battle.net app, then stop; don't scrape other sites. Check `index.tsv` for a boss filed under another instance.

## 2. Reports

1. Get report codes from the user. Run `scripts/data/list_report_fights.py <codes>` and show, per report, the bosses,
   pulls, kills and the estimate. Point out reports that repeat each other's pulls.
2. Wait for the user's go-ahead on which reports and fights to ingest.
3. Ingest before any encounter file for these IDs exists (every enemy cast is fetched only then). For a new
   difficulty of bosses that already have files, ingest from a scratch worktree without the raid's folder
   (`docs/encounter/ptr-drafting.md`, step 4). Run it in the
   background: `uv run python main.py ingest <code> [--fights ...]`. Report the points it spent.
4. Note per boss: encounter ID as stored, fights, kills, furthest progress, and whether the report flags the boss
   (keep the brief's matching line). Hold any boss whose testing hasn't finished; the user says when.
5. A report uploaded live grows during the night. To follow it, check `list_report_fights.py` about hourly (a
   session cron job), and ingest each boss once it has a kill or a later boss has started. Run
   `ingest <code> --refresh-meta` first: ingest reads the fight list from the cache and doesn't see newer fights.

## 3. Scaffold the raid

Skip for a new difficulty of a drafted raid: its scaffold exists.

Once per raid, before the subagents start, in one worktree per boss off `main` (the `parallel-work` skill):

- the folder `config/encounters/<zone_id>-<zone_slug>/` (zone and slug as WCL names the zone; `config_files/encounter_file.py`),
- a `raid` sub-tag in `scripts/dev/commit_tags.yaml` with that folder as its path, and its row in
  `.claude/rules/git-commits.md`,
- `docs/encounter/follow-ups/<raid>.md` with a raid-wide section (PTR IDs, which reports are stored, the boss flag,
  build and sources, the journal text to delete), and its row in that folder's `README.md`.

Put the same scaffold in every boss's worktree.

## 4. One subagent per boss

Load the `parallel-work` skill, then send each boss's subagent the brief in `brief.md` with its placeholders filled
in. Run them in parallel. Give the first finished draft to later subagents as a read-only example of the raid's
conventions.

## 5. Check each draft

- The file loads; every pull digests with coverage `full` and no `phase_trigger_unmatched`, or the follow-ups say
  why.
- Its failure counts look believable; the subagent's report names the doubtful rules.
- No copied journal text: no sentence of eight or more words from the boss's journal file appears in the repo
  files. No player names: compare against `actors.parquet` names of kind `player`.
- A new ability ID has its icon: rerun `scripts/data/build_art_manifest.py` in the worktree.
- `mise run check` passes in the worktree.

Then report to the user per boss: progress, phases, rules with counts, what was left out, the follow-ups, and what
needs them.

## 6. Gather and land

When the user asks: build one branch with the scaffold in the first boss's commit and one commit per boss after it
(`[raid][<sub-tag>] Add <boss>'s draft encounter file`, or `Add <Difficulty> entries for <boss>` for a new difficulty;
name the boss as its file slug spells it, and keep `file_version` at 1 while the raid is unreleased), merge the
follow-ups sections in boss order, prove every commit (`parallel-work`), then `/land`. Remove the other worktrees
and branches afterwards.

## Later

- New logs for a drafted boss: ingest, rerun the counts, and update its file and follow-ups.
- When the raid goes live: `docs/encounter/ptr-drafting.md`, "When the raid goes live".
- When every boss is drafted: delete `KHADBOT_DATA_DIR/journal/<build>/` and, in `KHADBOT_DATA_DIR/client/<build>/`, the
  `JournalEncounter`, `JournalEncounterSection` and `Spell` tables, and say so.
