# Vixilath (53543), Heroic, Mythic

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

Mythic: first pass from PTR logs and the journal, awaiting review. 12 pulls of `AycmtXxBFHk8V1Gz` (fights 46 to 57),
no kill; furthest Vixilath at 60% (pull 57, 242 s). Coverage `full`, no `phase_trigger_unmatched`. Failures: Void
Spit 116, Omega Beam 105, Cosmic Miasma 70, Cosmic Threads 68, Omega Beam frontal 56, Colossal Titanshell 19, Void
Eruption 13, Cosmic Collision 9, Voidclaw Slam 7, The Oracle's Berserk 6, Volatile Detonation 5.

- **Never reached on Mythic**: Vixilath below 60%, a third Omega Beam or a third Oracle visit.
- **The Oracle's visits** (23 s and 191 s) have no phase: `boss_*` triggers need the boss actor and he is a plain
  NPC. His retreat health is unresolved in the journal; the logs show him leaving 18 to 27 s after Whispers of
  Fate begins (8 of 16 visits, 2 just after a Berserk), and Berserk (26662, a generic ID) 24.6 to 25.7 s after it
  on 6. If Vixilath has a hard enrage under 26662, `oracle_berserk` counts it too.
- **Void Shell and the `oracle_visit` burn window.** The window runs from Void Shell (1327373) to the last Whispers
  of Fate pulse. What breaks the nigh-indestructible shell (a Colossal Titanshell, a Realmbreaker Round, or
  nothing) is unknown; if a shot does, the real window starts at a firing the logs don't mark, and offensives
  spent before it are wasted. Confirm with a guide or a Mythic kill.
- **Cosmic Threads** charges every hit (`any_hit`); 14 of 68 hit one tank. Check whether tanks can avoid them.
- **Omega Beam frontal on Mythic**: pull 50 charges 14 players hit beside a living tank; check for a turning beam.
- **Cosmic Collision** keeps `soak_count_lt: 10` for 20 players: 6 of 7 lethal impacts were shared by 8 or fewer,
  one by 15. Revisit with a Mythic plan.
- **Canister lost to Dark Force**: pulls 47 and 49 wiped to the first beam after a Dark Force hit the canister's
  carrier; the same carry-drop timing keeps `hit_while_aura` from charging it.
- **Damage windows**: Shuddering Tremor's `expected_defensive_cooldowns: 1` is a guess.
