# Damage taken

What a pull's raid-wide defensive cooldowns met: the damage windows of the encounter file, the other big hits, or
neither. What a player's other cooldowns were up for has [its own rules](#personal-external-and-offensive-casts). `analysis/damage_taken.py` works it out and `analysis/damage_text.py` words it. `GET
/v1/reports/{code}/pulls/{fight}/damage-taken` serves it, worked out for each request: nothing is stored, no records
version or hash depends on it, and it reads the pull's records as they are. The longest stored pull (10:16) takes about
70 ms.

Every number it goes by is in `ThroughputLimits` (`analysis/cause_limits.py`), passed as an argument and served beside
the answer. Counts in this doc are from 480 stored pulls, 410 of them with known windows; those on big hits are from the
463 of 30 s or more.

## What a window is counted as

- **Covered** is the records' own answer ([decisions](../decisions/encounter.md), `window_coverage`): enough raid
  cooldowns up at the window's first hit. Pages never judge it a second way.
- **Came after**: too few were up, and one was cast during the window or up to `after_ms` after its first hit, the
  same 5 s the records count by (`LATE_GRACE_MS`). 350 of the 1,279 windows before the wipe were answered this way.
- A window after the pull's death cutoff is served and told apart (`after_wipe`), and no sentence counts it.
- **Procs.** Ascendance can also come from a random proc: its buff appears for about 6 s with no cast in the log. It is
  a raid cooldown up like any other, and a player may hold the cast because the proc came. It covers a window (40 of 417
  covered windows by itself), the answer says it procced, and the spell isn't listed as ready for that window. A proc is
  no use of the cooldown, so it never puts it on cooldown or up for a check. `KNOWN_PROCS` holds the spells a person has
  confirmed; any other buff without a cast is only said to have none.
- A window's `damage` is the most the raid took over `span_s` seconds around it, from any source: in 113 of 377
  heavy moments inside windows the window's own abilities did less than 30% of it.

## What a cast met

One cast can stand to several moments. All are served with their milliseconds; a lane shows the first in this order.

| Kind | Rule | On the lane |
|---|---|---|
| `up` | Cast at or before the first hit, its effect still on, and counted by the records | up for #3 |
| `during` | Cast after the first hit, by the last | 1.4 s into #3 |
| `after` | Cast after the last hit, up to `after_ms` after the first | 1.4 s after #3 |
| `big_hit` | Its effect overlaps a big hit, or it was cast up to `after_ms` after one | at the 5:00 hit |
| `before` | Its effect ended up to `before_ms` before the first hit; or its usual length reaches the hit but no player had its buff then, however long before it was cast | ended 2.8 s before #3; cast 6.0 s before #3 |
| `between` | None of these | between windows |

- **Between windows is a fact, not a mistake.** 41% of casts are, and the log can't show what they were for. The words
  late, early and missed are never used, nor what should have been cast; a test holds every sentence to that.
- **The bar follows the logged buff.** A buff can outlast its cast: Divine Hymn's healing bonus stays several seconds
  after the channel ends, so `up` can mean the buff and not the channel. Revival and Restoral leave no effect, so they
  can come after a hit and never be up for one.
- **Joined buffs.** The log has no owner for a buff two players both cast, so two healers' overlapping Divine Hymns
  are one buff under the first cast, whose bar runs on through the second. A window in that part counts for both, and
  `shared_with` names the other. 166 of 3,406 bars are like this.
- A cast whose registry duration reaches a window, though no player had its buff by then, is told by its cast time.

## Personal, external and offensive casts

`analysis/cooldown_met.py` says what a player's other casts were up for, for their page, as `met` on the timeline's
cooldowns. These are one player's casts, so it says less than of a raid cooldown. The first rule that fits:

| Cast | Words |
|---|---|
| After the pull's death cutoff | after the wipe was decided |
| Offensive, its end not known or no burn window opened by the cutoff | none |
| Offensive | up for each burn window the records list it in (`offensives_used`), else between burn windows |
| Personal or external | who an external was on, then up for each damage window whose first hit it was up for, or nothing |

- **The logged buff decides**, not the usual length: the end of the holder's buff that was up at the cast or began
  within 1 s of it (`CastSpan.up_to_ms`). An absorb is often used up long before its duration, and one cast again while
  up has no apply of its own. Only a spell with no buff row on the whole pull is taken to last its registry duration.
- **Silence is on purpose.** A personal is as often for damage no window names, a tank's above all. A cast inside a
  window after its first hit gets no word either: on one player's page it would read as late.
- **A window after the cutoff** is never named, and a burn window that opened after it isn't one to be between.
- A buff joined by a recast counts for both casts. A proc has no cast, so nothing is said of it.

## Ready and to check

From the records' `ready_unused` and `spent_before` ([rules](analysis-rules.md#cooldown-availability)), raid-wide
cooldowns only, without any that was up for the window, came after it or had just ended.

- A **ready** cooldown is listed with a line saying the log can't show what it was kept for. The players who had it
  are named on the window's own page and in no sentence.
- A cooldown that is spent for certain (`exact`) is on cooldown. Any other (`prompt`, 83% of them) is a question,
  "Was Divine Hymn back?", never a statement or an instruction.

## Big hits

The damage the raid took over `span_s` (5) seconds, absorbed damage included, against every player's full health
together. At `big_share` (80%) or more it is marked: peaks at least `apart_s` (10) seconds apart, the biggest first.
Seconds that overlap a known window are left out before the peaks are picked, since that window's row carries their
size; a hit beside a window is marked however big the window was. No ability is named.

| Least share | Marked per pull: mean, median, most | Pulls with none |
|---|---|---|
| 70% | 2.1, 1, 17 | 31% |
| 80% | 1.4, 1, 14 | 42% |
| 90% | 0.9, 0, 11 | 53% |

- The usual known window reaches 67%, and a fifth of them 88%, so a mark is bigger than most authored hits.
- 139 of the 637 marks end within 10 s of the wipe: they are the collapse itself.
- A mark beside a window is other damage: a window's own abilities did under 1% of any of the 637.
- Full health is worked out from how far hits moved it, as the wipe rule does. When the log shows none, no hit is
  marked and the page says why.

## Damage against healing

The lines are `analysis/per_second.py`'s. Damage taken includes what shields absorbed. Healing includes those shields
and no overheal. Damage a cooldown prevented, as Anti-Magic Zone or Darkness does, is in neither: it only shows as less
damage. Healing is 0.85 to 1.06 times damage in the middle 80% of pulls, with shields a median 20% of it, so no
sentence says healing fell behind; only the wipe rule judges that.
