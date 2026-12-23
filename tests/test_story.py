import cv2
import numpy as np
import pytest

from afkbot.config import DEFAULTS
from afkbot.errors import NotAvailable
from afkbot.tasks import TASKS, story

BAR = [
    ("AFK Progress", 96, 1860), ("Mystical", 311, 1877), ("Resonating", 614, 1878), ("Battle Modes", 463, 1890),
    ("Guild", 769, 1890), ("1st", 226, 126), ("Purchase", 225, 152), ("New", 1023, 50),
]  # fmt: skip
SUMMARY = " In the cave, you find 50 pouches of gold embroidered with the heraldry of the Franz clan."
FORMATION = [
    ("10,909", 152, 65), ("Cliff-Bottom Cave (40, 21)", 551, 65), ("Lvl. 28", 485, 260), ("Lvl. 31", 345, 543),
    ("Lvl. 31", 567, 621), ("Lvl.31", 135, 1372), ("Battle", 633, 1789),
]  # fmt: skip
VICTORY = [
    ("VICTORY", 554, 374),
    ("Victory Rewards", 536, 1240),
    ("620", 576, 1486),
    ("Tap to close", 540, 1770),
]


class World:
    """Läuft nach "Track" zum Ziel. Dort warten der Reihe nach die Ereignisse aus plan."""

    def __init__(self, game, plan):
        self.game, self.plan, self.done = game, list(plan), 0
        self.walk_until = -1.0
        self.at_goal = False
        game.add("overview", [], {story.TRACK: self.track, story.USE: self.use})
        game.screens["overview"]["texts"] = self.texts
        game.add("talk", [("Chippy", 203, 1308), ("Magister, look!", 521, 1413), ("Skip", 997, 1851)],
                 {(997, 1851): lambda: game.ask(story.SKIP_QUESTION + "?" + SUMMARY, then=self.next)})  # fmt: skip
        game.add("formation", FORMATION, {(633, 1789): "fight"})
        game.add("fight", [])
        game.screens["fight"]["texts"] = self.fight
        game.add("victory", VICTORY, {(540, 1770): self.next})
        game.add("defeat", [("DEFEAT", 540, 300), ("Retry", 749, 1826)])
        game.add("puzzle", [("Rotate the mirror", 540, 600)])
        self.fight_end = None
        plain = game.screenshot

        def screenshot():
            image = plain()
            if game.state == "overview" and not game.popup:
                if game.now < self.walk_until:
                    image[300:1000, 200:900] = int(game.now * 77) % 200 + 20
                elif self.at_goal and self.plan and self.plan[0] != "nichts":
                    cv2.circle(image, story.USE, 70, (225, 230, 232), -1)
            return image

        game.screenshot = screenshot

    def texts(self):
        return [*BAR, ("Starter Story", 759, 361), ("Vineyard's Secret", 840, 412),
                (f"Investigate the West ({self.done}/9)", 848, 494), ("Track", 778, 1461)]  # fmt: skip

    def track(self):
        if not self.at_goal and self.plan and self.plan[0] != "nichts":
            self.walk_until, self.at_goal = self.game.now + 12, True

    def use(self):
        if self.at_goal and self.plan and self.game.now >= self.walk_until:
            self.game.state = {"kampf": "formation", "verloren": "formation"}.get(self.plan[0], self.plan[0])

    def fight(self):
        self.fight_end = self.fight_end or self.game.now + 100
        if self.game.now < self.fight_end:
            return []  # auch ohne lesbare Kampfzeit wartet der Bot das Ende ab
        self.fight_end = None
        self.game.state = "defeat" if self.plan[0] == "verloren" else "victory"
        return []

    def next(self):
        self.plan.pop(0)
        self.done += 1
        self.at_goal = False
        self.game.state = "overview"


def run(game, tmp_path, **config):
    bot = game.bot(tmp_path, story=config)
    TASKS["story"][1](bot)
    return bot.notes


def test_plays_through_talks_and_fights(game, tmp_path):
    world = World(game, ["talk", "kampf", "talk", "nichts"])
    notes = run(game, tmp_path)
    assert world.plan == ["nichts"]
    assert notes[0] == "Story: 3 Schritte, 1 Kämpfe, 2 Gespräche übersprungen"
    assert "Investigate the West (3/9)" in notes[1]
    assert "Rätsel" in notes[2]
    assert list((tmp_path / "debug").glob("*story.png"))


def test_defeat_stops_without_retry(game, tmp_path):
    World(game, ["verloren"])
    assert "Kampf verloren" in run(game, tmp_path)[-1]
    assert [t for t in game.taps if t[0] == "defeat"] == []


def test_unknown_screen_is_left_to_the_player(game, tmp_path):
    World(game, ["puzzle"])
    assert "Unbekannter Bildschirm" in run(game, tmp_path)[-1]
    assert [t for t in game.taps if t[0] == "puzzle"] == []
    assert game.state == "puzzle"


def test_question_with_a_price_symbol_is_declined(game, tmp_path):
    World(game, ["talk"])
    skip = lambda: game.ask(story.SKIP_QUESTION + "?", icon=True)  # noqa: E731
    game.screens["talk"]["actions"][(997, 1851)] = skip
    run(game, tmp_path)
    assert game.confirmed == []


def test_limits(game, tmp_path):
    world = World(game, ["kampf"] * 9)
    assert "Obergrenze von 2 Kämpfen" in run(game, tmp_path, max_kaempfe=2)[-1]
    assert world.done == 2


def test_time_limit(game, tmp_path):
    World(game, ["kampf"] * 9)
    assert run(game, tmp_path, max_minuten=1)[-1] == "Zeit ist um"


def test_without_track_nothing_is_tapped(game, tmp_path):
    with pytest.raises(NotAvailable):
        run(game, tmp_path)
    assert game.taps == []


def test_story_is_off_by_default():
    assert "story" not in DEFAULTS["ablauf"]["aufgaben"]


def test_change_tells_walking_from_standing():
    from afkbot.vision import Screen

    still = np.full((1920, 1080, 3), 80, np.uint8)
    assert story.change(Screen(still), Screen(still + 3)) < story.MOVING
    assert story.change(Screen(still), Screen(still + 60)) > story.MOVING
