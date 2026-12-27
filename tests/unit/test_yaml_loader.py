"""
tests/unit/test_yaml_loader.py

The app's YAML parser: libyaml when it is there, still a safe loader, and the same error type.
"""

from __future__ import annotations

import pytest
import yaml

from khadbot import yaml_loader


@pytest.mark.skipif(not yaml.__with_libyaml__, reason="PyYAML was built without libyaml")
def test_the_c_loader_is_used_when_available():
    assert yaml_loader.SAFE_LOADER is yaml.CSafeLoader


def test_it_parses_plain_data():
    assert yaml_loader.load_yaml("a: [1, 2.5, x]\nb: {c: null, d: true}\n") == {
        "a": [1, 2.5, "x"],
        "b": {"c": None, "d": True},
    }


@pytest.mark.parametrize("text", ["a: [1", "a: !!python/object/apply:os.getcwd []"])
def test_bad_or_unsafe_yaml_is_a_yaml_error(text):
    with pytest.raises(yaml.YAMLError):
        yaml_loader.load_yaml(text)
