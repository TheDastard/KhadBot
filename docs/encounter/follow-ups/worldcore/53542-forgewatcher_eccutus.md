# Forgewatcher Eccutus (53542), Heroic, Mythic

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
- **Not seen, so no entries**: the LFR Cynosure Staff (1326557) and the matrix ID 1318082 named under Lens Flare
  never appear. Stellar Shrapnel and Stellar Reordering now have Mythic entries.

Mythic: first pass from PTR logs and the journal (build 12.2.0.71371), awaiting review. 11 pulls of
`AycmtXxBFHk8V1Gz` (fights 32, 36 to 45, 19 to 20 players), no kill; the furthest, fight 45, wiped at 413 s with
Eccutus at 42% to Val'denar Perfected after the third Forge Order. Every pull has coverage `full` and no
`phase_trigger_unmatched`. Failures over the 11 pulls: Stellar Shrapnel 269, Titanic Matrices 121, Containment
Field 53, Matrix Obliteration 11, Alignment Blade decoy 9, Hammer of Conviction 5, Cynosure surge 1.

- **Phase triggers confirmed on Mythic.** The report flags Eccutus (actor 147) as a boss, and Forge Order and
  Celestial Static start `forge_order` and `weapons` as intended in every pull: Forge Order at 113.6 to 122.7 s,
  243.9 to 279.5 s and 372.9 to 431.2 s, the next cycle 18 to 38 s later.
- **Forge Efficiency has no rule.** A beam reaching the forge puts Forge Efficiency (1322710, stacking) on Eccutus
  and shortens Forge Order. Fight 45 soaked no beam, took 4 stacks within 4 s of each Forge Order, and its Forge
  Orders lasted 15 to 18 s instead of 35 s; it was the furthest pull but met the enrage at 392 s. Whether letting
  beams through is a mistake or a plan needs a reviewer; `enemy_aura_applied` on 1322710 could count it. The
  `forge_order` burn window shrinks with it, to 14 to 17 s in fight 45. Energy
  Beam's description now says the beams speed up the crafting, after the newer journal.
- **Stellar Shrapnel may be harsh.** 269 failures from 312 hits (24 a pull, 59 in fight 45, whose third cycle
  disarmed matrices with the Cynosure Staff); bursts hit 1 to 7 players. Each outward and return pass counts on its
  own. Whether some shrapnel is unavoidable (a player disarming the matrix with a weapon mark) is unknown.
- **No rule for a matrix that reforms.** A core no one stands on during Stellar Reordering reforms, seen as a
  Matrix Armor (1334301) stack gained mid-cycle on Eccutus (fight 39 at 50 s, fight 37 at 190 s). No rule counts an
  enemy aura's stack rows, so `stellar_reordering` is a soak without a rule. The reformed Titanic Matrix (1325497)
  and Matrix Armor (journal 1334303, logged 1334301) never appear under the journal's IDs.
- **Matrix Obliteration timing.** On Mythic three detonations (fights 36, 42, 43) came at 131 to 150 s, during or
  just after the first Forge Order, as it added three matrices, with no Lens Flare hit near; what set them off is
  unknown. The journal of build 71371 renames the ability Matrix Detonation, as WCL does; the entry keeps its
  Heroic ID and name for now.
- **Hammer of Conviction**: of 5 failures, 3 are non-tanks in the cone (fight 37 at 198 and 228 s, the second
  after both tanks had died; fight 45 at 303 s, killed), and 2 a tank hit while the other tank held aggro (fight
  39 at 74 s, with both tanks hit; fight 42 at 178 s, a taunt around the cast). Check the last two.
- **Lens Flare's Mythic splash** on players near one passing through shows no ID or amount of its own: 1319070 logs
  the same 463k entry hit and 53k ticks. If the splash shares the ID, spreading can't be judged.
- **Guesses**: Forge Order's 2 expected defensive cooldowns on Mythic (its pulse hits 264k, seven times Heroic's,
  25 killing blows; a separate Mythic window); Celestial Static keeps 2 (198k ticks, 23 killing blows).
- **Never reached on Mythic**: a kill, and any fourth cycle; the Cynosure Staff cycle only in fights 39 and 45,
  and Val'denar Perfected only in fight 45 (cast 19 s after its third Forge Order, 5 deaths).
