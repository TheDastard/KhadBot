"""
tests/unit/scripts/data/test_build_spec_roles.py

The specialization registry builder over small tables shaped like the game's: pet specs left out, the client's role
values named, an unknown role or class refused, output the API's loader reads back, and the command with the game's
reader replaced. No game or network.
"""

from __future__ import annotations

import csv
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers.scripts import load_script

from khadbot.encounter.spec_roles import load_spec_roles

script = load_script("data", "build_spec_roles")

CLASSES = [{"ID": "1", "Name_lang": "Warrior"}, {"ID": "6", "Name_lang": "Death Knight"}]


def _spec(spec_id: int, class_id: int, name: str, role: int) -> dict[str, str]:
    return {"ID": str(spec_id), "ClassID": str(class_id), "Name_lang": name, "Role": str(role)}


def test_specs_are_named_and_pets_left_out():
    specs = [
        _spec(73, 1, "Protection", 0),
        _spec(71, 1, "Arms", 2),
        _spec(74, 0, "Ferocity", 2),
        _spec(250, 6, "Blood", 0),
    ]
    assert script.spec_roles(specs, CLASSES) == {
        71: {"class": "Warrior", "spec": "Arms", "role": "damage"},
        73: {"class": "Warrior", "spec": "Protection", "role": "tank"},
        250: {"class": "Death Knight", "spec": "Blood", "role": "tank"},
    }


def test_an_unknown_role_or_class_stops_the_build():
    with pytest.raises(ValueError, match="role 3"):
        script.spec_roles([_spec(73, 1, "Protection", 3)], CLASSES)
    with pytest.raises(ValueError, match="class 9"):
        script.spec_roles([_spec(265, 9, "Affliction", 2)], CLASSES)


def test_the_output_loads(tmp_path):
    specs = script.spec_roles([_spec(73, 1, "Protection", 0), _spec(250, 6, 'Blood "Tank"', 1)], CLASSES)
    path = tmp_path / "spec_roles.yaml"
    path.write_text(script.render(specs, "12.1.7.1"), encoding="utf-8")
    roles = load_spec_roles(path)
    assert roles.role(73) == "tank" and roles.role(250) == "healer"
    assert roles.by_id[250].spec == 'Blood "Tank"'


def test_main_writes_the_registry_from_the_games_tables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tables = {"ChrSpecialization": [_spec(73, 1, "Protection", 0)], "ChrClasses": CLASSES}
    calls: list[tuple] = []

    def export_tables(names, *, build=None):
        calls.append((list(names), build))
        for name in names:
            with (tmp_path / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(tables[name][0]))
                writer.writeheader()
                writer.writerows(tables[name])
        return SimpleNamespace(build="12.1.7.1", raw=tmp_path)

    monkeypatch.setattr(script, "export_tables", export_tables)
    out = tmp_path / "spec_roles.yaml"

    assert script.main(["--out", str(out)]) == 0
    assert calls == [(["ChrSpecialization", "ChrClasses"], None)]
    assert "# Build: wow 12.1.7.1." in out.read_text(encoding="utf-8")
    assert load_spec_roles(out).role(73) == "tank"


def test_main_says_why_the_game_could_not_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def export_tables(names, *, build=None):
        raise script.ClientDataError(f"{build} is not installed")

    monkeypatch.setattr(script, "export_tables", export_tables)
    out = tmp_path / "spec_roles.yaml"

    assert script.main(["--out", str(out), "--build", "1.2.3.4"]) == 1
    assert "1.2.3.4 is not installed" in capsys.readouterr().err
    assert not out.exists()
