# The Worldcore follow-ups

Open work on The Worldcore's encounter files (`config/encounters/60-the_worldcore_ptr/`). One heading per encounter; the
encounter file's header comment points to it. The rules for items are the same as for `docs/follow-ups.md`
(`.claude/rules/docs.md`).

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

## Azhemoth (53540), Heroic

`config/encounters/60-the_worldcore_ptr/53540-azhemoth.yaml`: first pass from PTR logs and the journal, awaiting review;
12 Heroic pulls of `26GPx4n7ChL9K8Tp` (fights 1 to 12, kill 12). Every pull has coverage `full` and no
`phase_trigger_unmatched`. Failures over the 12 pulls: Crystalline Collision 10 (one in 9 of the 11 wipes),
Fractured Earth 96 (21 on the kill), Radiant Deluge 46 (16), Shattering Descent 28 (0), Bonecrumble Slam 7 (0),
Rupturing Spikes eruption 7 (all on the kill), Radiant Blast 3 (0).

- **Phase detection is blocked by the missing boss flag.** WCL marks no actor as the boss on this report
  (Azhemoth, NPC 271466, is `subType: "NPC"`), so the `boss_cast` triggers (Brilliant Ascent 1311501, Shattering
  Descent 1311557) never fire, every pull stays in `p1` and the digest has no AGGRO section; WCL reports no phases
  either. Recheck the triggers once WCL flags the boss.
- **Review the failure rules** against those counts. Radiant Deluge as a dodge is read from the journal's wording;
  16 failures on a two-cast kill suggests the orbs may be targeted. Fractured Earth's "more than two ticks" line is
  a guess (148 of 310 per-player runs are one tick).
- **Rupturing Spikes bystanders.** 19 hits on unmarked players are uncounted: `hit_without_aura` on the DoT
  (1310960) charged 25 on the kill because the carrier's own eruption lands 10 to 150 ms after the DoT ends. It
  needs the grace window on `hit_without_aura`; only double hits are counted now.
- **Crystalline Sling bystanders.** 32 knock-back hits (1310225) on unmarked players and 7 double hits over 38
  Slings are uncounted: the marker (1308553) drops at the cast, 0.2 to 1 s before the hits (same grace window).
- **Collision blame.** Each collision is charged to no one; the logs don't say whose crystals met. Positions of the
  marked players at the Sling could.
- **Crystalline Tremor** scales with distance from the wall impact, 0.2M to 0.72M before mitigation with no clean
  break, so no `hit_amount_gt` threshold.
- **Bonecrumble Slam** counts second stacks (`debuff_stacks_gt`, charged to no one): `hit_while_aura` would charge
  every Slam, since the new debuff is logged before its hit. A rule naming the tank who failed to taunt needs
  aggro.
- **Damage windows.** `expected_defensive_cooldowns: 1` on Crystalline Rebound and Crumbled Azerite is a guess.
  Earthfracture Stomp, the largest damage source, ticks every 3 s for 30 s with Stomps 32 s apart, so it never
  forms a separate window occurrence.
- **Unseen in the logs**: Amplified Resonance (1309212) and Unbound Echoes (1329348, Heroic) are buffs on the
  adds, and Buffs are fetched for friendlies only; Aerial Aegis (1311489) likewise. Crystalized Crust (1309281)
  never appears. Azerite Shardling bleeds have no rule: nearly every fixated player gets Jagged Fists on the later
  pulls, never past 3 stacks.
- **Mythic-only, no entry**: Explosive Geode, Splintering Shield (1328249), Explode (1328247).

## Keth'rezar, Oblivion's Grasp (53541), Heroic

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

## Forgewatcher Eccutus (53542), Heroic

`config/encounters/60-the_worldcore_ptr/53542-forgewatcher_eccutus.yaml`, first pass from two PTR pulls and the journal,
awaiting review. Failures (wipe, kill): Titanic Matrices 16, 14; Containment Field 12, 12; Cynosure surge 5, 4;
Alignment Blade decoy 3, 1; Matrix Obliteration 2, 0; Hammer of Conviction 0, 0.

- **Phases never detected on the PTR report.** WCL marks no actor as a boss there (Eccutus, actor 163, is a plain
  NPC), so the `boss_cast` triggers (Forge Order 1321646, Celestial Static 1318610) can't fire and both pulls read as
  `p1`, with no `AGGRO` section. With actor 163 passed as the boss, detection gives Forge Order at 112, 261, 411 s
  (wipe) and 115, 268 s (kill) and the next cycle 38 s after each. Recheck once WCL flags the boss.
- **Titanic Matrices may overcount.** 4 to 5 players are hit every cast, 1 to 68 yd apart: the matrices may form
  under players rather than at spots they can step out of. If so, the rule should go.
- **No rule yet** for Alignment Blade hitting a player other than the one marked (two players in the kill):
  the blade (1334330) is logged as the marked player's own damage and often lands up to 0.3 s after the mark is
  removed, so `hit_without_aura` would charge the marked player. It needs a "source is not the target" rule or a
  grace window.
- **Missed tank swap.** The hammered tank kept Eccutus through the 30 s Hammer of Conviction debuff on several
  Hammers and died to melee 12 s after the first one in both pulls. Whether that is a failure, and whose, needs a
  reviewer; `hit_while_aura` on Melee with 1326097 could express it.
- **Unconfirmed**: what sets off Holographic Crash (six in the wipe, four of them in the first cycle; two in the
  kill, at each cycle's start); whether the Cynosure surge (1325999) follows a player (some surges hit no one);
  whether a beam reaching the forge shows in any data we fetch (Energy Beam has no rule); what the second matrix hit
  1323768 is (wipe only).
- **Guesses**: Celestial Static's 2 and Forge Order's 1 expected defensive cooldowns; Lens Flare as unavoidable
  (22 to 24 players took it in every cycle); Val'denar Perfected (not in the journal) as the enrage after the third
  Forge Order.
- **Not seen or Mythic-only, so no entries**: Stellar Shrapnel, the reforming Titanic Matrix (1325497) and Stellar
  Reordering (1331867) are Mythic; the LFR Cynosure Staff (1326557) and the matrix ID 1318082 named under Lens Flare
  never appear.

## Vixilath (53543), Heroic

`config/encounters/60-the_worldcore_ptr/53543-vixilath.yaml`: first pass from 11 PTR wipes and the journal, awaiting
review; no kill. 11 Heroic pulls of `26GPx4n7ChL9K8Tp` (fights 27 to 37). Furthest progress: Vixilath at 56% (pull
35, wiped to the second Omega Beam at 218 s); the longest pull lasted 294 s (pull 33, 58%). Every pull has coverage
`full` and no `phase_trigger_unmatched`. Failures over the 11 pulls: Omega Beam 177, Cosmic Miasma 135, Void Spit
130, Omega Beam frontal 45, Volatile Detonation 13, Voidclaw Slam 12, Colossal Titanshell on players 9, Cosmic
Collision 7, Void Eruption 1.

- **Never reached.** No pull lived past a third Omega Beam (due at about 385 s) or below 56%, so any later stage,
  energy change or berserk is unknown; the journal lists no stages. Shuddering Tremor and The Oracle (Cosmic
  Threads, Whispers of Fate, Void Shell) are Mythic-only and have no entry.
- **Missing boss flag.** WCL marks no actor as the boss (Vixilath, NPC 266400, is `subType: "NPC"`), so the digest
  has no AGGRO section and its boss HP reads 100%; the percentages above come from the `hitPoints` on Vixilath's
  casts. The file has one phase from the pull, so no phase trigger depends on the flag; `hits_on_non_tank` on the
  frontal works from the Threat data regardless. Recheck once WCL flags the boss.
- **Omega Beam blame.** `hit_without_aura` on the Aegisguard zone (1308611) charges the whole raid on the 8 beams
  with no canister fired (157 of the 177 failures, pulls 27, 28, 29, 31, 34 and the second beam on 30, 32, 35); the
  7 covered beams charge 1 to 6 players outside the zone. A rule for "no protective aura on anyone" would charge
  those 8 to no one, as the raid's failure.
- **Omega Beam frontal.** One tank takes all 20 ticks; 0 to 6 others per beam, but 17 on pull 36. Check whether
  pull 36 shows a bad tank position or a beam that turns, before taking 17 as individual failures.
- **Cosmic Collision soak line.** `soak_count_lt: 10` is a guess: of 32 impacts, 21 shared by 13 to 23 players were
  never lethal; 11 shared by 1 to 12 killed someone on 7. The journal says fewer soakers also grow the Cosmic
  Miasma patch, which no rule links.
- **Cosmic Miasma** counts more than two ticks per occurrence (226 of 477 per-player runs are one tick, 134 two);
  135 failures, 12 a pull, is high. Check against a guide whether soakers are expected to take ticks as the patch
  grows under them.
- **Void Spit** charges every completed cast: 130 of 213 begun, 52 interrupted, 26 killing blows, with 2 to 12
  Winged Horrors a pull. Review once a guide says how many casts a raid is expected to stop.
- **Heat Vent duration.** The raid's failure is leaving a cannon open; 23 vents stayed open 8 to 29 s (11 to the
  apparent 28 s cap). No rule judges how long a damage source lasts.
- **Umbral Formations left up.** Pulses per player rise from 22 per 20 s to 151 on pull 35, which fired no
  Realmbreaker Round; pulls 30, 32 and 33 fired one at 121 to 131 s and dropped to 14 to 42. No rule counts it.
- **Munitions blame.** Volatile Detonation (1312103) is logged with the carrier as source, but `per_cluster` has no
  blame by source, so its 13 detonations are charged to no one. Dark Force hit 3 carriers, each setting one off, but
  the carry auras (1309276, 1309278, 1309262) drop 20 ms before the hit, so `hit_while_aura` never fires; it needs
  a look-back window. Frantic Leap (15 leaps) hit no carrier, so it has no rule; the other 10 detonations had no
  logged hit on the carrier (Umbral Formation collision or expiry, which the logs don't tell apart).
- **Voidclaw Slam** counts 12: 6 Slams refreshed the debuff (1307480) and 6 landed 0 to 2 ms before it expired.
  Check whether those 6 were amplified before counting them. The rule charges the tank hit; the tank who didn't
  taunt needs aggro.
- **Void Eruption bystanders.** 20 of 113 hits are on players without Unstable Energy, uncounted: the carrier's own
  burst lands 1 to 31 ms after the debuff ends (the `hit_without_aura` grace window). Only double hits count (1).
- **Damage windows.** `expected_defensive_cooldowns: 1` on Omega Beam is a guess; covered beams were survived with
  the canister alone.
- **Unseen in the logs**: Cannon Primed! (1308560) and Heat Vent's aura (1308563) are cannon buffs, and Buffs are
  fetched for friendlies only; Request Munitions (1308828) and the munitions fired (1308949, 1309014, 1309011) log
  no cast. Colossal Titanshell's hit on Vixilath (1308577) needs damage done.
- **Pull 37** records only 11 players (26 on the others); its counts cover those 11.
- **ID mismatches** with the journal: Omega Beam blasts 1323976 (journal 1308394 is the frontal), Unstable Energy
  debuffs 1324208, 1324212 and 1324214 (journal 1307616), carried munitions 1309276, 1309278, 1309262 (journal
  1308949, 1309014, 1309011), Colossal Titanshell on players 1335081 (journal 1308577), Frantic Leap hit 1312521.

## Gemellus Prime (53545), Heroic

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

## The Oracle (53544), Heroic

`config/encounters/60-the_worldcore_ptr/53544-the_oracle.yaml`: first pass from PTR logs and the journal, awaiting
review. 11 Heroic pulls of `mzYRfPraFW94Xh2N` (fights 11 to 21), 12 players each, 10 wipes and a kill on fight 21
(429 s, no deaths); the furthest wipe got The Oracle to 9.1% in Stage Two (pull 19, 474 s). Every pull has coverage
`full`, no unregistered damage and no `phase_trigger_unmatched`. Failures over the 11 pulls: Light's Hammer on
enemies 30, Cosmic Threads 23, Dark Discharge 13, Consume 12, Light's Hammer 12, Waves of Agony 9, Desolation Beam
9, Phantasmal Burst 6, Void Mist 6, Black Hole 4, Future Materialized 4, Shattered Mind 4, Devour Soul 3, Blinding
Light 3, Annihilation Pulse 1, Spirit Convergence 1, Mindshatter Assault 1.

- **Boss flag.** WCL marks The Oracle (274608) `subType: "Boss"` on this report, so `boss_cast` starts Future
  Sight: Turalyon (Calamity Foretold, 1322333, 126 s on 7 pulls) and Stage Two (Cosmic Release, 1331522, pulls 19
  and 21), and digests read boss health and aggro. Turalyon (274613) and Arator (274614) are plain NPCs.
- **Arator's phase** starts on his self-buff Hymn of the Forgotten (1321215) through `npc_aura_applied`, which reads
  the enemy Buffs data: about 4 s after he appears (176.8 to 197.4 s) and 4 s after Turalyon dies. It needs the
  enemy Buffs fetch; pulls without it would never leave Turalyon's phase. Arator's health stayed above 95% on the
  logged readings yet he died on pulls 19 and 21; what kills him (the Loneliness Manifests, per the journal) is not
  in the logs, which never show Loneliness Manifest as a unit.
- **Stage Two loop.** Only pulls 19 and 21 reached it. Whether The Oracle returns to Calamity Foretold, or anything
  happens below 9%, is unknown.
- **Black Hole** charges no one (4, each a wipe). Who should have stood in the rift is a raid-plan question; no rule
  judges how long a Void Rift (1317842) went unsoaked.
- **Devour Soul** channels have no cast rows, so `not_interrupted` can't judge them; `debuff_duration_gt: 19900`
  counts the 3 that ran their full 20.0 to 20.1 s. Interrupts staggered to avoid Phantasmal Burst stacks lasted up to
  19.7 s, so the line sits close to them. 7 of 94 channels were interrupted by pets, though the journal says only the
  target can.
- **Phantasmal Burst stacks** (`debuff_stacks_gt: 1`, 6) charge no one; the two channels whose ends overlapped are
  in the logs, but no rule charges the later interrupter.
- **Consume** charges the player consumed (12). On the kill a shade consumed its target 0.3 s after appearing, so
  some applications may be unavoidable; Fixate (1326654) is never logged, so the logs don't name the fixated player
  before the Consume.
- **Cosmic Threads** (23): one tank took 30 of the 61 hits. Check whether strands cross the boss's spot, making the
  tank's hits unavoidable.
- **Light's Hammer lines.** Marked players take one hit as their hammer lands; `hits_per_cluster_gt: 1` (12) is a
  guess. `enemy_aura_applied` on the healing buff 1317597 counts each enemy application (30 on pulls 12, 14 and 16;
  15 on Fervid Warriors on pull 14), so one hammer under a pack charges many; per-hammer counting would need a
  cluster for enemy auras. The light also heals friendly pets and summons in it (10 heals on the kill).
- **Dark Remnants** (1322183, 40 s) never met a second Discharge on the same tank (37 Discharges alternated), so no
  swap rule was written.
- **Desolation Beam** (9) hits tanks too; check against a guide whether the beam can sweep through melee.
- **Mindshatter Assault line.** `soak_count_lt: 10` is a guess: the kill's three eruptions were shared by all 12,
  pull 19's by 10, 11 and 7. **Void Mist** (`hits_per_cluster_gt: 1`, 6, all pull 19): 19 of its 32 ticks there
  hit the two tanks, as the mark sits on the Mind Crush tank.
- **Damage windows.** `expected_defensive_cooldowns: 1` on Calamity Foretold and Cosmic Release is a guess.
  Phantasmal Burst, the largest damage source (569M), has no window: its timing depends on the interrupts.
- **Never seen** on Heroic: Rift Corrosion, Rift-Charged, Fire of Resentment, Unchecked Resentment, Touch of
  Emptiness and the Lightforged Construct (Mythic in the journal), and Fixate. Mind Crush (1326343) and Cosmic
  Release are not in the journal.
- **ID mismatches** with the journal: Riftshred's cast 1318077 (journal 1318075 also logged), Black Hole 1318112
  (1318111), Devour Soul channels 1317861, 1317908, 1317910 and drain 1318060 (1317648), Cosmic Threads 1316622,
  1316610 and 1318243 (1316609), Consume 1326672 (1326666), Future Materialized 1322779 (1322765), Light's Hammer
  mark 1317594, Commander's Inspiration 1317570 (1317567), Ardent Leap 1317556 and 1317557 (1317555), Waves of Agony
  1321065 (1320608), Spirit Convergence 1321092 (1321085), Desolation Beam 1319588 and 1319598 (1319578),
  Mindshatter Assault 1319371 and 1319374 (1319370), Shade Invocation 1324016 and Phantasmal Invocation 1318033 (not
  in the journal).

## Echo of Archaedas (53546), Heroic

`config/encounters/60-the_worldcore_ptr/53546-echo_of_archaedas.yaml`: first pass from PTR logs and the journal,
awaiting review; no kill. 19 Heroic pulls of `mzYRfPraFW94Xh2N` (fights 23 to 41, 11 or 12 players). Furthest
progress: pull 41 reached Stage Two at 281 s and wiped at 456 s with the Echo at 52.8%; pull 39 reached the
intermission (213 s) and wiped at 233 s; the other 17 wiped in Stage One (78 to 202 s, 64 to 84%). Every pull has
coverage `full` and no `phase_trigger_unmatched`. Failures over the 19 pulls: Void Convulsions 559, Titanic Barrage
237, Extermination Beam 147, Directive: Bulwark 100, Purging Protocol 51, Replication Circuit 46, Lockdown Network
41, Directive: Whirlwind 29, Overwrite 21, Umbral Constellation 19, Projected Plating 12, Directive: Eradicate 8,
Titanic Resonance 7, Neutralizing Shield 7, Corruption Overload 6, Forging Strike 5, Dark Lightning 1, Malevolent
Upload 1, Darkened Cosmos 0, Eclipsed Verdict 0.

- **Never reached.** Only pull 41 saw Stage Two (175 s of it) and only pulls 39 and 41 the intermission, so every
  Stage Two entry rests on one pull and the intermission on two. Pull 41's boss gained Extinction Protocol
  (1333270, not in the journal) at 450 s, 6 s before the wipe: possibly a berserk; it has no entry until a longer
  pull shows what it does. The journal lists no Mythic-only ability for this boss.
- **Boss flag and enemy buffs.** WCL marks the Echo (NPC 272770) as the boss, so aggro and `boss_cast` work: Stage
  Two starts on Totality's cast (1324139). Ingest stores no damage on the boss, so `boss_hp_below` can't fire and
  health comes from WCL's end-of-pull figure and the boss's own casts. Enemy buffs are present (Overwrite,
  Projected Plating, Neutralizing Shield, Titanic Resonance, Defense Matrix). The intermission starts on
  Overwrite's buff on a Corrupted Custodian (`npc_aura_applied`), at 213.3 s on both pulls with the boss at 64.3%
  and 70.6%, so it looks timed; recheck on a kill.
- **Never logged.** Deploy Constructs (1321060) and the carried Mainframe Component (1324619) appear nowhere in the
  logs, so no rule checks who returned components. Runaway Meltdown's pulses (159 hits) carry no sign of how many
  Custodians were channelling.
- **Void Convulsions blame.** Each burst counts as a failure charged to no one: 559 bursts, 10 to 57 a pull. Of the
  390 groups 1 s apart, 282 land within 25 ms of a player's Eclipse aura (1322483) applying or dropping, mostly 1
  to 25 ms before the aura row, so `cast_target` blame on the aura's cast misses them. Charging the crossing player
  needs a blame spec for "the player whose aura changed within a few ms of the burst". The other 108 have no player
  crossing, so a construct; the journal sends Apparatuses and Warders into the eclipse on purpose, so some of those
  may be expected and shouldn't count.
- **Dark Eclipse without access.** 770 of 8,619 Eclipse hits land on players without Unauthorized Access (median
  161k against 34k with it). No rule counts them: check against a guide who is meant to stand in the eclipse.
- **Guessed lines.** Purging Protocol kept over 10 s (265 debuffs, median 5.7 s, p75 9.1 s; the first land at 16 to
  27 s, before or as the eclipse appears), Lockdown Network over 15 s (median 10.8 s, p90 25.6 s), Projected
  Plating over 8 s (median 4 s), Neutralizing Shield over 6 s (median 3.5 s) and Overwrite over 10 s (median
  5.9 s, 21 failures on 2 pulls) are all judgements on these pulls.
- **Forging Strike bystanders.** The rule charges a Strike on a tank still carrying Fractured Will (5). The 9 hits
  on players without the target mark (1321860) are not counted: a mechanic takes one rule, and a second mechanic
  would need the hit IDs split.
- **Eclipsed Verdict** has not fired: no tank carried Null Fracture into a Verdict on pull 41, yet both Verdict
  deaths (360 and 390 s) were tanks, with hits up to 17.25M. Check on a longer Stage Two what killed them.
- **Barely tested rules.** Darkened Cosmos (24 hits, all on marked players) never fired and Dark Lightning fired
  once (1 bystander of 40 hits).
- **Titanic Barrage** charges every completed cast: 237 of 353 begun, 65 interrupted, 25 killing blows. Review once
  a guide says how many casts a raid is expected to stop.
- **Extermination Beam and Bulwark** charge every player hit once per occurrence: 147 failures (about 8 a pull) and
  100 (every hit). Check whether the beam aims at players, which would make some hits unavoidable.
- **Corruption Overload** counts each explosion (6, each at a Warder's death) as the raid's failure, from the
  journal's deadly flag; check whether draining a Warder in the eclipse is the intended way to kill it.
- **Damage windows.** `expected_defensive_cooldowns: 1` on Reverberating Slams and Totality is a guess. Runaway
  Meltdown, Whispers of the Worldsoul and Corrupted Mass are left out of the windows: they pulse through whole
  phases.
- **IDs differ from the journal** for The Dark Eclipse (1317303; logs 1322483, 1322488), Projected Plating
  (1321071; 1326934), Titanic Resonance (1319665; 1326775), Containment (1326841; 1326854, 1326856), Extermination
  Beam's damage (1326894), Directive: Bulwark (1318179; 1322168), Directive: Whirlwind's hit (1322255), Resonance of
  the Worldsoul (1325973; 1326587), Runaway Meltdown (1325471; 1325520), Eclipsed Verdict (1318047; 1323442,
  1323477), Corrupted Mass (1323561; 1323698), Darkened Cosmos (1330345; 1330866, 1330873) and Directive: Eradicate
  (1333721; 1333901), plus damage rows and marks the journal lacks (Lockdown 1321541 and 1321545, Forging Strike
  1321860, 1321915 and 1321916).

## Noctinaxx (53549), Heroic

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
  lists a Malignant Echo NPC (268245). Azerite Surge (1323836), the stacking buff from destroyed crystals, is logged
  as a debuff on players (up to 10 stacks) and has no entry, as it is not a mechanic to fail.
- **Mythic-only, no entry**: Living Crystal, its Purified Resonance (1312129) and Fixate (1325410).
- **ID mismatches** with the journal: Shatterfall cast 1300047 and impact 1295052 (journal 1294387), Divebomb cast
  1297078 and impact 1297084 (journal 1297079), Echo Assault cast 1302849 and hits 1294410 (journal 1302850), Sonic
  Blast hit 1323466 (journal 1323462 is the cast), Falling Fragments 1323564 (journal 1323566), Azerite Shards ticks
  1294386 and Resonance ticks 1298666.
