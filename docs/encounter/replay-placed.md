# Placed spells in the replay

`placed` in the [replay's scene](replay-scene.md) is what the raid puts on the floor or casts around itself
(`encounter/scene/placed.py`): each cast with where it stood, when it ended and who it reached. The replay list's
`placed` entries name the spells, with their sizes, times, buffs and where each fact comes from; `find` says how a
spell is found. Figures were measured over 480 stored pulls.

| `find` | The spot is |
|---|---|
| `fit` | Fitted: the log never states it, but the spell's buff says who stood in it |
| `caster` | Where the caster stood at the cast. A sample at that exact moment exists for every such cast measured |
| `cast_from` | Not known: the log shows only where the caster stood, which is not where it landed |

A spell whose place isn't known has no spot, and the caster's place never stands in for it: the row still says who cast
it, when, for how long and who it reached. `place` sums it up: `known`, `part` (only some of the time), `unknown`, or
`wide` for a spell that covers 40 yd or more and is over at once (Rallying Cry), whose place says nothing.

## Fitting a ring

Every 250 ms, each player's place (between two samples at most 1.2 s apart, on one map) counts as inside or outside by
whether they had the buff. A centre's misfit is the share of these on the wrong side; the best centre has the least.

- **Left out:** 400 ms around each gain and loss of the buff, which are logged after the step in or out (median 20 to
  60 ms, up to about 300), the first 400 ms, the last 300 ms, and the dead.
- **Spread** is how far the centre can move, at any size the spell can have had, before misfit rises by over 1 point. A
  raid that never leaves the ring has no misfit at all and a wide spread.
- **Served** only with a spread of at most 5 yd and at most 5% misfit; otherwise the place is not known. It is `good`
  with a misfit under 2% and one size, else `loose`. Under 8 places inside (2 s of one player) nothing is fitted.

`scripts/data/measure_placed.py --all` prints the figures here, and what the section costs: 13 ms on the median pull and
40 ms on the worst, or 45 ms of CPU.

| | Spirit Link Totem | Anti-Magic Zone |
|---|---|---|
| Casts | 306 | 328 |
| Casts whose place is known the whole time | 168 | 242 |
| Served spots, and those with one size, so a ring | 186, 87 | 242, 242 |
| Farthest served spot from the caster (the client's cast range) | 34.5 yd (40) | 31.0 yd (30) |
| Made-up rings on the recorded tracks, served: error, median and p95 | 0.6 and 1.5 yd | 0.5 and 1.3 yd |

## Size, time and range

`config/registries/spell_reach.yaml` has each spell's client values and the talents that change them
([cooldown-registries.md](cooldown-registries.md#spell-reach)); `encounter/scene/reach.py` leaves out what the caster
can't have had. A talent of another specialization never applies, and the caster's build settles the rest. No stored pull
has builds (`talents_known` false), so much stays open:

- **Size.** `sizes_yd` holds every size still possible, and `radius_yd`, the ring to draw, is null unless there is one.
  Spirit Link Totem is 10 yd (spell 98007), and 15% more for each of Totemic Focus (382201) and Oversized Totems
  (445026): 10, 11.5 or 13.2 yd.
- **Time.** `length_ms` is null unless one is possible, and `end_ms` is then the shortest. Anti-Magic Zone stands 6 s, or
  8 with Assimilation (374383); Darkness, Healing Tide, Wind Rush and Earthgrab Totem are open too.
- **Range.** `range_yd` is null unless one is possible.

A modifier the data can't value leaves its property open: no size is claimed and there is no countdown.

`encounter/scene/talent_guess.py` holds what works a player's spec or talents out from the log instead, until every pull
has talents:

- **Spec from casts:** the specs that have every spec-only spell a player cast. Against the 7 recorded pulls that log
  specs it named 148 players right and none wrong, and left the rest unknown. It settles 410 of 582 Stampeding Roars at
  15 yd, as Front of the Pack (377835) is Guardian only. Long Night, for Darkness, is open to every Demon Hunter, and
  every Healing Tide caster is Restoration, who can have Preeminence, so those settle none.
- **Size from the fit:** a caster's casts in a pull settle the size together, since talents don't change during one; sizes
  within 1 point of misfit of the best stay possible. Of 162 made-up rings it gave one size, 161 had it.

## Moved totems

Totemic Projection (108287) moves its caster's standing totems. Its own cast row marks the move, never a jump in the
fit: the spell gets a second spot from that moment, fitted on its own from 700 ms later. It moved 24 of the 306 Spirit
Link Totems; one ring over the whole time would misfit in most. A moved totem that isn't fitted (Healing Tide Totem) has
no known place after the move.

## Two at once

A Spirit Link buff's source is the totem, so it names its shaman. An Anti-Magic Zone buff's source is the Environment,
which names nobody, and 50 of the 328 zones stood beside another. Each is fitted on the time it stood alone.

`reached` then lists a player who had the buff while the zone stood alone, or who stood in its ring and in no other. A
player who can't be tied to one zone is left out of both, so `reached` can miss people. It's null when nobody can be
tied to the zone (21 zones).

## Reached

`reached` is the players who had the spell's buff at some moment of the cast. It is null for a spell whose buff isn't
stored (Darkness), and when the pull has no row of the buff at all: one loaded before the buff was fetched looks the
same as one where nobody stood in it. An empty list means the pull has the buff, and nobody got it from this cast.
Movement buffs are [in a table of their own](replay-auras.md#what-the-replay-shows).

## End

`end_ms` is when at least two buffs of a fitted spell dropped within 300 ms of each other as the last ones, or the
spell's normal time after the cast, the shortest when several are possible, whichever is first; for a zone beside
another, always the normal time. Buffs dropping at one of the possible times don't settle which it was.
