# Midnight Season 2: encounter data

Measured and sourced values behind the encounter files of The Venomous Abyss
(`config/encounters/53-the_venomous_abyss/`), over the stored pulls. What each is for is in the general docs
([README.md](README.md)); open work is in [its follow-ups](follow-ups/venomous-abyss.md). Game data is from build
12.1.7.71586, as of 2026-12-24.

Two more files hold the rest of the season's evidence: [what the recorded nights
show](midnight-season-2-recorded-nights.md) and [what positions show](midnight-season-2-positions.md).

## Hotfixes

What Blizzard changed after release that the replay or a failure rule depends on, paraphrased from its official hotfix
notes. A pull from before a date played by the older values. A change holds only for the difficulties its note names;
"all" means it names none. Dates are the notes' own (US); other regions can be a day later.

Notes: [Aug 13 to Oct 6](https://worldofwarcraft.blizzard.com/en-us/news/24296142/),
[Oct 13 to Nov 24](https://worldofwarcraft.blizzard.com/en-us/news/24307310/),
[Dec 2 to Dec 21](https://worldofwarcraft.blizzard.com/en-us/news/24315749/) (nothing relevant), as of 2026-12-26.

"In the files" says where the value is; `was` is the replay field for a changed value
([replay-fields.md](replay-fields.md#values-a-hotfix-changed)).

| Date (2026) | Boss | Mechanic | Difficulties | Change | In the files |
|---|---|---|---|---|---|
| Aug 20 | Vashnik | Stygian Burst | all | Hit a larger area than meant; no size given | No size is written |
| Aug 20 | Ula'tek | Volatile Purge | N, H | Radius shrinks as the raid grows, from 10 to 30 players | No size is written |
| Aug 25 | Nymrissa | Chilling Frost | all | Lasts 1.5 s less | `was` |
| Aug 25 | Nymrissa | Shatter | all | A Frost Orb goes off after 40 s, not 30 | None |
| Aug 25 | Coiled Altar | Sever's debuff | all | Lasted longer than meant | `was` |
| Aug 25 | Twin Fangs | Greasy Hatchling | all | Lasts 35 s, not 20 | None |
| Aug 25 | Coiled Altar | Veil of Twilight | N, H | Absorbs 15% less | None |
| Aug 25 | Ula'tek | Serpent's Bite | all | Needs fewer players | No rule counts them |
| Sep 1 | Twin Fangs | Eternal Venom | M | The tenth application kills; the older count isn't given. Immunities no longer stop stacks past it | `stack_limit`, `was` |
| Sep 1 | Twin Fangs | Ravenous Feast | M | Needs at least 4 players | No rule counts them |
| Sep 1 | Nymrissa | Frost Orb's debuff | all | Lasts 12 s, not 16 | `was` |
| Sep 1 | Coiled Altar | Guillotine, Grim Guillotine | N, H | Need at least 3 players | The rules ask for 5 |
| Sep 1 | Sszorak | Raging Crosswinds | N, H | Marks fewer players | None |
| Sep 2 | Ula'tek | Soul Constrictor | M | Lasts 5 s; the older length isn't given | `was` |
| Sep 15 | Coiled Altar | Wail of Terror | H, M | Casts for 12 s and 10 s | None |
| Sep 15 | Sszorak | Caustic Claws | H | Leaves no pool | None |
| Sep 15 | Ula'tek | Putrid Membrane | M | Lasts 30 s, not an hour | `was` |
| Oct 6 | Ula'tek | Blight Vein | H, M | Lasts 4 s, not 6 | `was` |
| Oct 13 | Coiled Altar | Virulent Mutation, Mutagenic Venom | all | Radius 6 yd, not 8 | `radius`, `was` |
| Nov 5 | Entombed Sentinels | Blood Venom | H, M | Smaller pools; on M they last 2 min, not 5 | None |
| Nov 6 | Vashnik | Malignance | M | Lasts 16 s | `was` |
| Nov 6 | Ula'tek | Putrid Membrane | M | Lasts 20 s | `was` |

### What the logs show

`scripts/data/measure_debuffs.py --nights` prints each length per night. The nights on either side of a date agree with
the notes:

| Debuff | Before | After |
|---|---|---|
| Chilling Frost, Normal | 7.5 s (16 of 18, Aug 20) | 6 s (10 of 12, Aug 25) |
| Sever's debuff, Normal | 45 s (13 of 17, Aug 20) | 33 s (9 of 9, Aug 25) |
| Blight Vein, Heroic | 6 s (84 of 84, Oct 1) | 4 s (130 of 130, from Oct 6) |

- **Eternal Venom on Heroic** has no note. All 41 of its kills, on three nights from Sep 3 to 22, came on a hit at 9
  stacks. Nor has Normal, where a hit at 10 bursts instead (33 of 33, on Aug 18 and 25).
- **Only the older value is recorded** for Frost Orb on Normal and Heroic, and for Malignance and Putrid Membrane on
  Mythic: the newer one is the note's.

## Frontals

### Stated shapes

| Boss | Frontal (logged ability) | Angle or width | Range (yd) | Stated on |
|---|---|---|---|---|
| Nymrissa | Water Jet (1281951, hit 1271458) | width 12 | 60 | 1280320, triggered by 1258901 (which states cone 10, width 60, no radius) |
| Sszorak | Ravage (1277002) | 60° | 30 | 1277007 |
| Sszorak | Mutilate (1277027) | 70° | 30 | 1277031 |
| Sszorak | Virulence (burst) lines (1300089) | not found | not found | |
| Twin Fangs | Corrosive Spit (1291478) | not found | not found | area trigger |
| Twin Fangs | Vile Flood (1294293) | not found | not found | area trigger |
| Coiled Altar | Sever (1299684) | 60° | 35 | the same spell |
| Coiled Altar | Blighted Sever (1307292) | 60° | 45 | the same spell |
| Coiled Altar | Soul Sever (1286620) | 60° | 45 | the same spell |
| Nek'zali | Soul Transfer beam (hit 1295085) | width 15 | not found | 1292248 |
| Ula'tek | Desperate Thrash (1305709) | 90° | 28 | the same spell |
| Ula'tek | Toxic Incubation stream (hit 1299919) | width 8 | 300 | 1299762 and 1299763, linked to the hit by name only |
| Lost Explorers | Shell Spin (1296062) | not found | not found | three area triggers (1296070) |
| Lost Explorers | Shadow Breath (1308238) | 45° | 15 | the same spell |
| Kith'ix | Venom Roar (1302884) | 60° | 60 | the same spell |
| Vashnik | Plague Wave lines (1295798) | not found | not found | |

Hit distance and angle hold on each difficulty that casts them: farthest hit on Normal, Heroic and Mythic for Sever 51,
34 and 33 yd, Blighted Sever 31, 37 and 41, Soul Sever 39, 40 and 44, Desperate Thrash 19, 8 and 28, and Venom Roar 60 and 38
(Heroic, Mythic). The share of hits inside the angle is 90 to 100% on every one but Blighted Sever on Heroic (37 of 45).

Entombed Sentinels has no frontal. Nek'zali's and Ula'tek's beam and stream, and the two lines that burst from
players (Virulence, Plague Wave), are not casts aimed at a player.

### Agreement with recorded hits

For each recorded hit (ticks left out), the player's distance and bearing from the caster, against the caster's facing
in the raw page row nearest the hit (within 1 s; the direction in raw x/y is `-facing / 100` radians). "Inside" is the
share of hits within half the angle, or half the width, of that facing. All stored pulls, all difficulties.

| Frontal | Hits | Inside | Farthest hit (yd) | Stated range |
|---|---|---|---|---|
| Mutilate | 2701 | 98% | 99.9% within 30 | 30 |
| Ravage | 276 | 97% | 99% within 30 | 30 |
| Soul Transfer | 55 | 95% | 37.4 | none |
| Sever | 325 | 87% | 34.0 | 35 |
| Desperate Thrash | 91 | 78% | 27.5 | 28 |
| Blighted Sever | 75 | 72% | 41.4 | 45 |
| Soul Sever | 132 | 71% | 44.4 | 45 |
| Water Jet | 260 | 71% | 77.0 | 60 |
| Venom Roar (two hit IDs) | 115 | 62 to 65% | 59.8 | 60 |
| Shadow Breath | 71 | 28% | 14.9 | 15 |

- **The ranges hold.** For the cones the farthest hit sits at or just under the stated radius. Under 1% of Mutilate's
  and Ravage's hits lie beyond it (up to 70 and 90 yd), and Water Jet reaches farther than its stated 60.
- **Mutilate and Ravage confirm the angles.** 99% of Mutilate's hits are within 37° of the facing, against a half
  angle of 35°; of 2,714 times a cast missed a living player, only twice was that player inside the cone.
- **The logged facing is not always the cone's direction.** For the other rows many hits lie well outside, some
  behind the caster.

### Other directions

The facing above is already the facing at the cast's finish: the hits land with the finishing row. A stale sample is
not why it misses: samples at most 50 ms before the finish fit no better (Sever 92%, Blighted Sever 72%, Soul Sever
71%, Desperate Thrash 79%, Venom Roar 58%).

- **Shadow Breath points at the marked player** (debuff 1308214): 96% of its 71 hits are within 22.5° of the line from
  Hoji to that player, against 28% for facing.
- **Ravage and Mutilate:** the line to the finishing row's target fits as well as facing (97% and 98%).
- **The tank frontals point at the caster's melee target.** Aim: from the caster to where the target of its last melee
  swing (within 8 s before the finish) stands at the finish, between that player's position samples.

| Frontal | Casts aimed | Hits inside | Facing, for comparison | Hits on other players inside | Players not hit inside, per cast |
|---|---|---|---|---|---|
| Sever | 265 of 271 | 96% | 87% | 72% of 47 | 0.06 |
| Venom Roar | 62 of 63 | 95% | 66% | 79% of 19 | 0.02 |
| Desperate Thrash | 66 of 71 | 93% | 78% | 73% of 22 | 0.03 |
| Blighted Sever | 50 of 52 | 87% | 72% | 50% of 18 | 0.10 |

- Most casts hit only the melee target, so "Hits inside" is mostly that player; the last two columns test the cone.
- For Desperate Thrash, on the 56 casts (of 71) where the first swing after the cast goes to the same player as the
  last one before it, 96% of hits are inside.
- The first swing after the cast alone is no guide on Sever (33%), where the tanks swap.
- Soul Sever's caster never melees, so this gives it no aim.

### The angle itself

Where a cast hit two or more players, some cone of the stated angle from the caster usually holds them all: Sever 33
of 35 casts, Blighted Sever 8 of 12, Soul Sever 18 of 19, Desperate Thrash 11 of 11, Venom Roar 9 of 11, Ravage 19 of
21, Mutilate 265 of 270. Nearly every exception has a hit within 5 yd of the caster. The angles and the caster's
position hold; the direction was what was wrong.

### The logged facing against the player hit

The angle between the caster's facing at the finish and the player hit, over casts that hit exactly one player, in the
480 local pulls. The last column measures to where that player stood when the cast started instead:

| Spell | Difficulty | Casts | Median | p75 | p90 | Median, from the start |
|---|---|---|---|---|---|---|
| Ravage | all | 260 | 0.3° | 0.4° | 1.1° | |
| Sever | all | 249 | 0.6° | 7.5° | 14° | 0.3° |
| Soul Sever | Normal | 13 | 0.2° | 0.5° | 0.6° | 0.2° |
| Soul Sever | Heroic | 42 | 8.2° | 65° | 155° | 5.5° |
| Soul Sever | Mythic | 24 | 1.8° | 13° | 20° | 1.0° |

The share of all recorded hits that lie inside the cone the game data gives the spell, turned to the caster's facing
within 1 s of the hit: Mutilate 98%, Ravage 97%, Sever 87%, Desperate Thrash 78%, Blighted Sever 72%, Soul Sever 71%,
Shadow Breath 28%.

- **It holds for Ravage and Mutilate.** Ravage passes both measures; Mutilate was measured only by the cone.
- **Sever: usually, not always.** The typical cast points at its target, but a quarter are 7.5° or more off and 13% of
  hits fall outside the cone.
- **It does not reliably give the aim of Soul Sever**, nor of Blighted Sever, Desperate Thrash or Shadow Breath.
- **The facing logged at Sever's and Soul Sever's finish is an old one**: it fits where the player stood when the cast
  started better than where they were hit. The cone itself follows Sever's melee target, whose place at the finish
  holds 96% of hits ([above](#other-directions)), so draw it from that and not from facing. Heroic
  Soul Sever stays unexplained: in 37 of its 59 casts the finish facing points within 1° of no player's place at the
  start.

### Which way they point

Figures are from 480 stored pulls; what the columns mean is in [replay-aims.md](replay-aims.md).

| Frontal | Casts that tell | Others hit: inside from the start, from the finish | Inside and not hit: start, finish | `turns` |
|---|---|---|---|---|
| Ravage | 77 | none hit | 225, 0 | follows |
| Mutilate | 219 | 41 and 2,112 of 2,158 | 54, 2 | follows |
| Sever | 12 | 0 and 5 of 6 | 43, 0 | follows |
| Venom Roar | 15 | 0 and 5 of 5 | 13, 0 | follows |
| Desperate Thrash | 14 | 0 and 6 of 6 | 28, 0 | follows |
| Shadow Breath | 26 | 7 and 34 of 36 | 9, 2 | follows |
| Corrosive Spit, as a 20° cone | 218 | 2 and 21 of 26 | 934, 92 | follows |
| Blighted Sever | 4 | 0 and 2 of 2 | 22, 0 | null |

- **No difficulty differs.** Every one with a telling cast points the same way, though some have few alone (Sever: 1
  Normal, 6 Heroic, 5 Mythic). Heroic Desperate Thrash is in the recorded fixtures only.
- **Ravage and Mutilate turn until the last moment.** Where the target moved 8° or more in the last 0.6 s (87
  casts), the final facing fits their place in the last 0.1 s best.
- **A caster that stops turning says nothing about its cone.** In all 12 recorded Desperate Thrashes with facings during
  the cast, the add turns to its target within 32 ms of the start and then never moves, while the hits follow the target.
  Facing alone would call it, and Sever, a frontal that locks.

### Aims checked against who was hit

| Frontal | `aim` | Casts aimed | Hits inside its cone | On players it wasn't aimed at |
|---|---|---|---|---|
| Ravage (60°) | `facing` | 286 of 286 | 310 of 319 | |
| Mutilate (70°) | `facing` | 286 of 286 | 2,824 of 2,878 | |
| Sever (60°) | `melee_target` | 270 of 286 | 302 of 308 | 32 of 38 |
| Venom Roar (60°) | `cast_target` | 64 of 65 | 79 of 84 | 15 of 20 |
| Desperate Thrash (90°) | `melee_target` | 82 of 91 | 94 of 97 | 13 of 16 |
| Shadow Breath (45°) | its mark | 31 of 32 | 68 of 72 | 43 of 47 |
| Corrosive Spit (a line) | its mark | 426 of 445 | 461 of 471 in 20° | 56 of 66 |

The mark and the cast's target of a Corrosive Spit are the same player in all 445 casts; only the mark says so from the
start.

Requiring the melee swings before and after a cast to agree would keep 84 Severs instead of 270, no better aimed (97% of
hits inside either way).

### Frontals without an aim

- **Water Jet** is aimed at the tank its debuff marks, but the mark comes with the finish and the jet turns with them
  for the 6 s after it: of 33 hits on others once the tank had moved 20° or more, 32 lie within 6 yd of the line to
  where the tank stood at that hit and 6 of the line at the finish. One settled heading would be wrong.
- **Shell Spin**'s stuns lie in every direction from the caster, whoever the cast names.
- **Blighted Sever and Soul Sever**: the first has 11 of 20 hits on other players inside its cone; the second's caster
  never melees and its facing misses ([above](#other-directions)).

### Facing before the finish

The line to the caster's melee target, in degrees from the final facing (median and 90th percentile):

| | At the start | Halfway | 0.5 s before the finish | Casts with a melee target |
|---|---|---|---|---|
| Ravage, half its cone 30° | 9 and 31 | 1 and 14 | 0 and 5 | 82 of 286 |
| Mutilate, half its cone 35° | 83 and 118 | 37 and 84 | 1 and 23 | 73 of 286 |

Nothing in the log tells the two apart, so a rule for both would be wrong for Mutilate until the last moment. The last
facing logged before the finish is worse: 60 and 149 for Ravage, 106 and 164 for Mutilate.

## Sizes that differ by difficulty

None of the frontals' do. Among the files' other abilities, of sizes under 100 yd:

| Boss | Ability | Normal | Heroic | Mythic | Stated on |
|---|---|---|---|---|---|
| Sszorak | Raging Crosswinds (hit 1285616) | 6 | 6 | 8 | 1285443, which triggers the hit |
| Coiled Altar | Widow's Kiss (1283623), Death's Embrace (1299396) | 40 | 50 | 50 | the same spell |

## Circles, against recorded hits

How far players without the debuff stood from the nearest carrier when it hit, by whether it hit them. Positions are
interpolated between samples at most 0.6 s apart; hits (p95, farthest) by difficulty.

| Circle | Stated (yd) | Normal | Heroic | Mythic |
|---|---|---|---|---|
| Raging Crosswinds | 6, 6, 8 | 31 (5.7, 6.3) | 42 (6.0, 6.3) | 8 (4 of 4 hit at 7 to 8, 1 of 21 at 8 to 9) |
| Plague Froth | 4.5 | 273 (4.6, 7.0) | 309 (4.4, 5.1) | 457 (4.6, 5.6) |
| Gloombomb | 15 | 23 (14.5, 14.9) | 65 (14.9, 15.2) | 15 (15.0, 15.0) |
| Guillotine | 9 | 115 (8.8, 10.8) | 622 (6.4, 8.7) | 121 (5.8, 7.4) |
| Grim Guillotine | 9 | not cast | 85 (8.4, 9.2) | 44 (8.4, 9.6) |
| Unstable Miasma | 7.5 | 145 (5.9, 7.0) | 586 (6.2, 7.6) | 721 (6.5, 7.7) |

- **Volatile Venom (5) and Mutagenic Venom (6, Mythic only)** pulse while carriers move, so some hits lie far out, but the
  share of players hit falls off at the stated size on every difficulty: Volatile Venom from 37 to 8% on Normal, 48 to
  6% on Heroic and 53 to 8% on Mythic past 5 yd, Mutagenic Venom from 34 to 6% past 6.
- **Cremation (4)**: 46% of players 3 to 4 yd from an ending Slithering Flame are hit on Heroic and 47% on Mythic,
  against 4% and 2% at 5 to 6.
- **Null Gate (5)**: no bystander has been hit, and none stood nearer than 7.6 yd.
- **Stygian Burst has no circle.** The tables state 3.5 yd around a point up to 2 yd from its target, and its hits are not
  around the carrier: on pulls from after its [hotfix](#hotfixes), 35% (Heroic) and 19% (Mythic) of players 3 to 5 yd
  away are hit, and hits go on past 20 yd. Where the carrier stood 2 to 3 s earlier fits better, but no distance divides the two.

## Soaks and merges

- **Missed orbs.** Toxic Droplets taken and missed together make the same number in 127 of 140 Mythic casts and 58 of 70
  Heroic ones, and 21 of the other 25 began under 30 s before the pull ended.
- **Standing near a landing proves nothing.** At Catalytic Bile's landings as many players stood within 4 yd (121) as a
  second before them (119).
- **An orb read from its debuff can be missing.** 44 of 414 Mythic Frost Bursts had no Frost Orb row within 250 ms.
- **`max_players` holds** for Stone Breaker: 22 of 346 landings hit more than one player. It is left out for Toxic
  Droplets, Caustic Globule, Heroic Catalytic Bile and Eclipse Fragment, whose orbs can land together.
- **`worsens` is left out on Normal** for Mutilated Gash, since the raid takes both Mutilates of a pair with it, and for
  Feasted, which adds no Feast damage.
- **Planned hits.** Stone Breaker's three slams build to 3 stacks, and only a fourth counts.
- **Immune hits.** 12 of the 34 Heroic Feast hits on players with Feasted were immune.
- **Merges.** Helical Toxins, in the Entombed Sentinels' intermission, is the one merge debuff: 2,045 of them in 45 pulls.
- **Turned players.** All but 4 of the 951 crowd controls on players in the stored pulls are on The Coiled Altar.

## Hits after an aura ends

Behind `grace_ms` and `min_age_ms` ([failure-rules.md](failure-rules.md)), over the stored pulls, for hits on players
whose aura had ended at most 1.5 s before:

- Water Jet's tank hits land up to 52 ms after the mark, Mythic Raging Crosswinds blasts up to 34 ms and Heroic
  Gloombomb up to 86 ms. None land between 100 and 1,500 ms.
- Mutilate's gash is applied by the hit itself: 827 of 828 Mythic first hits land with the soaker's own new gash, age 0.

## Stacks on a boss holder

The rules behind the shares in [burns-and-tanks.md](burns-and-tanks.md#the-holder-share):

| Share on a pull | Rules |
|---|---|
| 14% at most | Ritual Burn, Digestive Juices, Acidic Expulsion, Soul Sever, Grasping Depths |
| 50% or more on every pull | Dripping Fangs, Bloodvenom Injection, Envenomed, Iceblade Flurry, Shredding Shards, Hollowing Strikes |
| 25% or more on every pull | Sever, Blighted Sever, Ravage, Water Jet |
| Under 25% on some | Stone Breaker (3 of 30 pulls), Devastated (6 of 13) |

## Burn windows

- The one window marked `ends_with_adds` is Vashnik's `living_venoms`; Imbibe opens each of its sets (`opens_with`).
- Critical: Ula'tek's Venomous Heart (the fight's dedicated burn) and Kith'ix's last Eightfold Eclipse (a lethal
  raid-wide mechanic).
- Kith'ix's intermission ends when Exhausted (1307662) lands on Lady Liadrin (268181), an apply the first time and a
  stack after (`pLJz7kf2P1a4xVcR:13`, `GaxN3yPwk4YQ16D7:9`).

## Stack limits

The game data's value matches every limit measured: Eternal Venom (1290336) 11 on Normal and 10 on Heroic, Nullify
(1308875) 6, 5 and 3. Eternal Venom has no Mythic value of its own there, though the tenth stack kills.

### How Nullify kills

A hit that lands on a player who holds one stack less than the limit kills with 1308877, for five times their health. It is
no damage that grows with stacks: the DoT (1308876) does, by 39k a stack on Heroic, and killed nobody.

| | Heroic | Mythic | Normal |
|---|---|---|---|
| Limit | 5 | 3 | 6 |
| Client value | 5 | 3 | 6 |
| Pulls with the debuff | 2, on Oct 13 and 27, 24 and 20 players | 1, on Nov 18, 25 players | 1 kill of 23 players |
| Applications | 111 | 43 | not counted |
| Kill hits, by stacks held | 10 at 4, 2 at 5 | 12 at 2, 1 at 3 | 1 at 5 |
| Nullshards hits at those stacks that didn't kill | 0 | 0 | 0 |

- **The kill replaces the stack.** So the log shows 4 on Heroic, not 5. On Mythic three kills logged a third stack in the
  same millisecond.
- **Five stacks on Heroic is two stacks in one moment.** All three players who held 5 went from 3 to 5 within 1 ms, so
  neither hit found them at 4. The next hit killed two of them; the third took none in the 2.5 s left.
- **Holding 4 is safe until the next hit.** Four players were at 4 when a Heroic pull ended; another held it for 14 s
  before the hit that killed them.
- **Three of the 12 players hit on Mythic lived through it**, on a cheat death or absorbs. One got away; Eightfold Eclipse
  killed one within 60 ms, and a second hit, the one at 3 stacks, killed the other.
- **Normal's 6 has one kill behind it.** Its player reached 5 stacks one at a time, and the hit 0.8 s later killed them.
  Nobody else passed 3.

### Eternal Venom's burst

Over the 7 Normal pulls of The Twin Fangs, Eternal Venom burst 33 times, for 13k to 631k with
absorbs:

- Every hit was on the player whose stacks went. Where several players were hit in one moment (four at most), each was
  bursting.
- The game data gives the burst (1303196) one target and no radius.
- No raid damage goes with it. The debuff's own ticks hit eight or more others within 300 ms of 26 bursts, as they do at
  82% of random moments; nothing else did in more than 7.

## Bursts

Settled as [the scene's rules](replay-scene.md#source) say, over the stored pulls:

| Spell | Settled by | Named |
|---|---|---|
| Caustic Explosion (Exploding Infection ends) | Timing alone | 312 of 312 |
| Overwhelming Fear (the fear ends) | The same name | 113 of 121; 7 of the rest land as the fear is applied, with none ended |
| Venomous Surge (its debuff ends) | The same name | 242 of 242 |
| Caustic Surge | The add the log names, once per application | 130 of 130 |
| Venom Rupture | The boss, once per application: the log doesn't say which globule | 357 of 357 |

The marked player of Guillotine, a soak, is named as its source.

## Open questions

- What aims Blighted Sever and Soul Sever, and why the logged facing misses on the tank frontals.
- **What Heroic Soul Sever is aimed at.** Neither the player hit nor anyone's place at the start of the cast explains
  its facing. A spot on the floor or another NPC is untested.
