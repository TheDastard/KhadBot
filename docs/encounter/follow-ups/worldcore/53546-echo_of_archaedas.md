# Echo of Archaedas (53546), Heroic, Mythic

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
  pull shows what it does. The 71269 journal listed no Mythic-only ability; 71371 adds Hardened Mote, and the Mythic
  pulls show three more (Mythic part below).
- **Boss flag and enemy buffs.** WCL marks the Echo (NPC 272770) as the boss, so aggro and `boss_cast` work: Stage
  Two starts on Totality's cast (1324139). These pulls were ingested before damage taken by NPCs was fetched, so they
  have no damage on the boss: `boss_hp_below` can't fire on them and health comes from WCL's end-of-pull figure and
  the boss's own casts. Fetch them again to use it. Enemy buffs are present (Overwrite,
  Projected Plating, Neutralizing Shield, Titanic Resonance, Defense Matrix). The intermission starts on
  Overwrite's buff on a Corrupted Custodian (`npc_aura_applied`), at 213.3 s on both pulls with the boss at 64.3%
  and 70.6%, so it looks timed; recheck on a kill.
- **Never logged.** Deploy Constructs (1321060) and the carried Mainframe Component (1324619) appear nowhere in the
  logs, so no rule checks who returned components. Runaway Meltdown's pulses (159 hits) carry no sign of how many
  Custodians were channelling.
- **Meltdown burn window.** `meltdown` rests on one full intermission (pull 41, 213.3 to 277.3 s) and one cut
  short (pull 39). Whether its markers bound the intermission on other pulls, and whether a slow intermission
  becomes lethal (which would make it critical), needs more pulls.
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
  would need the hit IDs split. The 71371 journal drops Fractured Will, and no Mythic pull logs it (Mythic part
  below): recheck the Heroic swap rule on a Heroic report of the newer build.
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

Mythic: first pass from PTR logs and the journal, awaiting review; 18 pulls of `1Pagt467ZL9Hjh8w` (fights 28 and
31 to 47, 20 players, 19 on pull 28), no kill. Every pull wiped in Stage One, at 56 to 148 s with the boss at 76.3 to
89.4%; furthest: pulls 44 and 45 (146 and 148 s, 76.3% and 76.9%). Coverage `full`, no `phase_trigger_unmatched`;
every pull stays in `stage_one`, the only phase checked on Mythic. Every pull cast the full Stage One set: none ran
with abilities switched off. Failures: Void Convulsions 543, Titanic Barrage 111, Replication Circuit 109, Purging
Protocol 104, Extermination Beam 96, Directive: Bulwark 77, Waning Twilight 67, Hardened Mote missed 40, Directive:
Whirlwind 24, Lockdown Network 11, Neutralizing Shield 11, Projected Plating 9, Forging Strike 7, Corruption Overload
4, Titanic Resonance 2, Dark Tethers 0.

- **Never reached.** No Mythic pull lived to the intermission (213 s on Heroic), so the meltdown and Stage Two
  triggers are untested on Mythic and their entries stay Heroic-only. Check whether Mythic changes the timings once a
  pull gets there.
- **Forging Strike.** Fractured Will (1329815) never appears on Mythic, and the same tank took every Strike after
  each pull's first (35 of 35), so the Mythic entry charges bystanders instead (`hit_without_aura` on the mark
  1321860, 7 failures from 11 hits; two are immune hits of 0). What makes the tanks swap is unclear: the boss gains
  Stellar Might (1331627, 47 applications and 307 stack rows, reset 34 times), which the journal says resets when he
  changes target. It has no entry; a stack-count rule on an enemy buff doesn't exist.
- **Umbral Grasp and Dark Tethers** (1335603, 1335606; 1335607, 1335608) are in neither the journal nor the spell
  table. Lockdown and Umbral Grasp each mark about ten players, never the same one. Freeing a Lockdown Network gives
  Unauthorized Access (285 of 309), a tether gives nothing. Dark Tethers keeps Lockdown Network's 15 s line and never
  fired (longest 14.7 s; 59 over 10 s, 32 over 12 s); Lockdown Network fired 11 times, 10 of them one network on pull
  40 that ran to the wipe (61 over 10 s). Check both lines against a guide.
- **Waning Twilight** (1335361) charges a debuff kept over 5 s: 67 of 113, median 9.1 s. About half land 56 to 66 s
  after the player entered the eclipse, as their access ran out inside it. The line is a guess; check whether the
  access holders are meant to leave the eclipse before it runs out.
- **Hardened Mote** (journal 1335375; logs 1335386 caught, 1335387 missed). The missed mote counts once per
  occurrence, charged to no one: 40 on 16 pulls, 208 hits and 36 killing blows. Who should have caught it isn't in
  the logs.
- **Eclipsed Mote** (1335390, not in the journal) follows each Hardened Mote by 8 s, caught by players outside the
  eclipse without access. Uncaught, it lands on the whole raid: 14 groups of five or more applications on 8 pulls
  (81 groups were single catches). No rule counts a burst of applications, so it has no failure; a
  `soak_count_lt`-style rule on aura rows, or a count-above rule, would.
- **Power Failure** (1335031), new in the 71371 journal, is never logged; Apparatuses inside the eclipse still cast
  Titanic Barrage (224 begun, 111 completed).
- **Replication Circuit** charges every hit: 109 on Mythic (2 to 14 a pull), against 46 over 19 Heroic pulls. Check
  whether the bigger raid can avoid the discharge or whether some hits are forced.
- **Neutralizing Shield** fired on 11 of 14 Mythic shields (6 s line; the 71371 journal leaves one health threshold).
  Mythic may need a longer line.
- **IDs differ from the journal** for Hardened Mote (1335375; 1335386, 1335387); Umbral Grasp, Dark Tethers, Waning
  Twilight and Eclipsed Mote have no journal entry.
