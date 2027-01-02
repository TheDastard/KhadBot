"""
encounter/config_files/base.py

What every config model shares: the strict base model and the difficulties.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    """Unknown keys are errors, so a typo in an authored file never passes silently."""

    model_config = ConfigDict(extra="forbid", frozen=True)


Difficulty = Literal["lfr", "normal", "heroic", "mythic"]

# WCL fight ``difficulty`` codes. Heroic (4) and Mythic (5) are confirmed on recorded reports (docs/wcl/report-data.md).
WCL_DIFFICULTY: dict[int, Difficulty] = {1: "lfr", 3: "normal", 4: "heroic", 5: "mythic"}
_DIFFICULTY_ORDER: list[Difficulty] = ["lfr", "normal", "heroic", "mythic"]
