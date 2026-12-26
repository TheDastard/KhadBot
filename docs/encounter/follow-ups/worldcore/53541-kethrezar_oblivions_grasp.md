# Keth'rezar, Oblivion's Grasp (53541), Heroic, Mythic

`config/encounters/60-the_worldcore_ptr/53541-kethrezar_oblivions_grasp.yaml`: first pass from PTR logs and the journal,
awaiting review; 9 Heroic pulls (`26GPx4n7ChL9K8Tp` 14-22, kill 22). Every pull has coverage `full` and no
`phase_trigger_unmatched`. Failures over the 9 pulls (kill in brackets): Consuming Horror 482 (91), Abyssal Crush 205
(14), Phantasmal Oblivion 65 (8), Abyssal Assault eruptions 42 (9), Phantasmal Wrath 32 (4), Abyssal Domain 13 (0),
Unchecked Rage 3 (0), Unchecked Anger 2 (0).

- **Stage two is never detected on Heroic.** The report flags no boss, so the trigger (first Oblivion's End) never
  fires; with actor 114 as the boss it starts `p2` at 228.6, 243.9 and 251.3 s (pulls 19, 21, 22), 12.5 s after the
  first stage-two tick (1320575). Mythic uses the boss's stage-two aura (1321499), which this report doesn't log
  (no enemy buffs); move Heroic to it once a Heroic report does.
- **Consuming Horror fires on almost everyone**: 91 applications on the kill, on 21 of 22 players. Pools last 10
  minutes on Heroic and fill the arena (applications per 20 s rise from 1 to 14 over the kill), so late touches
  may be forced. Decide whether to keep `aura_applied`, limit it to early in the fight, or drop the rule.
- **Writhing Madness reaching the boss** is unexpressed: 23 applications to 6-19 players at once (5, 4, 2, 3, 4,
  0, 4, 1, 0 per pull, none on the kill). It needs a rule counting one aura applied to many players at once.
- **Abyssal Domain soak threshold** (fewer than 8) is a guess: slams with 7 or fewer soakers killed someone 10 times
  in 13, with 8 or more 4 times in 28; the kill had 9-11. A soaker still Void-Tempered takes more damage (10 of 317
  hits); a second rule (`hit_while_aura`) can't sit on the same mechanic.
- **Abyssal Crush on other players**: `hits_on_non_target` charges anyone hit other than the domain's tank. Falling
  from 41 failures on pull 14 to 14 on the kill suggests it is avoidable, but whether soakers may share the slam
  needs a source. 1324295 and 1324630 hit only non-tanks (32 hits) and 1321641 mostly the tank; confirm what each is.
- **Unchecked Anger blame** goes to the domain's tank; on pull 16 the slam's only player was an immune non-tank.
- **Abyssal Assault**: fist hits on players other than the two tanks (11, pulls 19 and 21) are not judged, and
  Oblivion's End tank swaps (stacks reach 4) have no rule. Unchecked Rage is charged to no one, since the casts
  target the Slam Left and Slam Right NPCs. Eruptions hit one player 6 times on the kill: a spot that can't move?
- **Void Bound** has no rule: of 45 applications, 23 are Phantasmal Wrath knockbacks, 9 in the first 12 s, 13 other.
- **Stage-two damage window** `expected_defensive_cooldowns: 2` is a guess; the window was covered on 19 and 22,
  not on 21.
- **Journal vs logs.** Journal 1308650 (Phantasmal Oblivion target) never appears on either difficulty, and no Echo
  logs a cast, so the beam's target is unknown. The logs use 1317944/1320575 for the damage (journal 1317945 is the
  boss's stage-one aura) and cast 1307759 for the Echoes; 1308191 (the Echoes' wake) appears on Mythic only. Abyssal
  Crush logs under 5 IDs on Heroic and 7 on Mythic, Abyssal Assault under 4.

Mythic: first pass from PTR logs and the 12.2.0.71371 journal, awaiting review; 13 pulls of 20 players
(`AycmtXxBFHk8V1Gz` 18-30, kill 30 at 264 s; four wipes reach stage two). Coverage `full`, no
`phase_trigger_unmatched`. Failures (kill in brackets): Consuming Horror 288 (51), Abyssal Crush 113 (3), Phantasmal
Oblivion 31 (4), eruptions 22 (6), Unchecked Anger 19 (1), Abyssal Domain 8, Unchecked Rage 5, Wrath 4, wake 4 (0).

- **Abyssal Crush** adds a slam 3.0 s after each (1325041, 1324915). 13 of 125 non-target hits are on the other
  tank, 11 on pull 27 (a swap mid-domain?): should a swap count? Unchecked Anger: 19 with 15 killing blows (Heroic 2).
- **Roaming Consuming Horrors** log no unit and share the pools' aura (1305304), so they can't be judged apart.
- **Abyssal Assault**: on the kill 6 non-tanks take a fist; unjudged, as on Heroic. Unchecked Rage ended 25 and 29.
  Damage window covered on 25, 29, 30, not 24, 28. Madness reached the boss 14 times (0-3 a pull).
- **Phantasmal Echoes wake** (1308191, 4 applications, 1 hit) is Mythic-only because no Heroic pull logs it. The
  Echo (NPC 271081) is typed as an ownerless pet, so `survey_pulls.py` drops its beam; the digest counts it.
- **Abyssal Assault's stacks.** Oblivion's End makes the next slam hit harder and stacks to 4, and about half the slams
  land on a tank who has it. No rule says how many a tank should take, so `worsens` on it would mark them all.
