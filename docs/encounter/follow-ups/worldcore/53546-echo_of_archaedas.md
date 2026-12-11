# Echo of Archaedas (53546), Heroic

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
