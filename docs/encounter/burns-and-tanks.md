# Burn windows and tanks

The two Throughput views beside [damage taken](damage-taken.md). Both are worked out for each request from a pull's
records: nothing is stored, and no records version or hash depends on them.

| View | Facts | Words | Route |
|---|---|---|---|
| Burn windows | `analysis/burn_results.py` | `analysis/burn_text.py` | `GET /v1/reports/{code}/pulls/{fight}/burn-windows` |
| Tanks | `analysis/tank_hits.py` | `analysis/tank_text.py` | `GET /v1/reports/{code}/pulls/{fight}/tanks` |

## Burn windows

The occurrences, and the offensive cooldowns active in, kept back through and spent before each, are the digest's
`burn_windows` ([rules](analysis-rules.md#burn-windows)). The view adds what they came to:

- **How long adds lived.** An encounter file marks a window `ends_with_adds` when an occurrence runs as long as its
  adds do, so its length is a result. Any other window (a stage, a fixed phase of a boss) has a span and no result.
  Vashnik's `living_venoms` is the one window marked.
- **Still up.** A marked window has no length when it was still going at the kill, or when the pull was decided or
  over: its end is within `cluster_window_ms` of that moment (1 s for a window of auras, which ends when the aura
  does), so the log can't show that the adds died.
- **Split sets.** A marked window may name the cast that opens each set (`opens_with`; Vashnik's Imbibe). An
  occurrence without one is adds left from the one before, which went quiet for longer than the gap and hit again:
  neither occurrence has a length. It also numbers every later occurrence one ahead, so a window's page is set
  beside another pull's only when neither pull has a split set up to that number.
- **Kept back.** Through an `optimal` window a cooldown kept back is a question, never a mistake. Every offensive
  cast before a window is only a question of whether it could have waited. Raid-wide offensives (Bloodlust and its
  kin) are left out of both, since no one player keeps them.
- **Damage by target** isn't served. The answer says whether the pull's events hold the damage its enemies took
  (`damage_by_target`): pulls ingested before that fetch don't, and nothing here fetches it.

What a length can't tell: a set ends at its last marking cast or hit, so it doesn't say whether the adds died or
reached their goal, and adds that stay quiet to the end of the pull are not seen
([follow-ups](follow-ups/venomous-abyss.md)).

## Tanks

- **Who held a boss** is the Threat data: the spans between each boss's melee swings and the taunts that landed on
  it (`aggro.boss_bands`), the same reading as the digest's `aggro` summary, whose counts they add up to. Adds aren't
  drawn. No role is read from class or spec, and nobody is called a tank.
- **Which mechanics swap tanks.** No encounter file says, so a `debuff_stacks_gt` rule counts as the tanks' on a pull
  when at least `holder_share` of its applications landed on a player holding a boss at that moment. The rest are the
  raid's and stay on the Mechanics page.
- **Past the limit** is the mechanic's own rule. The failure is charged to no one, and no sentence says who should
  have taunted.
- **The steps** of a hit past the limit run from the same player's hit before it: the first taunt by someone else
  between the two, the boss coming back to them, the hit, and the next taunt by someone else.
- **Defensives up** are a player's personals, and externals cast on them, running as the hit landed. A cast whose end
  the log doesn't show isn't listed.

### The holder share

On 263 stored pulls of 60 s or more of the bosses with a stacks rule (up to 12 per boss and difficulty), the share of
a rule's applications that landed on a boss holder, pull by pull:

| Rules | Share on a pull |
|---|---|
| Put on the raid (Cosmic Rip, Ritual Burn, Digestive Juices, Phantasmal Burst, Acidic Expulsion, Soul Sever, Grasping Depths) | 14% at most |
| Dripping Fangs, Bloodvenom Injection, Envenomed, Iceblade Flurry, Shredding Shards, Hollowing Strikes | 50% or more on every pull |
| Sever, Blighted Sever, Ravage, Water Jet | 25% or more on every pull |
| Stone Breaker, Bonecrumble Slam, Devastated | under 25% on 3 of 30, 8 of 18 and 6 of 13 pulls |

`holder_share` is 0.25, between the two. Like the view's other numbers (`TankLimits`, `analysis/cause_limits.py`) it
is an argument, served beside the answer.

## Open questions

- Why some pulls have no hit of Stone Breaker, Bonecrumble Slam or Devastated on a boss holder, which leaves the
  mechanic out of that pull's Tanks view ([follow-ups](../follow-ups.md)).
