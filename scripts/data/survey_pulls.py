"""
scripts/data/survey_pulls.py

Survey ingested pulls before writing an encounter file (`docs/encounter/ptr-drafting.md`): what the enemies did and
what it cost the raid, read straight from the local event store (``KHADBOT_DATA_DIR/events/<code>/``). It needs no
encounter file, calls no API and spends nothing. Ingest the report first.

Per pull, or summed over the pulls given:

- ``damage``: enemy damage taken by players, per ability: total, hits, players hit, first hit, source NPC IDs,
  median and largest hit before mitigation, killing blows.
- ``casts``: enemy casts and cast starts, per ability: count, source NPC IDs, distinct targets, first cast, median
  gap, and the first cast times.
- ``auras``: buffs and debuffs enemies put on players: applications, players, first time, largest stack.
- ``units``: enemy units by NPC ID: first and last event, instances, events, and the lowest health seen.
- ``deaths``: per pull, the time and killing ability of each player death (actor IDs, never names).

    uv run python scripts/data/survey_pulls.py <code> <fight> [<fight> ...] [--only damage,casts] [--rows 60]

Spell names come from the report's ``abilities.json``; NPC IDs from ``actors.parquet``. Every number covers the
pulls given; pass one fight to see a single pull's timings.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import polars as pl
from dotenv import load_dotenv

SECTIONS = ("damage", "casts", "auras", "units", "deaths")
AURA_TYPES = ["applydebuff", "applybuff", "applydebuffstack", "applybuffstack"]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_pulls(events_dir: Path, fights: list[int], allies: set[int]) -> pl.DataFrame:
    """The event frames of the fights, with ``type`` / ``data_type`` as strings, a ``fight`` column and ``enemy``."""
    frames = [
        pl.read_parquet(events_dir / f"{f}.parquet")
        .with_columns(pl.col("type").cast(pl.String), pl.col("data_type").cast(pl.String))
        .with_columns(pl.lit(f).alias("fight"))
        for f in fights
    ]
    return mark_enemies(pl.concat(frames, how="vertical_relaxed"), allies)


def mark_enemies(df: pl.DataFrame, allies: set[int]) -> pl.DataFrame:
    """Add ``enemy``: the source is neither a friendly player nor one of ``allies`` (players' pets and summons,
    such as Anti-Magic Zone, which WCL doesn't count as friendly)."""
    return df.with_columns(
        (~pl.col("source_friendly").fill_null(False) & ~pl.col("source_id").is_in(list(allies))).alias("enemy")
    )


def _enemy_source(df: pl.DataFrame) -> pl.DataFrame:
    return df.filter(pl.col("enemy"))


def _with_names(df: pl.DataFrame, abilities: dict[int, str]) -> pl.DataFrame:
    return df.with_columns(
        pl.col("ability_id").map_elements(lambda a: abilities.get(a, "?"), return_dtype=pl.String).alias("name")
    )


def _npc_ids(df: pl.DataFrame, col: str, game_ids: dict[int, int]) -> pl.DataFrame:
    return df.with_columns(
        pl.col(col)
        .map_elements(lambda ids: ",".join(sorted({str(game_ids.get(i)) for i in ids})), return_dtype=pl.String)
        .alias(col)
    )


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


def damage(df: pl.DataFrame, abilities: dict[int, str], game_ids: dict[int, int]) -> pl.DataFrame:
    hits = _enemy_source(df).filter((pl.col("type") == "damage") & pl.col("target_friendly"))
    kills = (
        df.filter((pl.col("type") == "death") & pl.col("target_friendly"))
        .group_by("ability_id")
        .agg(pl.len().alias("killing_blows"))
    )
    out = (
        hits.group_by("ability_id")
        .agg(
            pl.col("amount").sum().alias("total"),
            pl.len().alias("hits"),
            pl.col("target_id").n_unique().alias("players"),
            (pl.col("t_ms").min() / 1000).round(1).alias("first_s"),
            pl.col("source_id").unique().alias("npcs"),
            pl.col("unmitigated").median().alias("median_unmitigated"),
            pl.col("unmitigated").max().alias("max_unmitigated"),
        )
        .join(kills, on="ability_id", how="left")
        .with_columns(pl.col("killing_blows").fill_null(0))
        .sort("total", descending=True)
    )
    out = _npc_ids(_with_names(out, abilities), "npcs", game_ids)
    return out.select("ability_id", "name", "total", "hits", "players", "first_s", "npcs",
                      "median_unmitigated", "max_unmitigated", "killing_blows")  # fmt: skip


def casts(df: pl.DataFrame, abilities: dict[int, str], game_ids: dict[int, int], times: int = 12) -> pl.DataFrame:
    rows = _enemy_source(df).filter(pl.col("type").is_in(["cast", "begincast"])).sort("fight", "t_ms")
    out = rows.group_by("ability_id", "type").agg(
        pl.len().alias("count"),
        pl.col("source_id").unique().alias("npcs"),
        pl.col("target_id").drop_nulls().n_unique().alias("targets"),
        (pl.col("t_ms").min() / 1000).round(1).alias("first_s"),
        (pl.col("t_ms").diff().over("fight").filter(pl.col("t_ms").diff().over("fight") > 0).median() / 1000)
        .round(1)
        .alias("median_gap_s"),
        (pl.col("t_ms").head(times) / 1000).round(1).alias("first_times_s"),
    )
    out = _npc_ids(_with_names(out, abilities), "npcs", game_ids).sort("ability_id", "type")
    return out.select("ability_id", "name", "type", "count", "npcs", "targets", "first_s", "median_gap_s",
                      "first_times_s")  # fmt: skip


def auras(df: pl.DataFrame, abilities: dict[int, str]) -> pl.DataFrame:
    rows = _enemy_source(df).filter(pl.col("type").is_in(AURA_TYPES) & pl.col("target_friendly"))
    out = rows.group_by("ability_id", "type").agg(
        pl.len().alias("count"),
        pl.col("target_id").n_unique().alias("players"),
        (pl.col("t_ms").min() / 1000).round(1).alias("first_s"),
        pl.col("stack").max().alias("max_stack"),
    )
    return (
        _with_names(out, abilities)
        .sort("ability_id", "type")
        .select("ability_id", "name", "type", "count", "players", "first_s", "max_stack")
    )


def units(df: pl.DataFrame, game_ids: dict[int, int], names: dict[int, str]) -> pl.DataFrame:
    """Enemy units by NPC ID. Health is WCL's ``hitPoints`` on the unit's own casts and on hits it takes."""
    enemy_ids = set(_enemy_source(df)["source_id"].drop_nulls().unique().to_list())
    own = df.filter(pl.col("source_id").is_in(enemy_ids)).select(
        pl.col("source_id").alias("unit"), "t_ms", "source_instance", "fight",
        pl.when(pl.col("type").is_in(["cast", "begincast"])).then(pl.col("hp_pct")).alias("hp"),
    )  # fmt: skip
    hit = df.filter(pl.col("target_id").is_in(enemy_ids) & (pl.col("type") == "damage")).select(
        pl.col("target_id").alias("unit"), "t_ms", pl.col("target_instance").alias("source_instance"), "fight",
        pl.col("hp_pct").alias("hp"),
    )  # fmt: skip
    rows = pl.concat([own, hit], how="vertical_relaxed").with_columns(
        pl.col("unit").replace_strict(game_ids, default=None, return_dtype=pl.Int64).alias("npc_id")
    )
    out = rows.group_by("npc_id").agg(
        pl.col("unit").first().alias("actor"),
        (pl.col("t_ms").min() / 1000).round(1).alias("first_s"),
        (pl.col("t_ms").max() / 1000).round(1).alias("last_s"),
        pl.struct("fight", "source_instance").n_unique().alias("instances"),
        pl.len().alias("events"),
        pl.col("hp").min().round(1).alias("lowest_hp_pct"),
    )
    out = out.with_columns(
        pl.col("actor").map_elements(lambda a: names.get(a, "?"), return_dtype=pl.String).alias("name")
    )
    return out.sort("first_s").select("npc_id", "name", "first_s", "last_s", "instances", "events", "lowest_hp_pct")


def deaths(df: pl.DataFrame, abilities: dict[int, str]) -> pl.DataFrame:
    rows = df.filter((pl.col("type") == "death") & pl.col("target_friendly")).sort("fight", "t_ms")
    out = rows.select("fight", (pl.col("t_ms") / 1000).round(1).alias("t_s"), pl.col("target_id").alias("actor"),
                      "ability_id")  # fmt: skip
    return _with_names(out, abilities)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("code", help="WarcraftLogs report code (already ingested)")
    p.add_argument("fights", nargs="+", type=int, help="fight IDs")
    p.add_argument("--only", default=",".join(SECTIONS), help=f"comma-separated sections: {', '.join(SECTIONS)}")
    p.add_argument("--rows", type=int, default=60, help="rows per table")
    args = p.parse_args(argv)
    load_dotenv()
    from khadbot.config import EncounterConfig

    events_dir = Path(EncounterConfig().data_dir) / "events" / args.code
    missing = [f for f in args.fights if not (events_dir / f"{f}.parquet").exists()]
    if missing:
        print(f"not in {events_dir}: fights {missing}; ingest the report first", file=sys.stderr)
        return 1
    abilities = {int(k): v for k, v in json.loads((events_dir / "abilities.json").read_text("utf-8")).items()}
    actors = pl.read_parquet(events_dir / "actors.parquet")
    game_ids = dict(zip(actors["actor_id"].to_list(), actors["game_id"].to_list(), strict=True))
    names = dict(zip(actors["actor_id"].to_list(), actors["name"].to_list(), strict=True))
    allies = set(actors.filter(pl.col("kind").is_in(["player", "pet"]))["actor_id"].to_list())
    df = load_pulls(events_dir, args.fights, allies)

    pl.Config.set_tbl_rows(args.rows)
    pl.Config.set_tbl_cols(-1)
    pl.Config.set_tbl_width_chars(250)
    pl.Config.set_fmt_str_lengths(40)
    pl.Config.set_fmt_table_cell_list_len(12)
    tables = {
        "damage": lambda: damage(df, abilities, game_ids),
        "casts": lambda: casts(df, abilities, game_ids),
        "auras": lambda: auras(df, abilities),
        "units": lambda: units(df, game_ids, names),
        "deaths": lambda: deaths(df, abilities),
    }
    print(f"{args.code} fights {args.fights}: {len(df)} events")
    for section in args.only.split(","):
        print(f"\n== {section}")
        print(tables[section.strip()]())
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # names and tables aren't cp1252
    sys.exit(main())
