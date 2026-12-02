"""
blizzard/__init__.py

Blizzard's Game Data API, as far as KhadBot uses it: the client-credentials token and the achievement and spell
media lookups that give boss thumbnails' and cooldown spells' icon URLs (``docs/game-art.md``).
"""

from __future__ import annotations

from khadbot.blizzard.client import (
    BlizzardAPIError,
    BlizzardAuthError,
    BlizzardClient,
    BlizzardError,
    BlizzardNotFoundError,
    BlizzardRateLimitedError,
    BlizzardUnavailableError,
)

__all__ = [
    "BlizzardAPIError",
    "BlizzardAuthError",
    "BlizzardClient",
    "BlizzardError",
    "BlizzardNotFoundError",
    "BlizzardRateLimitedError",
    "BlizzardUnavailableError",
]
