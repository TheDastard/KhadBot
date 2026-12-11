# Azhemoth (53540), Heroic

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
