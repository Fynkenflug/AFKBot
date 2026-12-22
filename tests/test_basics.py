import tomllib
from pathlib import Path

import pytest

from afkbot import config
from afkbot.device import candidate_addresses, parse_bluestacks_ports
from afkbot.tasks import TASKS
from afkbot.vision import matches

ROOT = Path(__file__).resolve().parent.parent


def test_shipped_config_matches_defaults():
    assert tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8")) == config.DEFAULTS
    assert set(config.DEFAULTS["ablauf"]["aufgaben"]) <= set(TASKS)


@pytest.mark.parametrize("text", ["[kampf]\nversuhce = 3", "[kampf]\nversuche = 'x'", "[neu]\na=1", "kaputt"])
def test_bad_config_is_explained(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text)
    with pytest.raises(ValueError, match="config.toml"):
        config.load(path)


def test_text_matching():
    assert matches("Read Al", "Read All")
    assert matches("Send & Receive", "Send & Receive")
    assert not matches("Auto Battle", "Battle")
    assert not matches("Battle Modes", "Battle")
    assert not matches("Supreme Arena", "Arena")
    assert not matches("Claimed", "Claim")


def test_bluestacks_ports(tmp_path, monkeypatch):
    text = 'bst.instance.Pie64.status.adb_port="5555"\nbst.instance.Pie64_1.status.adb_port="5565"\n'
    assert parse_bluestacks_ports(text) == ["5555", "5565"]
    folder = tmp_path / "BlueStacks_nxt"
    folder.mkdir()
    (folder / "bluestacks.conf").write_text(text)
    monkeypatch.setenv("ProgramData", str(tmp_path))
    assert candidate_addresses() == ["127.0.0.1:5555", "127.0.0.1:5565"]


def test_own_config_wins(tmp_path):
    (tmp_path / "config.toml").write_text("[kampf]\nversuche = 3\naufstellungen = 4\n")
    (tmp_path / "eigene-config.toml").write_text("[kampf]\nversuche = 7\n")
    loaded = config.load(tmp_path / "config.toml")["kampf"]
    assert (loaded["versuche"], loaded["aufstellungen"], loaded["max_siege"]) == (7, 4, 100)
    (tmp_path / "eigene-config.toml").write_text("[kampf]\nversuche = true\n")
    with pytest.raises(ValueError, match="eigene-config.toml"):
        config.load(tmp_path / "config.toml")


def test_example_config_is_valid_when_uncommented(tmp_path):
    lines = (ROOT / "eigene-config.beispiel.toml").read_text(encoding="utf-8").splitlines()
    start = lines.index("# [ablauf]")
    text = "\n".join(line.removeprefix("# ") for line in lines[start:])
    (tmp_path / "eigene-config.toml").write_text(text, encoding="utf-8")
    assert config.load(tmp_path / "config.toml")["guide"]["phase"] == "mittel"
