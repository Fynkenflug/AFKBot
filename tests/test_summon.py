import pytest

from afkbot.config import DEFAULTS
from afkbot.errors import NotAvailable
from afkbot.tasks import TASKS


def test_preview_saves_pictures_and_summons_nothing(game, tmp_path):
    game.screens["overview"]["actions"][(310, 1830)] = "house"
    game.add("house", [("Noble Tavern", 400, 700), ("Emporium", 800, 900)], {(400, 700): "tavern"})
    game.add("tavern", [("All-Hero Recruitment", 540, 200), ("Recruit 1", 300, 1700)])
    TASKS["beschwoeren_vorschau"][1](game.bot(tmp_path))
    assert [t for t in game.taps if t[0] == "tavern"] == []
    assert game.confirmed == [] and game.state == "overview"
    for name in ("mystical_house", "beschwoeren_vorschau"):
        assert list((tmp_path / "debug").glob(f"*{name}.png"))


def test_unknown_house_is_only_photographed(game, tmp_path):
    game.screens["overview"]["actions"][(310, 1830)] = "house"
    game.add("house", [("Emporium", 800, 900)])
    with pytest.raises(NotAvailable):
        TASKS["beschwoeren_vorschau"][1](game.bot(tmp_path))
    assert [t for t in game.taps if t[0] == "house"] == []
    assert list((tmp_path / "debug").glob("*mystical_house.png"))


def test_preview_is_not_part_of_the_normal_run():
    assert "beschwoeren_vorschau" not in DEFAULTS["ablauf"]["aufgaben"]
