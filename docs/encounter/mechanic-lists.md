# Which failures stand out

A pull has dozens of mechanic failures and few of them matter. `analysis/mechanic_list.py` sorts the
[occurrences](analysis-rules.md#mechanic-occurrences) of a pull into failures that **stand out** and failures **under
the limits**. It only sorts: no record, hash or cached review depends on it.

## The rule

What one player failed in one occurrence is judged as one thing. It stands out for the first reason that fits:

| Reason | When |
|---|---|
| `killed` | A death's [verdict](analysis-rules.md#death-verdicts) says it struck the killing blow, or did enough of the damage to decide a verdict |
| `raid` | It is charged to no one, or to so many players at once that the verdicts call it the raid's |
| `job` | The rule is a job left undone (`JOB_RULES`: a dispel, an early removal, a hit that was someone else's to take) and the mechanic failed `job_failures` times and more than `job_share` of its occurrences |
| `repeat` | Any other charged rule: the player failed `often_failures` occurrences, or `own_failures` and more than `own_share` of their chances |

- **The limits** are `MechanicLimits` in `analysis/cause_limits.py`, one argument. `killed` and `raid` use the
  verdicts' `DeathLimits`, so no number is written twice.
- **`repeat` has two ways in** because pulls differ in length: a two-minute wipe gives a player only two or three
  chances at most mechanics, and in a long pull four failures matter however many chances there were.
- **`repeat` without chances.** Where the log can't say who could have failed, the share is of the times anyone did.
- **`job` is judged on the mechanic**, because a job left undone is charged to whoever it happened to, a different
  player each time.
- **After the pull was decided** failures are counted apart and never stand out.

## What a list must keep

- Every failure before the pull was decided is in one of the two counts, and a list that shows the first shows the
  second beside it, with the mechanic that has most of them.
- A mechanic the pull's story names as the cause or as something to change is listed if it was failed at all, even
  with every failure under the limits.
- A mechanic is `clean` only where the log records clean occurrences and there was one before the pull was decided.
  Otherwise it is `none_logged`, `unsettled` (casts still going at the end) or `absent`.

## How it is served

`analysis/mechanic_text.py` words the list and `GET /v1/reports/{code}/pulls/{fight}/mechanics` serves it: every
mechanic with each time it came up, the measured number and the reason beside each failure, `counts` of both parts and
the `limits` used. It also names everyone in the pull, each with the role their specialization gives (without one,
`tank` for who took the boss's swings, else none), and gives each player's damage from their own failures beside their
counts. It is worked out per request and stored nowhere.

Under `debuff_duration_gt` each measured debuff also names who dispelled it (`dispelled_by`), from
`analysis/debuff_waits.py`. Which debuff a dispel took off is the [replay's rule](replay-scene.md#how-a-debuff-ended).

- **Killed** is said only of the killing blow; a failure that did enough of the damage without it **helped kill**.
- A rule that charges no one says why, and no player's name stands beside its failures. "N of the M times" is said only
  where the log records the clean ones.
- **Over a night** each mechanic of `.../encounters/{encounter_id}/{difficulty}/mechanics` has a `summary` in the same
  sentences, counting only pulls that are worked out and only failures from before each was decided. Raise
  `BODY_VERSION` in `api/night_mechanics.py` with any change to what that route says, or its ETag hides it.
- **With no encounter file** nothing is called a failure: the answer is the damage players took by ability before the
  pull was decided, their damage to each other counted apart.
