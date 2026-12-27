# The Venomous Abyss follow-ups

Open work on The Venomous Abyss's encounter files (`config/encounters/53-the_venomous_abyss/`) and its game
art. One heading per encounter; the encounter file's header comment points to it. The rules for items are
the same as for `docs/follow-ups.md` (`.claude/rules/docs.md`).

## The Venomous Abyss, game art

- **Hosted buckets.** Staging and production need `scripts/data/upload_art.py` run against their buckets (`docs/game-art.md`, "Uploading to a hosted bucket"), and
  the Blizzard client ID and secret in their secrets.

## The Venomous Abyss, replay values

The `replay:` blocks of the ten files; `scripts/data/measure_debuffs.py` prints the measurements again.

- **Stygian Burst has no circle.** Its hits don't lie around the carrier
  ([figures](../midnight-season-2.md#circles-against-recorded-hits)). Its description says 6 yd, the game data 3.5.
- **Volatile Purge has no circle.** On Normal and Heroic its size depends on the raid's, which no field can say.
- **Texts that disagree with a value**, left alone because descriptions are in review keys: Mutagenic Venom "within 8
  yards" (6), `sever_stacks` 45 s (33), Malignance "up to 60 s" (16), Widow's Kiss "within 50 yards" (40 on Normal).
- **Eternal Venom's texts.** Heroic says "9 stacks kill the player", and the file's header "the player dies at 9"; Mythic
  says "a stack added at 9 kills". Nine is survived on both: the tenth application kills.
- **Guillotine and Grim Guillotine** need 3 players on Normal and Heroic since a
  [hotfix](../midnight-season-2.md#hotfixes), and their rules ask for 5 on every difficulty.
- **Lengths still unmeasured or under ten cases:** Sever's debuff on Normal (9 at 33 s), Guillotine's marker on Normal,
  Grim Guillotine's marker, its healing absorb on Heroic (7 at 180 s), Mother's Wrath's 60 s debuff on Normal (9),
  Desperate Thrash (8 at 6 s) and Volatile Purge's DoT (8 at 12 s) on Normal, Petrifying Sting on Heroic (1).
- **Needs an entry of its own per difficulty:** Soul Sever's `worsens` (Mythic only: the one Heroic hit was no
  larger) and Eclipse Fragment's `missed` (Heroic only).
- **Vitriolic Stasis** (1284588, 1284606; 99% less damage) fits none of the enemy buff kinds.
- **Frontals without an `aim`** ([figures](../midnight-season-2.md#frontals-without-an-aim)), so the replay gives them no
  direction: Water Jet, which would need one that keeps turning while its mark lasts; Shell Spin, whose stuns fit no
  direction; Blighted Sever, whose hits on other players don't confirm the melee target; and Soul Sever, whose tank the
  logs don't name.
- **Merges that need only a pair.** Shifting Protovenom and Turbulent Gusts clear when any two players meet, with no
  total to make, so they have no `merge`: it would call every meeting right and show nothing.
- **Judge Ravenous Feast by its debuff.** On Heroic and Mythic a player fails for any second strike
  (`hits_per_cluster_gt`), also under an immunity. A `hit_while_aura` on Feasted that leaves out immune hits would be
  right; a rule change makes reviews stale, so do it with the next change that does.

## Ula'tek (3492), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3492-ulatek.yaml`, awaiting review. Every pull has coverage `full` and no
`phase_trigger_unmatched`. Failures over the 47 Heroic pulls: Mother's Wrath 13, Unchecked Rage 21, Rattler Slam 10,
Calcified Corpse 19, Circling Prey 12, Desperate Thrash 28, Acidic Expulsion 1; over the 8 Normal pulls
(`1DaN32nvrTFZKBqx` 34-41): Mother's Wrath 6, Unchecked Rage 17, Rattler Slam 2, Calcified Corpse 4, Desperate
Thrash 7, Deadly Venom 69, Toxin Cloud 18; over the 17 Mythic pulls (`brNJh48nDYZMC6kv` 1-17): Deadly Venom 216,
Boiling Venom 201, Caustic Waves 125, Falling Debris 37, Warden's Protection 31, Fester Burst 17, Unchecked Rage 12,
Noxious Shell 8, Noxious Splash 4, Dread Roar 1.

- **Review the failure rules** against those counts. On Normal pull 41 one Deadly Venom cluster fails 17 of 27
  players and the one Toxin Cloud 18 of 27, just before stage two; on Mythic one Deadly Venom cluster fails up to
  15 of 20 (pull 7), and 17 to 19 of 20 players fail it at least once in pulls 1, 7, 12; Boiling Venom (every
  Rawling alive past 25 s, charged to no one) fires 10 to 23 times a pull, 18 in the kill.
- **Fester Burst `within_yd: 27`** rests on a gap from 26.2 yd (the farthest non-blocker hit) to 28.1 yd (the
  nearest Toxic Incubation blocker); a blocker standing closer would be charged.
- **Mythic spawns.** The Ravenous Doomscale's cause is unlogged (pull 13 carried 3 Doomscale Eggs, not 4). Shrieker
  enrages (1315343, 5) need an NPC filter on `enemy_aura_applied`: every Wretch gains the same buff at 50 s.
- **Mythic Toxin Cloud** is a 35-359 ms damage-free debuff (1-9 players at 174 s, 13 pulls); off Mythic until sourced.
- **Damage windows.** Only Rage of the Shackled is one; Spectral Coils (every player hit, many overkill deaths)
  could be. Rage's `expected_defensive_cooldowns: 1` is a guess, and its cast (1286860) and the Venomous Heart's
  (1299526) aren't listed, so enemy Casts miss them; adding them refetches enemy Casts for every pull.
- **Poisonous Bite** has no rule until a source says how long the DoT may stay (`debuff_duration_gt`).
- **Soul Constrictor soakers** (Heroic) are undetected: the debuff is never reapplied and every hit is equal
  (`docs/encounter/failure-rules.md`). Needs positions at impact or a raid plan.
- **Mephitic Thrash** has no rule: equal impacts on everyone, 35 to 60 yd from Gore Rattle, no gap (16 of 661 closer).
- **Mother's Wrath `reach_yd`.** Target distance doesn't split the 13 Heroic failures cleanly; is it the right test?
- **Hits with no enemy cast.** One Circling Prey has none; rules on Ula'tek's casts may change only who is charged.
- **Ingested Venom** (1313529) as the Serpent's Bite soak debuff is the raid's belief; confirm.
- **Unseen on Normal**: Fury Unleashed, Poisonous Bite, Petrifying Sting, a close-in Circling Prey (1M is Heroic's),
  Acidic Expulsion past 1 stack, an uncut Malice. **On Mythic**: Mother's Wrath on the raid, Rattler Slam.
- **Unowned punishments.** 2 Unchecked Rages and 3 Rattler Slams have no aggro holder; they need tank assignments.

## The Coiled Altar (3429), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3429-the_coiled_altar.yaml`: first pass, 35 Heroic, 13 Normal and 12 Mythic pulls.

- **Review the failure rules**: Volatile Venom bystanders (Heroic 701, Normal 452), Axegrinder (568, 337), Normal's
  Despair (123, a ghost reaching its player). `MECHANIC_CAP` (8) cuts failing mechanics from 6 Heroic digests.
- **Mythic Venom Rupture chains** wiped Q2NkYbBfyg7c9x6F 4 (122 s, 8 deaths) and 6 (87 s, 12): a Mutagenic Venom
  carrier touched globules (stacks 60 and 24; 10 or 11 elsewhere). `nearest_carrier` doesn't fit (Rupture clusters
  are the raid-wide DoT; carrier 11.5 and 22.1 yd away): needs an occurrence from a burst of Rupture applications.
- **Mythic thresholds**: Noxious Ground charges 15 to 19 players in every pull past 2 minutes, nearly all in the
  second Fangs (89-107 s); Axegrinder 437 (axes stay). Defiled Ground uses `debuff_duration_gt 3000` on Mythic (15
  failures), as the second Defilement reaches 18 to 20 players briefly. Confirm both against a Mythic plan.
- **Gloombomb** charges bystanders only: carriers in each other's blast go uncharged (Heroic 9 under the old rule;
  planned on Mythic). A 15 yd carrier `range` would charge Mythic's planned stacks. Spirit Erasure stacks peak at 4-7.
- **Mythic unexplained deaths**: fights 3, 10, 11, 12 and 14 end in mass deaths with no logged killing hit (14: 18
  in the intermission at 353-360 s); Deadly Venom (1297422, Environment; 3 hits in 12, 2 rows on Heroic) is in no
  entry. Read as called resets; confirm. Execution and Despair are not seen on Mythic and do not list it.
- **Player-on-player damage**: 104.8M over the 32 pulls that reach Dreadmarch is unclassified, mostly players' DoTs
  (451963, Frost Fever, Virulent Plague, Flame Shock); none hits a player under Dreadmarch. Name the cause.
- **Guillotine soak threshold**: 3 on Heroic and Normal fits every soak since the 2026-09-01 hotfix. Mythic's 5 rests
  on guides (no soak of 3 to 5 logged). One Normal soak of 4 before the hotfix brought Execution and isn't counted,
  since a rule can't depend on a pull's date. Mythic double soaks: two immunities a pull, one real (13, died);
  `hit_while_aura` would need the hit 1283594, which already serves `soak_count_lt`, and to skip 0-damage hits.
- **Tanks**: Normal Sever-stack failures are all in 6xHBTkhGXbL3CdMD (16; a stack outlasts 38 s, 33 s elsewhere).
  Lethal Sever 1301681 (Normal) is in no entry. Soul Sever needs Malacrass's tank (taunts, Dread Bolt, raid plan).
- **Confirm**: Noxious Ground's free tick, Toxic Deluge as avoidable, Fangs' `expected_defensive_cooldowns: 1`, and
  Unworthy's (1312424) trigger. No source yet for Venomfang, Venom Rupture, Corrupted Toxin, Dreadmarch rules.
- **Ghastly Regeneration burn window** spans the whole intermission. Which aura on Zul'jan carries the damage-taken
  increase is unsettled: 1304498 (23 s) would make the real window about 12 s shorter, 1304033 lasts the whole
  intermission. Also unsettled: whether the burn target is Zul'jan or Malacrass (Deathguard cuts his damage taken).

## Kith'ix (3513), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3513-kithix.yaml`, first pass awaiting review; five Heroic pulls (one
kill), one Normal kill and eleven Mythic pulls of one raid (one kill).

- **Judgment calls to confirm**: Extinguish when a tank survives it by a planned immunity or defensive, Dark
  Devastation's 8 s window, Digestive Juices' 3-stack limit (a 3-stack set also wiped), Voidscar hits on the tanks
  placing it, and Overwhelming Fear as a full 6 s rather than an early dispel (needs positions).
- **Mythic Digestive Juices limit of 4** fits one raid's plan (each set's beetles popped together: 3, then 4 in
  every second set, kill included); it fires once in 11 pulls. A raid that pops them one at a time needs a lower one.
- **Mythic Stage Two rests on the kill's 45 s**: Negation's 11.9 s limit (12 s from a guide) and Explosive
  Restabilization on bystanders never fire (tanks cleared Negation in 7.1 and 4.0 s, all 10 hits on the tanks), the
  Mythic expiry explosion is unseen, and Lost Refulgence (1308675) isn't in any Mythic pull, so it stays Heroic-only.
- **Mythic Hatch and Dark Frenzy** charge no one (12 hatched eggs in 4 of 11 pulls; 9 frenzied adds in 3);
  charging the adds' killers needs assignments.
- **Extinguish charges a tank who takes it unprotected while dropping their tank debuff**, which is fine as long as they
  live. If that debuff is Devastated (1304948, to confirm), it charges 11 such hits: 1 Normal, 8 Heroic, 2 Mythic. The
  ID in the rule's `aura_ids` would excuse them, but also a carrier who dies and a non-tank Dark Devastation hit.
- **Normal rests on one 175 s kill.** Digestive Juices' limit of 3 is Heroic's (both sets peaked at 3), and Null Gate's
  rule has one sample. Suffocation, Blood of the Old Ones, Nightfall, Dark Frenzy and Explosive Restabilization never
  came up, so they have no Normal.
- **Suffocation double counts** an unhealed Abyssal Grasp (9 of 21; Mythic 2 of 43). `hit_without_aura` on the Grasp
  with 2 s of grace removes those 11 and 15 others, so it needs an option to skip an application that follows an aura.
- **Heroic Stage Two rests on one pull**: Null Gate rules are unconfirmed; Hatch, Mindsting and Dark Frenzy never appear.
- **Need a source**: Blood of the Old Ones (1308670, 6 killing blows), Nightfall's stack limit, and Eightfold
  Eclipse's `expected_defensive_cooldowns: 1` at the first eclipse; Eclipse Fragment soaks need a raid plan.

## Nek'zali the Soulcoiler (3470), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3470-nekzali_the_soulcoiler.yaml`; 7 Heroic pulls (3 kills), 2 Normal kills,
5 Mythic pulls (2 kills).

- **Review the failure rules**; Latent Cultist (299 Heroic contacts, 81 and 53 per Normal kill, 59 and 28 per Mythic
  kill): is one tick a failure?
- **Log-derived limits to confirm**: Ritual Burn past 5 (a six-Invoke Stage Two passes it with no Amani in the
  well), Hollowing Strikes past 15 (guides swap at 6 to 8; 2 and 1 runs per Normal kill, 2 and 1 per Mythic kill),
  Hungering Pyre under 6 soakers (should scale with size; untested on Normal, where every Pyre had 12 to 14; on
  Mythic it fired 3 times in the kills, on Pyres of 3 and 5 soakers who all lived on absorbs).
- **Mythic Grasping Depths** limit (past 7 stacks, an Echo alive past 35 s) sits in the gap of five pulls (15
  Echoes ended at 22 to 33 s, 6 lasted 37 to 59 s); confirm it with more Mythic raids.
- **Restless Amani reaching the well** has no rule: it logs only a Soulcoil Rite (1288772, whose DoT ticks every
  2 s), and no enemy buff marks it (Gravebound Advance ends without a death 1 to 12 times a pull, not only at the
  well). Normal lacks Ritual Burn, Cremation, Vessel of Awakening and Uncoiled Rage.
- **Possession Barrage** early bursts need positions (its defensive count is a guess); **Soulcoil Well** counts
  include raids walking in to end a lost pull, which the wipe cutoff doesn't always catch.
- **Confirm** the intermission starting on Ritual of Awakening (WCL's transition is 23 s later on Heroic, 21.4 to
  21.5 on Normal and Mythic). No rule yet for Latent Cultist emergence, Essence Rend placement (positions) or
  Corpse Blight stacks.
- **Uncoiling race burn window** is Heroic and Mythic only: Uncoiled Rage never happened on Normal. Add Normal once a
  Normal log shows the enrage. The Drowned Echo window judges the whole raid's held offensives, though only the
  team in the well can reach the Echo.
- **Drowned Echo isn't marked `ends_with_adds`**, though its span is the Echo's life: the intermission cuts one short,
  and nothing tells that end from the Echo's death.

## Entombed Sentinels (3445), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3445-entombed_sentinels.yaml`, first pass awaiting review. Failures, Heroic:
Blood Venom 549, Living Venom 287, Deadly Venom 60, Dominance 28, Burst 22, Miasma 9, Noxious Blast 9, Injection 2;
Normal (2 kills): Noxious Blast 6, Dominance 5, Miasma 1, Deadly Venom 1 (no damage); no Living or Blood Venom or Burst
(toxins cleared). Mythic (29 pulls): Blood Venom 472, Living Venom 337, Deadly Venom 144, Dominance 46, Protovenom
Eruption 42, Burst 30, Noxious Blast 21, Miasma 10, Berserk 5, Injection 0; the kill: Blood Venom 35, Living Venom 33,
Deadly Venom 2, Dominance 2, Noxious Blast 1.

- **Review the thresholds**: Blood Venom `hits_per_cluster_gt 1` (is crossing pools part of the fight?) and Miasma
  `soak_count_lt 8`, Heroic-derived (Normal splits ~3M, not 4.4M; its one failure, 4 hit, killed 3); needs group sizes.
- **Mythic Miasma `soak_count_lt 6`** is set from deaths, not a plan: of 101 eruptions on groups of 10, 8 or more hit
  killed nobody, 6 or 7 killed 2 in 14, 5 or fewer killed 12 in 9. Heroic's 8 would count 23.
- **Mythic Protovenom Eruption blame `max_yd: 10`** is chosen from the logs, not a guide: of 42 eruptions, 23, 30, 40
  and 40 find a carrier at 5, 8, 10 and 15 yd (median distance about 4 yd). The charged carrier was hit by the same
  eruption in 39 of 40, all 12 between 7.8 and 9.7 yd included. Confirm the eruption radius.
- **Mythic Protovenom holding.** No rule for a carrier who keeps Shifting Protovenom (1296880): median 2.2 s, 8.9 s at
  most on the kill, 10 deaths to its DoT. `debuff_duration_gt 10000` would count 35, but 15 are carriers who died
  holding it (WCL leaves the debuff open until a resurrection or the pull end); 20 were held alive. Needs the rule to
  end a hold at the carrier's death.
- **Mythic Deadly Venom** counts 14 and 5 on the two resets under 30 s (4jz8Y92Mp1RDHyc3 fights 7 and 38), ticking from
  2 s in. `phases` can't skip them: the first stage also holds 36 failures of real pulls (22 to 43 s in, and a tick
  about 2 s in on 9 more pulls). Review whether venom during a deliberate reset should count.
- **Unowned failures.** Noxious Blast needs droplet assignments; no blame option names Injection's debuffed tank. No
  rule yet for Toxic Droplets (Mythic deaths come on the first hit as often as later, so no count limit shows),
  Clinging Murk, Blighted Blood (dispel timing disputed) and the marks (no limit given).
- **Not in the logs**: Empowering Slam's bonus (no enemy buff), Living Venom's trigger, Ula'tek's Dominance's range and
  effect (its rule counts the buff; the Sentinels stood within 15 yd at about half its samples), Helical Toxins'
  starting stacks. Contaminate's `expected_defensive_cooldowns: 1` is a guess.

## Nymrissa Wavecaller (3379), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3379-nymrissa_wavecaller.yaml`, first pass awaiting review, from one Heroic
and two Normal kills and the Mythic pulls RJ9DPTcaNWL2t1dh 12-23 (11 wipes, kill 23). Normal failures: Whirlpools 25
and 5, Bites 4 and 0. Mythic kill: Whirlpools 2, Bites 7, Water Jet 5, Jet stacks 1, Orb touches 6; wipes:
Berserkers 1 to 5 in five, Shatter 1 in two, Water Jet 1 to 11, Jet stacks 0 to 3, Orb touches 1 to 9.

- **Unseen on Heroic and Normal, so no IDs there**: Berserkers' Pulsing Tides and Shatter (Mythic-only entries,
  1271380 and 1313456). Wavecaller's Might and Unending Tides are unseen everywhere (no enrage in the 432 s kill).
- **Past the wipe cutoff**: Mythic Pulsing Tides and Shatter often are (fight 20's Shatter 130 s, cutoff 118 s).
- **No Frostscale rule**: its own Waterfog Shield (1273091) lasts 8.5 to 35.8 s in the kill, as long as in the
  wipes, and no Frostscale death is logged, so no duration separates a failure; Waterfog Shield on Shorerunners
  (1273150) counts adds alive (83 in the kill, the most). The Orb touch rule's 1 s is a guess (gaps have no break).
- **Mythic Wild Bite stacks**, so `aura_applied` counts DoTs opened (7 in the kill) rather than bites.
- **No rule yet** for Frost Orb stacks (Heroic `debuff_stacks_gt 2` gives 4: is 3 the limit? Mythic soakers reach 5,
  once 6; Normal orbs refresh, never stack) or Lingering Frost, which needs to excuse the soaker's own patch or a
  tick limit.
- **Blame**: Iceblade Flurry past 6 stacks (Heroic 1, Normal 4 and 1) charges no one, though the other tank should
  have taunted; whether Wild Bite on a tank knocked into the water is that tank's error is for a reviewer.
- **Guesses**: Abyssal Rain's and Pop!'s defensive counts, and what Pop!'s zero hit marks. Repeating phases on the
  Alluring Bubble and Swirling Whirlpools casts could split the single phase's ~110 s cycle.

## Vashnik the Malignant (3455), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3455-vashnik_the_malignant.yaml`, first pass awaiting review, from three Heroic
and two Normal kills and 18 Mythic pulls (one kill). Failures (Heroic; Normal by kill; Mythic kill, 17 wipes): Froth
177; 119, 60; 43, 328, Wave 221; 147, 122; 37, 330, Burst 28; 61, 9; 15, 57.

- **Congealing Bolt's debuff (1305833) has no `lasts_s`.** In one stored Mythic pull, of those no dispel or death
  ended, 156 ran 5 s, 27 4 s and 41 3.25 s after their last stack gain. Until what sets the length is settled it isn't
  authored, so the replay counts its age up and never says it ran out. Author it once it is.
- **Plague Froth and Wave may overcount.** Most Froth failures are a bystander's first tick, within 1.5 s of the
  debuff going out (Heroic 139 of 177, Normal 139 of 179, Mythic 256 of 371 and 34 of 43 in the kill); skipping it
  needs a rule option that ignores an occurrence's first N ms. Normal Froth fails 24 and 20 of 25 players, Wave all 25
  in both kills; the Mythic kill 18 and 15 of 20. Wave (healed through) may not be a failure at all.
- **Who left a Malignant Totem standing** isn't logged: totem deaths are bare Threat rows and `cast_completed` charges
  no one, so blaming the wave carriers needs a blame on cast rules and totem positions.
- **Mythic Deadly Venom** (1297338) charges 46 hits in 12 wipes, none in the kill, 3 to 26 s before the pull ends (one
  at 66 s), every player hit then dying: likely players leaving a lost pull. The hits lie in one patch at the room's
  edge, 4 to 43 yd from Vashnik, so `range` from Vashnik can't isolate it; whether to count it at all is open.
- **Mythic Exploding Infection stacks** (to 13 in the kill, none on Heroic): a rule on stacks reached before the
  dispel would need the dispel row and the stack together.
- **Stygian Burst blame.** 20 of the 72 Mythic failures are tanks hit by carriers in melee, where the carrier may be at
  fault. `per_cluster` with `nearest_carrier` (8 yd: 61 of 75 bursts blamed) also charges the 21 bursts that hit only
  infected players and loses the count per player hit; it needs an option judging only bursts that hit a non-carrier.
- **Staggered dispels and add kills** (Exploding Infection, Burning Venom deaths) need a rule kind for two occurrences
  closer than a limit; Caustic Surge has no stack counts (nor a DoT on Normal), so `debuff_stacks_gt` can't see it.
- **Living venoms burn window splits** in five Mythic wipes: a Burning Venom alive but hitting no one for 18 to 33 s
  ends its set early and opens a short second occurrence (between-set gaps are 18 s), and no aura spans a venom's life.
  It numbers every later set one ahead of its Imbibe. The burn windows view gives both occurrences no length and
  compares no later number with another pull's; joining them in the records changes `encfile_hash`.
- **Unconfirmed**: unsoaked Bile (1282616), Virulent Fumes and Congealing Bolt (not in the Journal), Imbibe's cooldown
  count, how Normal's Siphon Blood picks targets, infected players per Imbibe (2 to 6 on Normal). Unseen: Blood fountain
  on Heroic and Mythic, Clotting Venom damage and Malignant Burst on both, Malignant Catalyst and Catalytic Bile on Normal.

## The Lost Explorers (3497), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3497-the_lost_explorers.yaml`, first pass awaiting review, from four Heroic
pulls (three kills), two Normal kills and 29 Mythic pulls (two kills); counts and unseen abilities are in its comments.

- **Phases don't name the tortollan**: later Commands share `gathering_then_command` on every difficulty, since
  the feed order varies; naming them needs phases matched in any order (WCL phases 2, 3, 4 tell them apart).
- **Mythic Splinters (1312853) has no rule**: each stomp stacks the whole raid. A stomp's top stack was 4 on 42
  stomps and 5+ on 12 (one in a kill); Splinters killing blows within 6 s follow 2% of stomps at 1 to 2 stacks, 12%
  at 4 and 27% at 5, with no clear limit. `debuff_stacks_gt 4` would fire 0 to 2 a pull, charged to no one.
- **Review**: Shell Spin charges the target (7 of 32 Heroic casts), 20 to 21 players a Normal kill and 2 to 23 stuns
  a Mythic pull; Aftershock `hits_per_cluster_gt 0`, Shredding Shards past 7, Blink Nova's cooldowns; Relic Rupture
  charges no one (no plan). The Frostfire rules never fired on Mythic (15 volleys, no Elemental Explosion),
  and that a carried debuff of the same element sets one off rests on one Normal volley and the Journal.
- **No rule yet** for Mighty Thud (no failed leap, not a damage window; 16 Mythic killing blows), Steady Strikes,
  Splinters, Spreading Flames (149 Mythic hits in 14 wipes, none in the kills; the fire spreads, so no fixed range),
  Concussive Blast (7 Mythic hits), Hoji's Shadow Breath (one Normal kill). United Defense (1297646) is on all three
  tortollans in every kill: no failure.
- **Needs more logs**: Fishy Feedback, Haunting Spirits (1310561, from the Environment: deaths follow it on all three;
  on Mythic 210 debuffs in 22 wipes, none in the kills, beside 198 killing blows with no ability), Blink Nova
  placement (median Mythic hit falls smoothly, 714k on the mark to 474k past 45 yd: no edge for a range); Normal
  lacks Final Ascension, Aftershock, Spreading Flames, Smashing Shovel.

## Sszorak (3420), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3420-sszorak.yaml`, first pass awaiting review, from 24 Heroic pulls (three
kills), 4 Normal pulls (two kills) and 13 Mythic pulls of one raid (one kill).

- **Virulence chains** charge the victims: 24 and 32 burst hits (12 and 13 deaths) in two pulls began when one
  Virulence ended early in the stack (a death, a dispel). `debuff_duration_lt` (4 s) gives 62 failures, all charged
  to no one: every early end came 16 to 58 ms from its carrier's death, and each victim adds one. Charging the
  chain's first early end to its carrier needs another death decision.
- **Tempest charges nearly everyone** on Heroic (15 to 24 players a pull) and Normal (23 to 25), not Mythic (3 to
  19). Decide whether every contact counts or only repeated ones (`debuff_stacks_gt`; stacks reach 2 to 7 a pull).
- **An early Viscous Cyst pop** counts only in `p1` (9 Heroic, 2 Normal, 1 Mythic): a pop just before a later
  intermission can't be told from the planned spare just after the previous one (`[p1, loop]`: 15 on Mythic).
- **Review** Crosswinds bystanders on Normal: 38 in 4 pulls, 18 of them in the Crosswinds about 116 s in.
- **Review** Ravage: WCL writes a targeted cast row per player hit, so the tank may be charged (1 to 8 a Normal pull).
- **Review** Turbulent Gusts' 4 s limit (an immune partner?): 36 of 261 Normal debuffs end at 3.45 to 3.51 s, and
  16 of 319 Mythic ones at 4.4 to 4.5 s, just past it (39 over 4 s; 15 in one pull).
- **Review** Caustic Residue on Mythic: 219 of 375 stays are one tick, and the kill charges all 20 players (53
  stays); `hits_per_cluster_gt: 1` would charge 3 to 15 a pull.
- **Not covered:** cyst placement (positions; Surge's `expected_defensive_cooldowns: 1` is a guess) and intermission
  blow-offs (no log row). Caustic Claws and Residue have no Normal rows, so stay Heroic and Mythic.

## The Twin Fangs (3421), Heroic, Normal, Mythic

`config/encounters/53-the_venomous_abyss/3421-the_twin_fangs.yaml`, first pass awaiting review, from 12 Heroic pulls
(three kills), 7 Normal pulls (two kills) and 17 Mythic pulls (one kill).

- **Ravenous Feast double soaks** (Heroic) include planned immunity soaks (immune hits still apply Feasted) and a tank's
  survived double soaks (needs a hit-type filter or raid plan); undersoaks need a second rule: all 9 strikes soaked by 1
  to 3 players killed one or more of them, 4 of 9 soaked by 4, and only Mythic's 4 is sourced (hotfix of 2026-09-01).
  Normal has no rule. Mythic keeps the rule but it never fired (39 Feasts, 4 to 8 per strike); no strike was
  undersoaked.
- **Visceral Burst (Mythic)** counts once per completed recast of a Broodling left alone (up to 3; 38 over 17
  pulls); a per-Broodling count needs casts grouped by caster. Rouse the Brood's cast isn't fetched.
- **Mythic gaps:** Tainted Burst (an unspent Tainted Blood fount) never happened, so it has no ID or entry; Sanguine
  Storm charges up to 16 hits (10 players) in the kill, so review whether every impact is avoidable on Mythic.
- **Review the thresholds.** Coiling Ichor has no rule: bystanders stand a median 8 yd from a marked player and
  about 5 a set are still hit after 2.5 s (16 players in the kill), so no range or delay isolates a mistake.
  Uncoiled Wrath's 10 s limit is a guess between the kills' 8.3 and 13.3 s. Vile Flood counts every tick (`value: 1`
  would allow the early crossing guides advise); tanks may not dodge Stir the Depths, Deadly Venom and Vile Flood.
- **Out-of-reach hits** (Spittle, Bolt) also charge non-tanks the bosses turned to as the raid died; unsoaked globules
  and Stone Breakers (14 on Normal) go to no one until a raid plan.
- **Skipped Ravenous Feast soaks aren't judged.** On every difficulty each player should soak one to drop a stack; living
  players with a stack skipped 40 of 396 on Normal, 48 of 847 on Heroic and 18 of 673 on Mythic.
- **Unchecked:** Stone Breaker's stack rule fired once on Normal and once on Mythic; no Submerge start before
  Sanguine Storm, Caustic Rain or Normal Sanguine Storm pools in the logs; Flames of Ula'tek (1310287, from Vexhul)
  on 2 Normal wipes is unexplained (17.6% of RzFgvG7xV1AHLXh6 9's damage taken: coverage partial); Stir's cooldown
  count is a guess.
