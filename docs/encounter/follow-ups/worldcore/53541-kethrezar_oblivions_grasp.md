# Keth'rezar, Oblivion's Grasp (53541), Heroic

`config/encounters/60-the_worldcore_ptr/53541-kethrezar_oblivions_grasp.yaml`: first pass from PTR logs and the journal,
awaiting review; 9 Heroic pulls (`26GPx4n7ChL9K8Tp` 14-22, kill 22). Every pull has coverage `full` and no
`phase_trigger_unmatched`. Failures over the 9 pulls (kill in brackets): Consuming Horror 482 (91), Abyssal Crush 205
(14), Phantasmal Oblivion 65 (8), Abyssal Assault eruptions 42 (9), Phantasmal Wrath 32 (4), Abyssal Domain 13 (0),
Unchecked Rage 3 (0), Unchecked Anger 2 (0).

- **Stage two is never detected here.** The report marks no actor as the boss, so the `boss_aura_applied` trigger
  (first Oblivion's End) matches nothing and every pull stays in `p1`. With Keth'rezar (actor 114) supplied by hand
  it starts `p2` at 228.6, 243.9 and 251.3 s on pulls 19, 21 and 22. Recheck once WCL types the boss.
- **Stage two starts 12.5 s before its trigger.** The stage-two Oblivion's Grasp (1320575) ticks from 216.1, 231.4
  and 238.8 s, near 30% boss health; no boss cast or aura marks that moment. A trigger on a boss damage ability, or
  `wcl_phase` once WCL reports phases, would be exact.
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
- **Journal vs logs.** Journal 1317945 (Oblivion's Grasp aura), 1308191 (Phantasmal Echoes), 1308650 (Phantasmal
  Oblivion target) never appear; the logs use 1317944/1320575, cast 1307759, and no Echo casts, so the beam's target
  is unknown. Abyssal Crush logs under 5 IDs, Abyssal Assault under 4.
- **Mythic-only, no entry**: roaming Consuming Horrors from Writhing Madness, the second slam after each Abyssal
  Crush, and Phantasmal Echoes and Phantasmal Oblivion in stage two.
