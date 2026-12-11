# Forgewatcher Eccutus (53542), Heroic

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
