# Noctinaxx (53549), Heroic

`config/encounters/60-the_worldcore_ptr/53549-noctinaxx.yaml`: first pass from PTR logs and the journal, awaiting
review; 2 Heroic pulls of `mzYRfPraFW94Xh2N` (fights 43 and 44, 10 players; a wipe at 162 s with Noctinaxx at 55.9%,
kill 44 at 368 s). Both pulls have coverage `full` and no `phase_trigger_unmatched`. Failures (wipe, kill): Azerite
Shards 1, 2; Shatterfall 1, 3; Sonic Blast 0, 0. Two pulls are too few to judge any count.

- **Another instance in the journal.** The journal files Noctinaxx under its own instance (journal instance 1328,
  "the Gearhold" in its lore, order 1), not The Worldcore (1327), but WCL puts these fights in zone 60, "The
  Worldcore (PTR)", so the file sits in the Worldcore folder. Recheck the zone and folder when the raid goes live.
- **Boss flag holds here.** This report marks Noctinaxx (NPC 265255) `subType: "Boss"`: the digest reads boss
  health (55.9% on the wipe) and has an AGGRO section. The file has one phase from the pull, so no trigger depends
  on it. Enemy buffs are present: Azerite Resonance (1298667) on the boss is the only one in these pulls.
- **Divebomb has no failure rule.** The impact (about 7.1M before mitigation) is split between the players and
  crystals it hits. Soakers per Divebomb: 6, 7, 3 on the wipe and 9, 10, 7, 4, 6, 6 on the kill; only the 3-player
  soak killed (2.37M each, 2 killing blows), after the first Screech had already killed half the group. A
  `soak_count_lt` line, likely raid-size dependent, needs more pulls.
- **Azerite Shards blame.** One failure per Screech that leaves crystals standing, charged to no one. Crystal
  deaths (NPC 265256, from the Threat data) show how many were left: 5 at 120 s on the wipe; 0, 4 and 7 on the
  kill. Brittle (1294390) on the crystals is an enemy debuff and isn't fetched, so whether Divebomb and Sonic Blast
  made them breakable can't be checked, nor who failed to kill them.
- **Shatterfall** counts every player hit; one of the kill's 3 is a tank hit logged at 0 damage. Check whether
  crystals fall on marked spots or under players before keeping `hits_per_cluster_gt: 0`.
- **Falling Fragments** (1323564) lands on 3 players 0.55 s after each Sonic Blast and ends 0.2 s after the next
  Divebomb, whether or not the carrier soaked it. What the carriers should do is unknown; no rule.
- **Damage windows.** `expected_defensive_cooldowns: 1` on Resonating Screech and Echo Assault is a guess. Echo
  Assault's two waves (6 s apart) form one occurrence; it was uncovered on the wipe and covered three times on the
  kill.
- **Unseen in the logs**: Malignant Echo (1323668, Heroic; its explosion 1302891) never hit anyone, though the report
  lists a Malignant Echo NPC (268245).
- **Azerite Surge burn window.** `azerite_surge` follows the stacking buff from destroyed crystals (1323836, a
  debuff on players, up to 10 stacks): five stretches on the kill, two on the wipe. Whether the plan spends
  offensives on the crystals (for stacks, and to stop the Shards) or on Noctinaxx while the stacks last needs a
  guide, as does the enrage that would decide its `optimal` stakes. Two pulls only.
- **Mythic-only, no entry**: Living Crystal, its Purified Resonance (1312129) and Fixate (1325410).
- **ID mismatches** with the journal: Shatterfall cast 1300047 and impact 1295052 (journal 1294387), Divebomb cast
  1297078 and impact 1297084 (journal 1297079), Echo Assault cast 1302849 and hits 1294410 (journal 1302850), Sonic
  Blast hit 1323466 (journal 1323462 is the cast), Falling Fragments 1323564 (journal 1323566), Azerite Shards ticks
  1294386 and Resonance ticks 1298666.
