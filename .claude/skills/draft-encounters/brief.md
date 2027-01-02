# Brief: draft one boss's encounter file

Fill in every `<...>`, delete the lines in square brackets that don't apply, and send the result as the subagent's
prompt.

---

You are drafting KhadBot's first <difficulty> encounter file for **<boss>** (WCL encounter <encounter id>), boss
<n> of <raid>, a new raid on the patch <patch> PTR. There are no strategy guides yet: you work from the Dungeon
Journal and PTR logs. Do your best, lean on the journal for what the raid never reached, and be honest about what
is guessed. [The raid never killed it (<n> wipes).]

## Where you work
- Worktree: `<worktree path>`, branch `<branch>`. Start every shell command with `cd <worktree path, POSIX> &&` and
  use absolute paths under the worktree for file tools. Do not use EnterWorktree.
- Before the first edit, check that `git rev-parse --show-toplevel` and `git branch --show-current` name that
  worktree and branch; stop if they don't.
- Never write or run git in the main checkout or another worktree, never use `git stash`, and **do not commit**:
  the orchestrator reviews your changes.
- Run `uv sync --extra dev` first. Stop every background job you started before you report.
- The worktree already holds the raid's uncommitted scaffold: the `<sub-tag>` raid sub-tag, the folder
  `config/encounters/<folder>/`, and `docs/encounter/follow-ups/<raid file>` with a raid-wide section. Keep them;
  edit the follow-ups file only to add your own section.

## Data (read-only)
- Logs are ingested in `<data dir>`. Prefix every command that reads data with `KHADBOT_DATA_DIR='<data dir>'`.
  Never ingest, never call WCL, never call a paid model, never browse the web.
- Report `<code>`, <difficulty>, fights <fights> (<n> pulls, <kills>, about <minutes> minutes). The stored pulls
  carry encounter ID <stored id>, so the file is `<stored id>-<slug>.yaml` with zone `<zone>`.
- Read `docs/encounter/ptr-drafting.md`, "How PTR data differs from live". [This report flags the boss, so boss
  triggers, boss health and aggro work.] [This report marks no actor as the boss, so `boss_cast`,
  `boss_aura_applied` and `boss_hp_below` triggers never fire and the digest has no aggro section. Keep the right
  triggers, check them with the boss actor supplied by hand in a script, and note it in follow-ups.] Don't change
  the engine.
- Every enemy cast and enemy buff was fetched, so offline data is complete for any ability you add.
- Dungeon Journal for build <build>: `<journal file>` (section tree, spell IDs, difficulties, icon flags;
  `$s1`-style values are unresolved). Raw tables are in `<data dir>\client\<build>\`.
- **The journal's spell IDs are often not the IDs WCL records.** Match by name and behaviour; every ability ID in
  the file must come from the logs. A journal ability never seen in these pulls gets no entry: list it in
  follow-ups.
- Journal text rule (`docs/game-art.md`, "Game client data and Blizzard's terms"): use the journal to understand
  each ability and its intended response, never copy its text into the repo. Descriptions and comments are your own
  words.
- Never name a player from the logs anywhere in the repo; say "two players", "the tank". Some adds are logged
  under a player's name: never quote an NPC name that looks like a character's.

## Read first
`CLAUDE.md`; `.claude/rules/encounter.md`, `git-commits.md`, `docs.md`; `docs/encounter/ptr-drafting.md`,
`analysis-rules.md`, `failure-rules.md`, `pipeline.md`; the encounter-file, failure-rule, blame, stack/aura and
position rows in `docs/decisions/encounter.md`. Templates: <one or two existing encounter files of the same shape> and their
sections in `docs/encounter/follow-ups/`. [Sibling draft, read-only, for this raid's conventions: <path>.] Read only
what you need; spend your budget on the logs and judgement.

## Steps
1. **Survey.** `uv run python scripts/data/survey_pulls.py <code> <fights>` gives enemy damage, casts, auras on
   players, units with spawn times and lowest health, and deaths; pass one fight for a single pull's timings.
   Compare kills with wipes to see what ends attempts. `uv run python main.py digest <code> <fight> --unregistered`
   lists damage no file registers. Write any further throwaway scripts in your own scratchpad, not the repo.
2. **Write** `config/encounters/<folder>/<stored id>-<slug>.yaml` (slug rule in `config_files/encounter_file.py`), shaped like
   the templates: a header comment (boss, PTR build, report and fights, pull counts, furthest progress, pointer to
   its follow-ups heading, that WCL IDs differ from journal IDs), phases (only those the logs show), mechanics
   (kind, severity, failure rule, blame where one player's mistake costs the raid), damage windows with
   `expected_defensive_cooldowns`, burn windows (a stretch to spend offensive cooldowns in) only where the logs
   show one, and ignored abilities where needed. Look for a burn window where the journal describes (A) a
   prolonged stretch of increased damage taken by the boss, (B) a damage check: damage that must land in time, on
   the boss or on adds, or the boss heals, wipes the raid or casts a devastating mechanic, or (C) a stretch of
   increased damage dealt by the raid. An execute that exists only on kills is not one. Mark it by its aura
   (`aura_ids`) when the aura's apply and remove rows are stored, else by hits or enemy casts already in the file.
   Give each one `stakes` and name the ground in its comment: `critical` if missing it wipes the raid directly, or
   if it is the fight's dedicated burn against an enrage too tight to miss it; `optimal` if the enrage leaves
   room. Check the enrage timer (journal, the longest pulls, the kill's length) before calling one `optimal`
   (`docs/encounter/analysis-rules.md`, "Burn windows"). Use only rule kinds the format supports today. Every
   entry is `verified: false` and lists `difficulties: [<difficulty>]` only. Use the journal's role notes and icon
   flags to decide which mechanics are failures and how severe; where journal and logs disagree, the logs win and
   you add a follow-up. Mythic-only journal abilities get no entry. A value you can't establish is
   `null` with `verified: false`, or left out with a follow-up, never a guess written as fact. Comment your evidence
   (counts over these pulls).
3. **Measure.** Annotate and digest every pull (`digest <code> <fight> --json`). Check each failure rule's count is
   believable: one that fires on almost everyone or never fires is wrong or untestable, so say which. Lift the
   digest's mechanic cap if it hides counts. Coverage should be `full` with no `phase_trigger_unmatched`, or explain
   why not.
4. **Follow-ups.** Add `## <boss> (<stored id>), <Difficulty>` to `docs/encounter/follow-ups/<raid file>` after the
   sections already there: a status line ("first pass from PTR logs and the journal, awaiting review", pulls,
   kills or furthest progress, per-rule failure counts), then one bullet per open question with the numbers you
   measured.
5. **Check.** The file loads and every pull digests with it; `mise run lint:docs` and
   `uv run pytest tests/unit/encounter -n auto --no-cov -q` pass. The orchestrator runs the full gate.

## Report
Furthest progress; phases and their triggers; each mechanic with kind, rule and failure count; damage windows; what
you left out and why (including what the raid never reached); the follow-ups you added; the ID mismatches; anything
you need from the user. Keep it under about 600 words.

[For a new difficulty of a boss that already has a file, add this section and adapt the steps to it:]

## A new difficulty on an existing file
- The file already holds <earlier difficulties> entries from <earlier report and fights>. Those pulls must digest
  exactly as before your change: record their digests first and compare after.
- Extend an entry to `difficulties: [<earlier>, <difficulty>]` only after checking its IDs, triggers and rule on the
  new pulls; give the new difficulty its own entry where the rule or threshold differs (as the Venomous Abyss files
  do), and add entries for its own abilities. Keep `file_version` as it is.
- Diff the boss's journal file between <earlier build> and <newest build> for changed abilities.
- In the follow-ups, rename the boss's heading to list both difficulties and add a part for the new one, with its
  own status line.
- Your report says which earlier entries now cover the new difficulty and whether the earlier digests changed.
