# Gemellus Prime (53545), Heroic

`config/encounters/60-the_worldcore_ptr/53545-gemellus_prime.yaml`: first pass from PTR logs and the journal, awaiting
review; 10 Heroic pulls of `mzYRfPraFW94Xh2N` (fights 1 to 10, kill 10 at 395 s; furthest wipe 36.8%, pull 6).
Every pull has coverage `full` and no `phase_trigger_unmatched`. Failures over the 10 pulls (kill in brackets): Null
Zone 152 (22), Psychic Sear 89 (21), Cosmic Rip 30 (8), Out of Space 11 (0), Shield of Many 9 (0), Galactic Blast 4
(0), The Vast Infinity of Stars 3 (0), Silent Oblivion 2 (0). The digest's cap of 8 mechanics hides up to 4 of the
12 active ones a pull; the counts above were taken with it lifted.

- **Boss flag present.** Unlike `26GPx4n7ChL9K8Tp`, this report marks Gemellus Prime (266913) and Gemellus
  (275579) as `subType: "Boss"`, so the digest has boss health and an AGGRO section. The file has one phase from the
  pull, so no trigger depends on it. Check whether WCL now flags the raid's other bosses on newer reports.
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
  aura (1329960) and Candescent Stardust's pulse aura (1325950). Hunger: Entropy, Mote and Star (1327159, 1327136,
  1327119) are Mythic-only and have no entry.
- **Raid size.** 10 players on pull 1, 11 on pulls 2 and 3, 12 after; counts don't compare with a full raid.
- **ID mismatches** with the journal: Galactic Blast cast 1315806 and hit 1315807 (journal 1315808 is the debuff),
  Psychic Sear debuff 1315863 (journal 1315869 is the damage), Cosmic Rip DoT 1318409, empowered Astral Cinders
  1322963 and Gravity Pulse 1320328, and the spawns' copies listed above.
