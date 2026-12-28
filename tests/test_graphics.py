"""Grafik auf sparsam stellen. Texte und Plätze aus den echten Bildern vom 29.12.2026."""

import pytest

from afkbot.errors import BotError
from afkbot.tasks import graphics

OPTIONS = {
    "Frame Rate Cap": [("30 (Optimal)", -389), ("60", -258), ("Unlimited", -126)],
    "Power Mode": [("Balanced (Optimal)", -257), ("Performance", -126)],
    "Quality": [
        ("Energy Saver", 128),
        ("Smooth", 257),
        ("Standard", 389),
        ("HD", 521),
        ("Superb (Optimal)", 656),
    ],
}
TABS = [("Settings", 185, 268), ("Graphics", 420, 266), ("Battle", 658, 265), ("Others", 897, 265)]


class Settings:
    def __init__(self, game, **values):
        self.values = {
            "Frame Rate Cap": "Unlimited",
            "Power Mode": "Performance",
            "Quality": "Superb (Optimal)",
        }
        self.values |= values
        self.game, self.open, self.low, self.stuck, self.tapped = game, None, False, False, []
        game.screens["overview"]["texts"] += [("Purchase", 224, 152)]
        game.screens["overview"]["actions"][graphics.AVATAR] = "profile"
        game.add("profile", [("Settings", 1004, 529), ("Namecard", 1004, 660), ("Share", 1005, 1139)],
                 {(1004, 481): "account"})  # fmt: skip
        game.add("account", [*TABS, ("User Center", 300, 600), ("Log Out", 300, 800), ("Delete Account", 300, 950)],
                 {(300, 600): self.never, (300, 800): self.never, (420, 266): "graphics"})  # fmt: skip
        game.add("graphics", [])
        game.screens["graphics"]["texts"] = self.texts
        plain, game.tap = game.tap, lambda x, y: self.tap(x, y) if game.state == "graphics" else plain(x, y)
        game.swipe = lambda *_a: setattr(self, "low", True)

    def never(self):
        pytest.fail("Auf der Kontoseite getippt!")

    def rows(self):
        if self.low:
            return {"Power Mode": 395, "Quality": 688}
        return {"Frame Rate Cap": 1231, "Power Mode": 1376}

    def options(self):
        return [(t, 811, self.rows()[self.open] + dy) for t, dy in OPTIONS[self.open]] if self.open else []

    def texts(self):
        rows = [(name + "①", 232, y - 8) for name, y in self.rows().items()]
        values = [(self.values[name], 798, y) for name, y in self.rows().items()]
        reset = [] if self.low else [("Performance", 220, 1121), ("Reset", 869, 821)]
        return [*TABS, *reset, *rows, *values, *self.options()]

    def tap(self, x, y):
        assert (x, y) != (869, 821)
        self.tapped.append((x, y))
        for text, _, top in self.options():
            if abs(top - y) < 40:
                if not self.stuck:
                    self.values[self.open] = text
                self.open = None
                return
        self.open = next((name for name, top in self.rows().items() if abs(top - y) < 40 and x > 600), None)


GOAL = {"Frame Rate Cap": "30 (Optimal)", "Power Mode": "Balanced (Optimal)", "Quality": "Energy Saver"}


def test_sets_everything_to_low(game, tmp_path):
    page = Settings(game)
    bot = game.bot(tmp_path)
    graphics.run(bot)
    assert page.values == GOAL
    assert bot.notes == ["Grafik umgestellt, Frame Rate Cap: 30, Power Mode: Balanced, Quality: Energy Saver"]
    assert game.state == "overview"


def test_touches_nothing_when_already_low(game, tmp_path):
    page = Settings(game, **GOAL)
    graphics.run(game.bot(tmp_path))
    assert page.tapped == []


def test_change_that_does_not_stick_is_an_error(game, tmp_path):
    Settings(game).stuck = True
    with pytest.raises(BotError, match="nicht auf '30'"):
        graphics.run(game.bot(tmp_path))


def test_only_once_and_only_when_wanted(game, tmp_path):
    page = Settings(game)
    graphics.once(game.bot(tmp_path))
    assert page.tapped == []  # in den Vorgaben aus
    bot = game.bot(tmp_path, grafik={"automatisch": True})
    graphics.once(bot)
    assert page.values == GOAL
    assert bot.notes == []
    page.values["Quality"] = "HD"  # von Hand umgestellt, das bleibt so
    graphics.once(bot)
    assert page.values["Quality"] == "HD"


def test_failure_does_not_stop_the_run_and_ends_after_three_tries(game, tmp_path):
    page = Settings(game)
    page.stuck = True
    bot = game.bot(tmp_path, grafik={"automatisch": True})
    for _ in range(graphics.MAX_TRIES):
        graphics.once(bot)
        assert game.state == "overview"
    page.tapped.clear()
    graphics.once(bot)
    assert page.tapped == []


def test_waits_for_the_overview(game, tmp_path):
    page = Settings(game)
    game.add("fight", [("Battle", 633, 1789)])
    game.state = "fight"
    graphics.once(game.bot(tmp_path, grafik={"automatisch": True}))
    assert (game.state, page.tapped) == ("fight", [])
