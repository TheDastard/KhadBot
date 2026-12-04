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
- **No boss actor.** The PTR reports mark no actor as a boss, so `boss_cast`, `boss_aura_applied` and `boss_hp_below`
  triggers never fire and digests have no aggro section. Expected to resolve once WCL flags the bosses on live logs;
  recheck every phase then.
- **PTR data.** Every file is drafted from Heroic PTR logs of build 12.2.0 (`26GPx4n7ChL9K8Tp`) and the 12.2.0.71269
  Dungeon Journal. Recheck every entry against live logs: tuning, timings and spell IDs may change before release.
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
