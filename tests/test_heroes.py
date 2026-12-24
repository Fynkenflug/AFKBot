import pytest

from afkbot.tasks import TASKS


class Hall:
    """Resonating Hall eines neuen Kontos ohne "Level Up All". Texte vom 22. und 23.12.2026."""

    def __init__(self, game, levels, gold, cap=99):
        self.game, self.levels, self.gold, self.cap, self.open = game, list(levels), gold, cap, None
        game.screens["overview"]["actions"][(620, 1830)] = "hall"
        spots = (159, 341, 564, 766, 944)
        game.add("hall", [], {(x, 868): lambda i=i: self.show(i) for i, x in enumerate(spots)})
        game.screens["hall"]["texts"] = lambda: [
            ("Resonating Hall", 259, 66), ("Resonance Level: 20", 530, 638), ("Hands of Resonance", 207, 695),
            *((f"+Lvl. {level}", x, 958) for level, x in zip(self.levels, spots, strict=True)),
            ("Resonance Heroes", 193, 1054), ("Lvl.20", 152, 1284), ("Artifacts", 353, 1669),
            ("Equipment", 717, 1675),
        ]  # fmt: skip
        ascend = lambda: pytest.fail("Ascend angetippt")  # noqa: E731
        game.add("hero", [], {(778, 1767): self.level_up, (409, 1781): ascend})
        game.screens["hero"]["texts"] = self.hero
        plain = game.back
        game.back = lambda: setattr(game, "state", "hall") if game.state == "hero" else plain()

    def show(self, index):
        self.open, self.game.state = index, "hero"

    def hero(self):
        level = self.levels[self.open]
        button = "Level Up" if level < self.cap else "No Need to Level Up"
        return [("Cecia", 264, 109), ("Level", 789, 1499), (str(900 + level), 889, 1585), ("Ascend", 409, 1781),
                (button, 778, 1767), (f"{self.gold}K/580", 716, 1833)]  # fmt: skip

    def level_up(self):
        if self.gold and self.levels[self.open] < self.cap:
            self.gold -= 1
            self.levels[self.open] += 1


def run(game, tmp_path, steps=150):
    bot = game.bot(tmp_path, helden={"max_levelschritte": steps})
    TASKS["leveln"][1](bot)
    return bot.notes


def test_main_heroes_are_levelled_evenly_until_nothing_is_left(game, tmp_path):
    hall = Hall(game, [22, 21, 20, 20, 20], gold=27)
    assert run(game, tmp_path) == ["27 Levelschritte"]
    assert hall.gold == 0
    assert min(hall.levels) >= 22
    assert max(hall.levels) - min(hall.levels) <= 5


def test_stops_at_the_highest_level(game, tmp_path):
    hall = Hall(game, [48, 49, 50, 50, 50], gold=999, cap=50)
    run(game, tmp_path)
    assert hall.levels == [50] * 5


def test_limit_for_level_steps(game, tmp_path):
    hall = Hall(game, [20] * 5, gold=999)
    assert run(game, tmp_path, steps=12) == ["12 Levelschritte"]
    assert sum(hall.levels) == 112


def test_offer_to_buy_resources_is_declined(game, tmp_path):
    hall = Hall(game, [20] * 5, gold=9)
    game.screens["hero"]["actions"][(778, 1767)] = lambda: game.ask(
        "Use 100 Diamonds for more Gold?", icon=True
    )
    assert run(game, tmp_path) == ["0 Levelschritte"]
    assert game.confirmed == []
    assert hall.levels == [20] * 5


def test_first_back_only_closes_something_on_the_hero_page(game, tmp_path):
    """Auf Level 60 blieb die Heldenseite nach dem ersten "Zurück" offen (24.12.2026)."""
    Hall(game, [60] * 5, gold=9, cap=60)
    leave, presses = game.back, []

    def back():
        presses.append(game.state)
        if presses.count("hero") != 1:
            leave()

    game.back = back
    assert run(game, tmp_path) == ["0 Levelschritte"]
    assert presses[:2] == ["hero", "hero"]
