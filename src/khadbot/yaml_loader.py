"""
yaml_loader.py

The one way the app parses YAML: PyYAML's safe loader, through libyaml when PyYAML was built with it. libyaml's loader
is about eight times faster than the pure-Python one ``yaml.safe_load`` always uses, with the same results.
"""

from __future__ import annotations

from typing import Any

import yaml

SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load_yaml(text: str) -> Any:
    """Parse one YAML document.

    Raises:
        yaml.YAMLError: ``text`` is not valid YAML.
    """
    return yaml.load(text, Loader=SAFE_LOADER)  # noqa: S506 (a safe loader)
