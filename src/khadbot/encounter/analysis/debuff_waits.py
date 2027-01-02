"""
encounter/analysis/debuff_waits.py

Who dispelled each debuff a mechanic limits the time of (rule ``debuff_duration_gt``), for the pull's mechanic list.
Which application a dispel took off is ``debuff_ends.dispelled_spans``, as on the replay, so the two can't disagree.
Computed at request time; never feeds the digest or the analyst.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from khadbot.encounter.analysis.debuff_ends import dispel_rows, dispelled_spans
from khadbot.encounter.analysis.debuffs import DebuffSpan, debuff_spans
from khadbot.encounter.analysis.mechanic_list import ListedMechanic
from khadbot.encounter.analysis.occurrences import MechanicOccurrence

if TYPE_CHECKING:
    from khadbot.encounter.digest import PullRecords

Wait = tuple[str, int, int]  # a mechanic's ID, its occurrence's ``n`` and the player who had the debuff


def dispelled_by(r: PullRecords, mechanics: Sequence[ListedMechanic]) -> dict[Wait, int]:
    """
    The player who dispelled each debuff that ``mechanics`` measure the time of, a pet's owner for a pet. A wait is
    missing when the log has no dispel for it, or none by one of the pull's players.
    """
    timed = [m for m in mechanics if m.mechanic.failure and m.mechanic.failure.rule == "debuff_duration_gt"]
    if not timed:
        return {}
    events, players = r.annotated.frame, set(r.pull.friendly_player_ids)
    abilities = {a for m in timed for a in m.mechanic.ability_ids}
    rows = {d.seq: d for d in dispel_rows(events) if d.aura in abilities}
    spans = debuff_spans(events, players, abilities, r.pull.duration_ms)
    source = {span.end_seq: rows[seq].source for seq, span in dispelled_spans(list(rows.values()), spans).items()}
    owners = {a.actor_id: a.owner_id for a in r.actors if a.kind == "pet"}

    out: dict[Wait, int] = {}
    for m in timed:
        own = [s for s in spans if s.ability_id in m.mechanic.ability_ids]
        for o in m.occurrences:
            for p in o.players:
                span = None if p.measured is None else _measured(own, o, p.actor_id, p.measured)
                by = source.get(span.end_seq) if span is not None else None
                by = owners.get(by, by) if by is not None else None
                if by is not None and by in players:
                    out[(m.mechanic.id, o.n, p.actor_id)] = by
    return out


def _measured(spans: Sequence[DebuffSpan], o: MechanicOccurrence, player_id: int, measured: float) -> DebuffSpan | None:
    """The player's debuff the occurrence measured: of those that went on in it, the one that was on that long."""
    return max(
        (s for s in spans if s.player_id == player_id and o.t_ms <= s.end_ms - measured <= o.end_ms),
        key=lambda s: s.end_ms - s.start_ms,
        default=None,
    )


__all__ = ["Wait", "dispelled_by"]
