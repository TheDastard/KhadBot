"""
simc/__init__.py

SimulationCraft's generated game-client data, for any part of KhadBot that needs spells, talents and their
numbers for a game build.

    codes.py        effect, aura and target codes from SimC's data_enums.hh, with their names, and a check
                    against that header
    client_data.py  parse the engine/dbc/generated tables into spells, effects, labels, talents, set bonuses,
                    descriptions and player spells
    modifiers.py    which talents, set bonuses and class spells change a spell's cooldown or charges
    fetch.py        download those tables and data_enums.hh from the SimC repository, pinned to a commit

The encounter registries' proposals built on this data live in ``encounter/registry_candidates.py``.
"""

from __future__ import annotations
