"""Neue Helden freischalten, Texte und Plätze aus den Bildern vom 29. und 30.12.2026."""

import json
import time

import pytest

from afkbot.tasks import heroes, roster


class NewHeroes:
    def __init__(self, game, count):
        self.game, self.count, self.taps = game, count, 0
        game.add("hall", [], {(133, 1218): self.unlock})
        game.screens["hall"]["texts"] = lambda: [
            ("Hands of Resonance", 207, 695), ("Resonance Heroes", 193, 1054),
            *([("Unlock", 133, 1288)] if self.count else [("Lvl.34", 133, 1288)]),
            ("Artifacts", 353, 1669), ("Equipment", 717, 1675),
        ]  # fmt: skip
        game.add(
            "treasure",
            [("Treasure Obtained", 535, 525), ("—· Tap to close", 510, 1812)],
            {(510, 1812): "hero"},
        )
        game.add("hero", [("Share", 996, 147), ("New", 477, 1263), ("Tap to continue", 541, 1806)],
                 {(541, 1806): "hall", (996, 147): lambda: pytest.fail("Geteilt!")})  # fmt: skip
        game.state = "hall"

    def unlock(self):
        self.taps += 1
        self.count -= 1
        self.game.state = "treasure"


def test_unlocks_all_new_heroes(game, tmp_path):
    world = NewHeroes(game, 2)
    bot = game.bot(tmp_path)
    assert heroes.unlock_heroes(bot) == 2
    assert (world.count, world.taps, game.state) == (0, 2, "hall")
    assert bot.notes == ["2 neue Helden freigeschaltet"]


def test_nothing_new(game, tmp_path):
    NewHeroes(game, 0)
    assert heroes.unlock_heroes(game.bot(tmp_path)) == 0
    assert game.taps == []


def test_question_about_diamonds_is_declined(game, tmp_path):
    world = NewHeroes(game, 1)
    game.screens["hall"]["actions"][(133, 1218)] = lambda: game.ask("Spend 300 Diamonds?", icon=True)
    bot = game.bot(tmp_path)
    assert heroes.unlock_heroes(bot) == 0
    assert (game.confirmed, game.popup, world.count, game.state) == ([], None, 1, "hall")
    assert len(game.taps) == 1


def test_tap_without_effect_ends_it(game, tmp_path):
    NewHeroes(game, 1)
    game.screens["hall"]["actions"].clear()
    assert heroes.unlock_heroes(game.bot(tmp_path)) == 0
    assert len(game.taps) == 1


def test_levelling_asks_for_a_new_scan(game, tmp_path):
    NewHeroes(game, 1)
    game.screens["overview"]["actions"][heroes.HALL] = "hall"
    game.state = "overview"
    file = tmp_path / "helden.json"
    hero = {"name": "Valen", "aufstieg": "Epic", "ex": 0}
    file.write_text(json.dumps({"gescannt": time.time(), "helden": [hero]}))
    assert roster.is_fresh(tmp_path, 7)
    heroes.level_up(game.bot(tmp_path))
    assert not roster.is_fresh(tmp_path, 7)
    assert roster.load(tmp_path)["helden"] == [hero]


def test_old_scan_is_noticed(game, tmp_path):
    """Im Scan stand nur Valen, in der Halle waren schon sieben Helden (30.12.2026)."""
    NewHeroes(game, 0)
    plain = game.screens["hall"]["texts"]
    game.screens["hall"]["texts"] = lambda: plain() + [("Lvl.60", 136 + 164 * i, 958) for i in range(5)]
    file = tmp_path / "helden.json"
    hero = {"name": "Valen", "aufstieg": "Elite", "ex": 0}
    file.write_text(json.dumps({"gescannt": time.time(), "helden": [hero]}))
    bot = game.bot(tmp_path)
    heroes._look_for_unknown(bot)
    assert bot.notes == ["3 neue Helden entdeckt, der helden_scan ist veraltet"]
    assert not roster.is_fresh(tmp_path, 7)
    heroes._look_for_unknown(bot)  # findet der Scan sie nicht, fragt er nicht jedes Mal wieder
    assert len(bot.notes) == 1
