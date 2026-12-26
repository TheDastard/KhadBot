"""
encounter/analysis/dispels.py

Dispels of auras on friendly actors, each paired with the aura's application. The annotated frame's Dispels rows
(type ``dispel``) carry the dispeller in ``source_id``, the dispel spell in ``ability_id``, the dispelled aura in
``extra_ability_id`` and its carrier in ``target_id`` (recorded fixture ``H7z1fqDXjRTFnbtg`` fight 15). A pet
dispeller (Poison Cleansing Totem) is named by its owner. Each dispel's ``event_ref`` is the event ref of its own
Dispels row, so a dispel resolves and can be shared like any event. Computed at request time for the pull timeline (and,
from the same rows, for the replay's scene); never feeds the digest or the analyst.
"""

from __future__ import annotations

from typing import NamedTuple

import polars as pl

from khadbot.encounter.annotate import Annotated, type_is
from khadbot.encounter.models import Actor, Ref, make_ref

# Rows that put the aura on its carrier anew; stacks and refreshes leave its application where it was.
_APPLY = ("applydebuff", "applybuff")


class Dispel(NamedTuple):
    event_ref: Ref  # the event ref of the dispel's own row
    t_ms: int
    aura_id: int
    aura: str | None  # the ability table's name, None when it has none
    applied_ms: int | None  # the latest application of the aura on the player before the dispel; None if none
    player: str
    dispeller: str | None  # None when the row names no source
    spell_id: int
    spell: str | None


def friendly_dispel_rows(events: pl.DataFrame) -> pl.DataFrame:
    """The Dispels rows that name an aura taken off a friendly actor, in ``seq`` order."""
    return events.filter(
        type_is("dispel")
        & pl.col("target_friendly").fill_null(False)
        & pl.col("extra_ability_id").is_not_null()
        & pl.col("target_id").is_not_null()
    ).sort("seq")


def dispels(a: Annotated, actors: list[Actor], abilities: dict[int, str]) -> list[Dispel]:
    """
    Every dispel of an aura on a friendly actor, in ``seq`` order, with when the aura was applied: the latest
    ``applydebuff`` or ``applybuff`` row of that aura on that actor before the dispel (None when the log has none).
    The dispeller is the pet's owner when a pet dispelled.
    """
    frame = a.frame
    rows = friendly_dispel_rows(frame)
    if rows.is_empty():
        return []
    applies: dict[tuple[int, int], list[tuple[int, int]]] = {}
    pairs = set(rows.select("target_id", "extra_ability_id").rows())
    aura_ids = sorted({aura for _, aura in pairs})
    for seq, t, target, aura in (
        frame.filter(type_is(*_APPLY) & pl.col("ability_id").is_in(aura_ids))
        .sort("seq")
        .select("seq", "t_ms", "target_id", "ability_id")
        .rows()
    ):
        if (target, aura) in pairs:
            applies.setdefault((target, aura), []).append((seq, t))

    by_id = {x.actor_id: x for x in actors}

    def name(actor_id: int) -> str:
        actor = by_id.get(actor_id)
        return actor.name if actor else f"actor-{actor_id}"

    def dispeller(actor_id: int) -> str:
        actor = by_id.get(actor_id)
        if actor is not None and actor.kind == "pet" and actor.owner_id is not None:
            return name(actor.owner_id)
        return name(actor_id)

    out = []
    for seq, t, source, target, spell, aura in rows.select(
        "seq", "t_ms", "source_id", "target_id", "ability_id", "extra_ability_id"
    ).rows():
        before = [at for s, at in applies.get((target, aura), []) if s < seq]
        out.append(
            Dispel(
                event_ref=make_ref(a.pull.pull_key, "event", seq),
                t_ms=t,
                aura_id=aura,
                aura=abilities.get(aura),
                applied_ms=before[-1] if before else None,
                player=name(target),
                dispeller=dispeller(source) if source is not None and source >= 0 else None,
                spell_id=spell,
                spell=abilities.get(spell),
            )
        )
    return out
