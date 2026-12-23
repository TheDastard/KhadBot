# The Worldcore follow-ups

Open work on The Worldcore's encounter files (`config/encounters/60-the_worldcore_ptr/`), one file per
encounter, named like its encounter file, whose header comment points to it. The rules for items are the same
as for `docs/follow-ups.md` (`.claude/rules/docs.md`).

| File | Covers |
|---|---|
| [53540-azhemoth.md](53540-azhemoth.md) | Azhemoth: Heroic, Mythic |
| [53541-kethrezar_oblivions_grasp.md](53541-kethrezar_oblivions_grasp.md) | Keth'rezar, Oblivion's Grasp: Heroic, Mythic |
| [53542-forgewatcher_eccutus.md](53542-forgewatcher_eccutus.md) | Forgewatcher Eccutus: Heroic, Mythic |
| [53543-vixilath.md](53543-vixilath.md) | Vixilath: Heroic, Mythic |
| [53545-gemellus_prime.md](53545-gemellus_prime.md) | Gemellus Prime: Heroic, Mythic |
| [53544-the_oracle.md](53544-the_oracle.md) | The Oracle: Heroic, Mythic |
| [53546-echo_of_archaedas.md](53546-echo_of_archaedas.md) | Echo of Archaedas: Heroic, Mythic |
| [53549-noctinaxx.md](53549-noctinaxx.md) | Noctinaxx: Heroic |

## The Worldcore, raid-wide

- **PTR zone and encounter IDs.** The files use what WCL gives the PTR reports: zone 60, "The Worldcore (PTR)",
  and encounter IDs 53540 to 53543. The journal's encounter IDs are 3540 to 3543, likely the live ones. When the raid
  goes live, move the files to the live zone and IDs and update the `worldcore` tag's path in
  `scripts/dev/commit_tags.yaml`. Rename the arena backgrounds (`config/arenas/60-midnight_season_3/` and their images
  in `KhadBot-Art`) to match, and render them again from the live client.
- **Stored pulls.** The 34 Heroic pulls of `26GPx4n7ChL9K8Tp` are stored under encounter IDs 53540 to 53543, so
  they digest with these files.
- **More stored pulls.** The 42 Heroic pulls of `mzYRfPraFW94Xh2N` are stored under encounter IDs 53544 to 53546
  and 53549.
- **Mythic pulls.** The 49 Mythic pulls of `AycmtXxBFHk8V1Gz` (20 players) are stored under encounter IDs 53540 to
  53543, and the 45 of `1Pagt467ZL9Hjh8w` under 53544 to 53546, both with every enemy cast and buff fetched.
  Noctinaxx has not been tested on Mythic.
- **No boss actor on the first report.** `26GPx4n7ChL9K8Tp` marks no actor as a boss, so on its Heroic pulls
  `boss_cast`, `boss_aura_applied` and `boss_hp_below` triggers never fire and digests have no aggro section.
  `mzYRfPraFW94Xh2N`, `AycmtXxBFHk8V1Gz` and `1Pagt467ZL9Hjh8w` flag every boss; the first four files' phase
  triggers fire as intended on the Mythic pulls.
- **No enemy Buffs on the first report.** `26GPx4n7ChL9K8Tp` was fetched before the enemy Buffs request existed,
  so its Heroic pulls hold no buff on any NPC (no Protocol: Forge Order 1321646 on Eccutus, for one). Burn windows
  marked by `aura_ids` on an NPC's buff find nothing there until the report is refetched.
- **PTR data.** Every file is drafted from PTR logs of build 12.2.0: Heroic from `26GPx4n7ChL9K8Tp` and
  `mzYRfPraFW94Xh2N` with the 12.2.0.71269 Dungeon Journal, Mythic from `AycmtXxBFHk8V1Gz` and `1Pagt467ZL9Hjh8w` with
  the 12.2.0.71371 journal. Recheck every entry against live logs: tuning, timings and spell IDs may change before release.
- **Heroic entries against the newer journal.** The Heroic entries were drafted from the 12.2.0.71269 journal, and
  12.2.0.71371 drops at least one aura they use (Echo of Archaedas' Fractured Will). Recheck each boss's Heroic
  auras against the newer build or the next Heroic logs.
- **Digest mechanic cap.** A digest lists at most 8 mechanics a pull, and Mythic pulls reach up to 13 active ones
  (Gemellus Prime), so failure counts on Mythic need the cap lifted.
- **Xal'atath has no encounter file.** She (journal encounter 3547) was not tested on the PTR, so no logs exist to
  draft her from. Draft her file from the first logs that include her, live or PTR.
- **Xal'atath's background is unchecked and has one form.** It was rendered without a pull: check its floor (2711),
  bounds and positions against the first one recorded. Her platform breaks in the last phase; the broken platform's
  models haven't been found in the client. Once her encounter file has phase IDs, give that form its own file with
  `phases`.
- **Journal text.** The full journal text is kept under `KHADBOT_DATA_DIR/journal/12.2.0.71269/` and
  `.../12.2.0.71371/` while the files are drafted (`docs/game-art.md`, "Game client data and Blizzard's terms");
  delete it once they are.
