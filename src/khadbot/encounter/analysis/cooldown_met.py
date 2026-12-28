"""
encounter/analysis/cooldown_met.py

What each defensive and offensive cooldown cast was up for, in a few words: the damage windows whose first hit a
personal or external was up for, or the burn windows an offensive was active in. A raid-wide defensive isn't told here:
``damage_taken`` judges it and ``damage_text`` words it.

The words speak of one player's own casts, so they say only what the log shows and grade nothing. A personal that met
no known window gets no word, since it is as often for damage no window names, and neither does one cast after a
window's first hit. A cast whose end isn't known says nothing of windows. The rules are in
docs/encounter/damage-taken.md. Worked out when asked and never stored; no digest, tool or review reads it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from khadbot.encounter.analysis.cooldowns import CastSpan
from khadbot.encounter.config_files import EncounterFile
from khadbot.encounter.models import BurnWindowUse, CooldownUse, Ref, WindowCoverage


def _up_for(names: Sequence[str]) -> str | None:
    return f"up for {' and '.join(names)}" if names else None


def cooldown_met(
    uses: Sequence[CooldownUse],
    spans: Mapping[Ref, CastSpan],
    windows: Sequence[WindowCoverage],
    burns: Sequence[BurnWindowUse],
    enc: EncounterFile | None,
    cutoff_ms: int | None,
) -> dict[Ref, str]:
    """
    The words for each cast that has any, by its ref.

    Args:
        uses: The pull's casts. Utility ones get no words.
        spans: ``cast_spans`` of the same casts.
        windows: The records' damage windows.
        burns: The records' burn windows; which casts were active in one is theirs (``offensives_used``).
        enc: The encounter file the records were built with, for the windows' names.
        cutoff_ms: When the pull was decided. A window after it is never named, and a cast after it only says so.
    """
    window_names = {w.id: w.name for w in enc.damage_windows} if enc else {}
    burn_names = {b.id: b.name for b in enc.burn_windows} if enc else {}
    hits = [
        (w.t_ms, f"{window_names.get(w.window_id, w.window_id)} #{w.occurrence}")
        for w in sorted(windows, key=lambda w: (w.t_ms, w.window_id, w.occurrence))
        if cutoff_ms is None or w.t_ms <= cutoff_ms
    ]
    opened = [
        ({u.cast_ref for u in b.offensives_used}, f"{burn_names.get(b.burn_id, b.burn_id)} #{b.occurrence}")
        for b in sorted(burns, key=lambda b: (b.start_ms, b.burn_id, b.occurrence))
        if cutoff_ms is None or b.start_ms <= cutoff_ms
    ]

    def words(c: CooldownUse, span: CastSpan) -> str | None:
        if cutoff_ms is not None and c.t_ms > cutoff_ms:
            return "after the wipe was decided"
        if c.category == "offensive":
            if span.end_ms is None or not opened:
                return None
            return _up_for([name for casts, name in opened if c.ref in casts]) or "between burn windows"
        if span.target == "raid":
            return None
        onto = f"on {span.recipient}" if span.target == "external" and span.recipient else None
        until = span.up_to_ms
        up = _up_for([name for t, name in hits if until is not None and c.t_ms <= t <= until])
        return ", ".join(said for said in (onto, up) if said) or None

    told = {c.ref: words(c, spans[c.ref]) for c in uses if c.category != "utility"}
    return {ref: said for ref, said in told.items() if said is not None}


__all__ = ["cooldown_met"]
