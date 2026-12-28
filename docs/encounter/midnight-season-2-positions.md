# Midnight Season 2: what positions show

Measured on The Venomous Abyss. How positions work, what carries them and how fresh they are is in
[positions.md](../wcl/positions.md); 100 units are a yard. Unless a section says otherwise the figures are from the 47
recorded Heroic Ula'tek pulls, read with scratch scripts outside the codebase.

## Where the bosses stand

Ula'tek is only ever seen at 7 spots: one in Stage One, two in Stage Two and four in Stage Three. Gore Rattle (259555)
is seen at 4 (two from 8 to 62 s, two from 73 to 128 s). The Spectral Coil NPCs use 8. A position between two of these
spots is never recorded. Without damage taken by NPCs, Ula'tek has a sample about every 8 s and Gore Rattle about every
15 s.

Ula'tek's stale samples therefore matter less than they look. Across 74 spot changes, the gap between the last sample
at the old spot and the first at the new one is 6.2 s at the median and 58 s at most, and her own cast rows always carry
her exact position.

## Samples per NPC, with and without damage taken

`H7z1fqDXjRTFnbtg:15`, explained in [positions.md](../wcl/positions.md#npc-positions-from-damage-taken):

| NPC | Samples today | Median / p95 gap today | Idle today | Samples with | Median / p95 gap with | Idle with |
|---|---|---|---|---|---|---|
| Ula'tek | 74 | 4.8 / 21.6 s | 100% | 23,610 | 0.01 / 0.0 s | 28% (longest gap 119 s) |
| Blightscale Rawling (62 units) | 223 | 2.0 / 5.5 s | 90% | 19,200 | 0.03 / 0.1 s | 0% |
| Venomous Heart | 3 | 219 / 289 s | 100% | 3,983 | 0.01 / 0.0 s | 87% (longest gap 269 s) |
| Weakened Doomscale (2) | 19 | 3.5 / 13.7 s | 100% | 3,669 | 0.02 / 0.1 s | 0% |
| Gore Rattle (14) | 26 | 7.5 / 15.0 s | 100% | 3,554 | 0.02 / 0.1 s | 0% |
| Doomscale Warden (2) | 22 | 3.1 / 7.2 s | 100% | 3,289 | 0.02 / 0.1 s | 0% |
| Blightscale Shrieker (3) | 21 | 2.4 / 8.2 s | 100% | 2,961 | 0.02 / 0.1 s | 0% |
| Blightscale Clutch (15 to 18) | 15 | one sample each | | 2,359 | 0.04 / 0.2 s | 5% |
| Spectral Coil (10) | 10 | one sample each | | 10 | never hit | |

Ula'tek's longest gap is 119 s and the Venomous Heart's 269 s, both while no one damaged them. Spectral Coils, which are
never hit, and the two Doomscale Eggs, which exist only as a debuff's target, stay unplaced. Units are counted by
(actor, instance) pair, which splits Ula'tek (5 seen, 1 placed) across rows that do and do not carry an instance.

## Distances

| Anchor | Distance in units |
|---|---|
| Ula'tek to the target of her melee swings (n=932, target sample ≤ 1 s old) | 1,336 to 2,043 (p5 to p95), median 1,609, max 3,028 |
| Gore Rattle to the target of its melee swings (n=399) | 810 to 1,714 (p5 to p95), median 1,106, max 3,066 |
| Circling Prey hits over 1M before mitigation (n=5), from Ula'tek at her cast | 1,381 to 2,447 |
| Circling Prey hits under 1M (n=228) | 3,057 to 8,203 |
| Volatile Purge: another erupter within this distance of each player hit 2 or 3 times (n=17) | 135 to 515 |
| Volatile Purge: nearest other erupter for erupters hit once (n=244) | 448 and up |
| Serpent's Bite: nearest bitten player, players given Ingested Venom (n=300) | 23 to 660 (p0 to p95) |
| Serpent's Bite: nearest bitten player, players not given it (n=45) | 373 to 3,763, p5 752 |
| Spectral Coils: Soul Constrictor recipients, from that coil's cast position (n=2,293) | all but 1 within 3,000 |

The Circling Prey split is a clean gap with no overlap. It is measured from Ula'tek's centre, and her size is
not known, so it can't confirm the 13-yard radius itself.

`reach_yd` follows from the swings: Ula'tek 21 yd (p95 20.4, max 30.3, n=932), Gore Rattle 18 yd (p95 17.1, max 30.7,
n=399).

## Freshness on Mythic

Sample ages at the hits of the Mythic mechanics the position rules were built for (`annotate/placement.py`), on
the recorded Mythic pulls in `KHADBOT_DATA_DIR`, measured with scratch scripts outside the codebase:

| At the hits of | Unit | n | p50 | p95 | Max | 1 s or less |
|---|---|---|---|---|---|---|
| Ula'tek Fester Burst, Mephitic Thrash; Vashnik Deadly Venom; Twin Fangs Coiling Ichor; Protovenom Eruption; Stygian Burst | Player hit | 7,805 | 0 ms | 0 to 15 ms | 951 ms | 100% |
| Coiling Ichor | Other marked players | 6,109 | 0 ms | 167 ms | 951 ms | 100% |
| Stygian Burst | Other infected players | 704 | 79 ms | 446 ms | 814 ms | 100% |
| Protovenom Eruption | Other carriers | 1,334 | 92 ms | 3.1 s | 49.8 s | 94.5% |
| Mephitic Thrash | Gore Rattle (259555) | 3,784 | 2.0 s | 6.0 s | 6.1 s | 19% |
| Vashnik Deadly Venom | Vashnik (259181) | 309 | 2.7 s | 7.5 s | 10.5 s | 18% |
| Fester Burst | The bursting Blightscale Wretch (263942) | 466 of 620 | 6.2 s | 17.7 s | 23.8 s | 13% |

- 68 of the 73 Protovenom carrier samples over 1 s old belong to dead players whose debuff was never removed;
  nearest-carrier blame skips dead carriers.
- A Wretch is tanked and moves, but swings only while tanked: before its first burst it has no sample at all
  (154 of 620 hits), and its latest sample is often from another spot.

## Which questions positions answer

| Question | Answer | Evidence |
|---|---|---|
| Was the aggro holder in melee range at Unchecked Rage or Rattler Slam? | **Yes.** | Raid-wide hits, so the holder's position is on their own hit row (age 0 to 500 ms). Of 21 Unchecked Rages, 9 had a living holder 3,092 to 5,546 units away, beyond all 932 of Ula'tek's swings. 10 had a holder who had already died: 8 in one wipe (`H7z1fqDXjRTFnbtg:10`, holder dead 1.7 s before the first) and 2 within 0.11 s of the death. 2 had no holder. Of 10 Rattler Slams, 6 had a living holder 2,106 to 5,187 away (Gore Rattle's swings: p95 1,714), 1 had a holder dead 1.6 s earlier, and 3 had no holder. Every holder in range was dead, so death and distance together separate "tank out of position", "tank died" and "nobody had aggro". |
| Who stood inside Mephitic Thrash's 35 yards? | **Measurable, not verifiable.** | All 22 players are hit at every impact for the same amount (unmitigated median 401,660 outside 3,500 units, 416,240 inside), so nothing in the damage confirms the radius or the sweep's shape. Of 1,922 impacts, 74 were within 3,500 of Gore Rattle: 59 on the tail's own aggro holder, who has to stand there, and 15 on other players over 13 casts. |
| Who stood inside Circling Prey's 13 yards? | **Yes, but the damage already says so.** | The over-1M hits sit 1,381 to 2,447 from Ula'tek and every other hit is over 3,057 away. The existing `hit_amount_gt` rule finds the same players. |
| Who failed to spread for Volatile Purge? | **Yes; the radius is about 5 yards.** | 21 eruptions, 10 to 19 erupters each. Every player hit 2 or 3 times had another erupter within 515 units; no erupter hit once had one closer than 448. The existing `hits_per_cluster_gt 1` rule finds the failures from damage; positions add whose eruption they stood in. |
| Who stood in a soak? | **Yes, for both soaks.** | Serpent's Bite (27 bites, mostly 3 bitten at once): 291 of 300 players given Ingested Venom stood within 700 units (7 yards) of a bitten player, against 2 of 45 not given it. Spectral Coils: unmitigated damage is the same for everyone at an impact, but Soul Constrictor from a coil lands on the players within about 3,000 units (30 yards) of that coil: 2,292 of 2,293 recipients were inside, and 83 of 3,089 non-recipients were within 2,750. |

## Moved together

Living players moved together at 10 yards a second or more only in Sszorak's winds (up to 11); the most elsewhere on the
stored pulls is 6.9.

## Open questions

- **Boss size.** Distances are measured from a boss's centre, and Ula'tek's size is not known, so a radius measured
  from her (Circling Prey's 13 yards) can't be confirmed from positions alone.
