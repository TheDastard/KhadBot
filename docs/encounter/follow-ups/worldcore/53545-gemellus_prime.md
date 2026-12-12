# Gemellus Prime (53545), Heroic, Mythic

`config/encounters/60-the_worldcore_ptr/53545-gemellus_prime.yaml`: first pass from PTR logs and the journal, awaiting
review; 10 Heroic pulls of `mzYRfPraFW94Xh2N` (fights 1 to 10, kill 10 at 395 s; furthest wipe 36.8%, pull 6).
Every pull has coverage `full` and no `phase_trigger_unmatched`. Failures over the 10 pulls (kill in brackets): Null
Zone 152 (22), Psychic Sear 89 (21), Cosmic Rip 30 (8), Out of Space 11 (0), Shield of Many 9 (0), Galactic Blast 4
(0), The Vast Infinity of Stars 3 (0), Silent Oblivion 2 (0). The digest's cap of 8 mechanics hides up to 4 of the
12 active ones a pull; the counts above were taken with it lifted.

- **Boss flag present.** Unlike `26GPx4n7ChL9K8Tp`, this report and the Mythic one mark Gemellus Prime (266913)
  and Gemellus (275579) as `subType: "Boss"`, so the digest has boss health and an AGGRO section. The file has one
  phase from the pull, so no trigger depends on it.
- **Constellation phases.** WCL reports no phases. The fight is a loop around Proliferate (begincast at 90 s, then
  every 102 s); the spawns' window (Shield of Many, 1319548, on the boss for up to 20 s from 102.2 s) could be its
  own repeating phase through `boss_aura_applied`, but nothing marks its end other than the shield's removal.
  Decide whether a phase helps the review.
- **Constellation shapes.** The boss's removal of Constellation: Cosmic Invaders (1315698), Leader of the Swarm
  (1315697) or Two From One (1315695) names the shape formed; their applications are not logged. The kill formed
  them in that order; pulls 1 and 7 opened with Leader of the Swarm, pull 4 with Two From One. Whether the order
  matters, and which shapes are valid, needs a guide.
- **Shield of Many line.** `enemy_aura_applied` with `ms: 19500` counts a shield kept to its cap: the kill's three
  ended at 17 to 19 s, just after the last spawn died; 8 wipe shields ran 20.0 to 20.1 s, and pull 6's first 24.1 s,
  past the apparent cap. Check the cap.
- **The Vast Infinity of Stars** (1322902) is not in the journal: cast 6 s after Proliferate on pulls 3, 9 and 5
  (105, 207 and 309.5 s), each followed by a wipe within 25 s and by Gemellus Unbound (NPC 276021), which casts
  copies of Galactic Blast (1319767), Psychic Sear (1319768), Astral Cinders (1319769) and Cosmic Rip (1319770) and
  was never damaged. Pull 3's Proliferate made a single Gemellus Minoris. What makes a shape invalid is a guess.
- **Null Zone and Psychic Sear on the tanks.** 61 of 152 Null Zone failures and 31 of 89 Psychic Sear failures are
  on the two tanks. Check whether Rips leave zones under the boss and whether Sear targets in melee make the tanks'
  hits unavoidable; if so, those rules need a non-tank filter.
- **Cosmic Rip overlap.** `debuff_stacks_gt: 1` charges no one per Rip with a second stack (30). Each Rip puts the
  DoT on 4 to 10 players; the logs don't name the players Gemellus teleports to, so bystanders near a target with
  one stack aren't counted. The journal's target count is unresolved.
- **Galactic Blast false failure.** Pull 4 at 143 s: the tank died at 81 s carrying the stacked debuff (1315808)
  with no removal logged, so the aura span stays open and a later Blast reads as a missed swap. 3 of the 4 failures
  are real (pulls 3, 4 and 7). The rule charges the tank hit; the tank who didn't taunt needs aggro.
- **Out of Space** (1322894, not in the journal) comes from the Environment 0.3 to 1 s after a Gravity Pulse on 7
  of its 11 applications; 4 carriers died while carrying it. Read as a push off the arena; check what it does.
- **Gemellus Minoris casts.** Its Psychic Sear (1319555, 135 begun, 67 completed) and Astral Cinders (1319554, 65
  begun, 16 completed) were interrupted at times, but the journal doesn't flag them as interruptible, so no rule
  counts them.
- **Damage windows.** `expected_defensive_cooldowns: 1` on Proliferate and Gravity Pulse is a guess.
- **Unseen in the logs**: Null Zone's own spell (1318429; the damage and debuff are 1318431), Proliferate's channel
  aura (1329960) and Candescent Stardust's pulse aura (1325950), on Mythic too.
- **Raid size.** 10 players on pull 1, 11 on pulls 2 and 3, 12 after; counts don't compare with a full raid.
- **ID mismatches** with the journal: Galactic Blast cast 1315806 and hit 1315807 (journal 1315808 is the debuff),
  Psychic Sear debuff 1315863 (journal 1315869 is the damage), Cosmic Rip DoT 1318409, empowered Astral Cinders
  1322963 and Gravity Pulse 1320328, and the spawns' copies listed above.

Mythic: first pass from PTR logs and the 12.2.0.71371 journal, awaiting review; 12 pulls of `1Pagt467ZL9Hjh8w`
(fights 1 to 12, 20 players, 19 on pull 1), no kill; furthest wipe 39.1% (pull 11, 363 s, third Proliferate), and
5 pulls ended before 130 s. Coverage `full`, no `phase_trigger_unmatched`. Every Heroic entry also covers Mythic;
Insatiable Cosmos is Mythic-only. Failures: Null Zone 212, Psychic Sear 199, Cosmic Rip 44, Insatiable Cosmos 33,
Silent Oblivion 19, Out of Space 13, Shield of Many 12, Galactic Blast 6, The Vast Infinity of Stars 4. The digest's
cap of 8 mechanics hides up to 5 of the 13 active a pull; the counts were taken with it lifted.

- **Boss actors.** The engine counts every `Boss` actor as the boss: Gemellus Prime and both Gemellus actors
  (275579). Boss health is WCL's own figure and tracks Gemellus Prime (39.13% on pull 11, its lowest sample 40.1%),
  and AGGRO lists Gemellus Prime and Gemellus apart, both right. A `boss_cast` or `boss_aura_applied` trigger would
  also fire on Gemellus's Cosmic Rip and Gravity Pulse; none is used, so nothing is wrong yet.
- **Insatiable Cosmos marks** (Mote 1327136, Star 1327119, Entropy 1327159) are logged as debuffs the carrier
  applies to itself, so `survey_pulls.py`'s aura table, which keeps enemy sources, misses them. The kill hit
  (1327997, not in the journal) lands 12 to 100 ms after a mark ends; `hit_while_aura` with `grace_ms: 200` counts
  33 of its 34 hits. The 34th is on an unmarked tank at pull 2's Proliferate (98.0 s), while neither Entropy carrier
  was hit: check whether a star formed with an Entropy carrier is punished on someone else. Failure rate by mark:
  Star 14 of 50, Entropy 11 of 40, Mote 8 of 77; 15 carriers died before their mark ended. Judging the star itself
  needs positions against the Constellation, which no rule expresses.
- **Shield of Many on Mythic.** 12 of the 13 shields judged ran the full 20.0 s and fail the 19.5 s line; the
  thirteenth (pull 9, first Proliferate) ended at 18.0 s, 0.6 s after its last spawn died. The Constellation
  shattered at the shield's end every time, spawns alive or not, so check whether a full shield is a failure on
  Mythic or only a lost damage window.
- **Galactic Blast false failures** recur: 2 of 6 (pulls 7 at 159 s and 8 at 168 s) are on a tank who died with
  the debuff (1315808) and was brought back with no removal logged. The other 4 are real.
- **Null Zone and Psychic Sear on the tanks**: 64 of 212 and 15 of 199 on Mythic, by the boss's melee targets.
- **Silent Oblivion** completed 19 times (7 on pull 1, 1 on pull 4, 11 on pull 9), 6 killing blows; 310 casts begun.
- **Proliferated Double** (NPC 278951) is logged as a pet, one ownerless and two owned by players, healed by the
  raid's healers and hit by Silent Oblivion from 62 s. Nothing in the journal names it; check what it is.
- **Not reached**: a fourth Proliferate (due about 401 s), and Shatter: Two From One past one pull (pull 11, from
  323.7 s; its Cosmic Rip splits Gemellus).
- **Damage windows.** `expected_defensive_cooldowns: 1` on Proliferate and Gravity Pulse is still a guess; Mythic's
  Gravity Pulse windows include Gemellus's own casts after 207 s.
