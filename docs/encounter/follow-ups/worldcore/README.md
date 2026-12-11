# The Worldcore follow-ups

Open work on The Worldcore's encounter files (`config/encounters/60-the_worldcore_ptr/`), one file per
encounter, named like its encounter file, whose header comment points to it. The rules for items are the same
as for `docs/follow-ups.md` (`.claude/rules/docs.md`).

| File | Covers |
|---|---|
| [53540-azhemoth.md](53540-azhemoth.md) | Azhemoth: Heroic |
| [53541-kethrezar_oblivions_grasp.md](53541-kethrezar_oblivions_grasp.md) | Keth'rezar, Oblivion's Grasp: Heroic |
| [53542-forgewatcher_eccutus.md](53542-forgewatcher_eccutus.md) | Forgewatcher Eccutus: Heroic |
| [53543-vixilath.md](53543-vixilath.md) | Vixilath: Heroic |
| [53545-gemellus_prime.md](53545-gemellus_prime.md) | Gemellus Prime: Heroic |
| [53544-the_oracle.md](53544-the_oracle.md) | The Oracle: Heroic |
| [53546-echo_of_archaedas.md](53546-echo_of_archaedas.md) | Echo of Archaedas: Heroic |
| [53549-noctinaxx.md](53549-noctinaxx.md) | Noctinaxx: Heroic |

## The Worldcore, raid-wide

- **PTR zone and encounter IDs.** The files use what WCL gives the PTR reports: zone 60, "The Worldcore (PTR)",
  and encounter IDs 53540 to 53543. The journal's encounter IDs are 3540 to 3543, likely the live ones. When the raid
  goes live, move the files to the live zone and IDs and update the `worldcore` tag's path in
  `scripts/dev/commit_tags.yaml`.
- **Stored pulls.** The 34 Heroic pulls of `26GPx4n7ChL9K8Tp` are stored under encounter IDs 53540 to 53543, so
  they digest with these files.
- **More stored pulls.** The 42 Heroic pulls of `mzYRfPraFW94Xh2N` are stored under encounter IDs 53544 to 53546
  and 53549.
- **No boss actor on the first report.** `26GPx4n7ChL9K8Tp` marks no actor as a boss, still so when rechecked on
  2026-12-04, so in the first four files `boss_cast`, `boss_aura_applied` and `boss_hp_below` triggers never fire
  and digests have no aggro section. `mzYRfPraFW94Xh2N` flags every boss. Recheck the first four bosses' phases on
  a report that flags them.
- **PTR data.** Every file is drafted from Heroic PTR logs of build 12.2.0 (`26GPx4n7ChL9K8Tp`,
  `mzYRfPraFW94Xh2N`) and the 12.2.0.71269 Dungeon Journal. Recheck every entry against live logs: tuning, timings
  and spell IDs may change before release.
- **Xal'atath has no encounter file.** She (journal encounter 3547) was not tested on the PTR, so no logs exist to
  draft her from. Draft her file from the first logs that include her, live or PTR.
- **Journal text.** The full journal text is kept under `KHADBOT_DATA_DIR/journal/12.2.0.71269/` while the files are
  drafted (`docs/game-art.md`, "Game client data and Blizzard's terms"); delete it once they are.
