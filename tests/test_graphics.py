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
        self.animation = "Random (Optimal)"
        game.screens["account"]["actions"][(658, 265)] = "battle"
        game.add("battle", [*TABS, ("Play Ultimate Animation", 338, 737), *((t, x, 833) for t, x in ANIMATION)],
                 {(908, 832): lambda: setattr(self, "animation", "Never")})  # fmt: skip
        picture = game.screenshot
        game.screenshot = lambda: self.paint(picture())
        plain, game.tap = game.tap, lambda x, y: self.tap(x, y) if game.state == "graphics" else plain(x, y)
        game.swipe = lambda *_a: setattr(self, "low", True)

    def paint(self, image):
        if self.game.state == "battle":
            image[799:868] = (248, 252, 253)
            x = dict(ANIMATION)[self.animation]
            image[799:868, x - 90 : x + 90] = (90, 160, 100)
        return image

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
        if (x, y) == (658, 265):
            self.game.state = "battle"
            return
        self.open = next((name for name, top in self.rows().items() if abs(top - y) < 40 and x > 600), None)


ANIMATION = [("Every Login", 178), ("Random (Optimal)", 423), ("Always", 665), ("Never", 908)]
GOAL = {"Frame Rate Cap": "30 (Optimal)", "Power Mode": "Balanced (Optimal)", "Quality": "Energy Saver"}


def test_sets_everything_to_low(game, tmp_path):
    page = Settings(game)
    bot = game.bot(tmp_path)
    graphics.run(bot)
    assert (page.values, page.animation) == (GOAL, "Never")
    assert bot.notes == [
        "Grafik umgestellt, Frame Rate Cap: 30, Power Mode: Balanced, Quality: Energy Saver, Ultimate-Animation: aus"
    ]
    assert game.state == "overview"


def test_touches_nothing_when_already_low(game, tmp_path):
    page = Settings(game, **GOAL)
    page.animation = "Never"
    graphics.run(game.bot(tmp_path))
    assert page.tapped == [(658, 265)]  # nur der Reiter "Battle"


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


def test_only_the_animation_is_added_after_an_older_run(game, tmp_path):
    """Wer die Grafik schon umgestellt hat, bekommt nur die Animation dazu, die übrigen Werte bleiben."""
    page = Settings(game, Quality="HD")
    (tmp_path / graphics.FILE).write_text('{"fertig": true}', encoding="utf-8")
    graphics.once(game.bot(tmp_path, grafik={"automatisch": True}))
    assert (page.values["Quality"], page.animation) == ("HD", "Never")


def test_animation_that_does_not_change_is_an_error(game, tmp_path):
    page = Settings(game, **GOAL)
    page.animation = "Always"
    game.screens["battle"]["actions"].clear()
    with pytest.raises(BotError, match="Animation"):
        graphics.run(game.bot(tmp_path))
