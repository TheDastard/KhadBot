# The Oracle (53544), Heroic, Mythic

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
- **Simulacrum burn windows.** `turalyon_simulacrum` and `arator_simulacrum` mark the time to kill each simulacrum
  before Future Materialized. Whether the plan spends offensives on the simulacrum or on The Oracle while it lives
  needs a guide. Turalyon's pulses can stop about 10 s before he dies (pull 18), so his window can end early.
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

Mythic: first pass from PTR logs and the journal, awaiting review; 15 pulls of `1Pagt467ZL9Hjh8w` (fights 13 to 27),
20 players, no kill. Pulls 13 to 25 are Stage One wipes of 22.9 to 56.3 s; the furthest, pull 22, left The Oracle
at 84.5%. Coverage `full` on all 15, no `phase_trigger_unmatched`. Failures over pulls 13 to 25: Cosmic Threads 49,
Rift-Charged 23, Umbral Expulsion 21, Consume 14, Black Hole 13, Phantasmal Burst 9, Dark Discharge 6, Devour Soul 0.

- **Pulls 26 and 27** (218.8 s to 46.3%, and 112.8 s): The Oracle cast nothing but melee, no mechanic damage is
  logged, and 33 of the 40 deaths have no ability. They look like a test with the boss's abilities off; they
  digest with no failures and their counts don't compare.
- **Phases.** No Mythic pull reached Calamity Foretold (Heroic: 120 s; the longest real Mythic pull lasted 56 s),
  so only `stage_one` lists Mythic. Future Sight, Stage Two, their triggers and their damage windows need a Mythic
  pull that gets there; the boss is flagged, so `boss_cast` should fire then.
- **Black Hole ended every pull** from 13 to 25 (13.5 to 48.3 s, 123 killing blows). Its rule still charges no one;
  which rift went unsoaked, and whether Mythic rifts grow faster than Heroic's, is not in the logs.
- **Cosmic Threads** (49) counts immune players: a paladin and a hunter took 24 to 105 zero-damage hits in one
  Threads on 6 pulls, and 1316682 (Mythic only) is logged only as immune hits. The engine can't skip immune or
  missed hits, so check whether immunities soaking strands is the intended play.
- **Umbral Collapse** (1335118 cast, 1335119 debuff; journal 1335113) is dispelled (30 of 40); `hit_without_aura`
  with `grace_ms: 200` on Umbral Expulsion (1335124) charges the others hit (21). The debuffed player's own hit
  lands 0 to 35 ms after the debuff ends. Who dispelled, and whether an undispelled debuff runs out, is unjudged.
- **Rift-Charged** (`enemy_aura_applied`, 23) mostly lands at 42 to 55 s, as the raid dies to a Black Hole, so
  many applications follow the wipe rather than cause it.
- **Dark Discharge** (6): on pulls 16, 19 and 25 the first tank stood in the second tank's beam at 37 s while
  still under Dark Remnants. On pull 23 the same tank took both Discharges; a swap rule needs more pulls.
- **Phantasmal Burst** (9) still caps at 4 stacks and fits `debuff_stacks_gt: 1`; no Devour Soul ran its full
  20 s (all ended within 0.8 to 18.2 s), so Devour Soul's rule went untested.
- **Damage windows.** None for Mythic: Calamity Foretold and Cosmic Release were never reached, and Phantasmal Burst
  and Umbral Expulsion depend on the raid's timing.
- **Never seen** on Mythic: Annihilation Pulse, Fixate, everything after Calamity Foretold (Future Sight, the
  Lightforged Construct, Fire of Resentment, Unchecked Resentment, Touch of Emptiness, Stage Two), and Rift
  Corrosion, which the 12.2.0.71371 journal drops.
- **ID mismatches** with the journal (Mythic only): Umbral Collapse 1335118 and 1335119 (1335113); Cosmic Threads
  1316682. Rift-Charged 1334881 matches the 71371 journal (71269 gave 1333951), as does Umbral Expulsion 1335124.
