"""Geschwindigkeit im Kampf. Farben und Form der Knöpfe aus den Bildern vom 30.12.2026."""

import cv2
import numpy as np
import pytest

from afkbot.tasks import speed, stages
from afkbot.vision import Screen

ORANGE, GRAY, DARK = (87, 120, 192), (133, 126, 128), (74, 76, 79)


def paint(image, x2, x4=speed.LOCKED):
    for (x, y), now in ((speed.X2, x2), (speed.X4, x4)):
        color = {speed.ON: ORANGE, speed.OFF: GRAY, speed.LOCKED: DARK}[now]
        cv2.circle(image, (x, y), 44, color, -1)
        if now != speed.LOCKED:
            shape = speed._shape() > 0
            top, left = speed.SHAPE_AT[1], speed.SHAPE_AT[0] + x - speed.X2[0]
            image[top : top + shape.shape[0], left : left + shape.shape[1]][shape] = (255, 255, 255)
    return image


class Fight:
    def __init__(self, game, x2, x4=speed.LOCKED, works=True):
        self.game, self.x2, self.x4, self.works = game, x2, x4, works
        game.add("fight", [("AFK Stage 37", 553, 64), ("85s", 1016, 72)],
                 {speed.X2: self.tap_x2, speed.X4: self.tap_x4})  # fmt: skip
        game.state = "fight"
        plain = game.screenshot
        game.screenshot = lambda: paint(plain(), self.x2, self.x4) if game.state == "fight" else plain()

    def tap_x2(self):
        if self.works:
            self.x2 = speed.ON

    def tap_x4(self):
        if self.works:
            self.x4, self.x2 = speed.ON, speed.OFF


def test_switches_x2_on_and_then_leaves_it(game, tmp_path):
    fight = Fight(game, speed.OFF)
    bot = game.bot(tmp_path)
    for _ in range(3):
        speed.speed_up(bot, bot.look())
    assert (fight.x2, len(game.taps)) == (speed.ON, 1)


@pytest.mark.parametrize(("x2", "x4", "taps"), [
    (speed.ON, speed.LOCKED, []),
    (speed.LOCKED, speed.LOCKED, []),
    (speed.OFF, speed.ON, []),
    (speed.ON, speed.OFF, [("fight", *speed.X4)]),  # x4 geht vor
])  # fmt: skip
def test_which_button(game, tmp_path, x2, x4, taps):
    Fight(game, x2, x4)
    bot = game.bot(tmp_path)
    speed.speed_up(bot, bot.look())
    assert game.taps == taps


def test_button_without_effect_is_tried_only_once(game, tmp_path):
    Fight(game, speed.OFF, works=False)
    bot = game.bot(tmp_path)
    for _ in range(3):
        speed.speed_up(bot, bot.look())
    assert len(game.taps) == 1
    assert list((tmp_path / "debug").glob("*geschwindigkeit.png"))


def test_auto_battle_is_left_alone(game, tmp_path):
    fight = Fight(game, speed.OFF)
    game.screens["fight"]["texts"] += [
        ("Auto", 952, 1140),
        ("Progress", 950, 1187),
        ("Auto Battling.", 486, 1776),
    ]
    bot = game.bot(tmp_path)
    speed.speed_up(bot, bot.look())
    assert game.taps == []
    del game.screens["fight"]["texts"][2:]
    bot.sleep(1)
    speed.speed_up(bot, bot.look())
    assert fight.x2 == speed.ON  # im eigenen Kampf danach schon


def test_nothing_is_tapped_without_the_buttons(game, tmp_path):
    bot = game.bot(tmp_path)
    speed.speed_up(bot, bot.look())
    white = Screen(np.full((1920, 1080, 3), 255, np.uint8))
    speed.speed_up(bot, white)
    assert game.taps == []


def test_fight_ended_in_the_meantime(game, tmp_path):
    Fight(game, speed.OFF)
    bot = game.bot(tmp_path)
    seen = bot.look()
    game.state = "overview"
    speed.speed_up(bot, seen)
    assert game.taps == []


def test_stage_fight_uses_it(game, tmp_path):
    fight = Fight(game, speed.OFF)
    game.add("prep", [("Records", 297, 1828), ("Battle", 897, 1789)], {(897, 1789): "fight"})
    game.add("win", [("Next", 750, 1800)], {(750, 1800): "prep"})
    game.state = "prep"

    def won():
        fight.tap_x2()
        game.state = "win"

    game.screens["fight"]["actions"][speed.X2] = won
    assert stages._fight(game.bot(tmp_path)) is stages.Outcome.WON
    assert fight.x2 == speed.ON


def test_no_text_is_read_while_the_buttons_are_there(game, tmp_path):
    fight = Fight(game, speed.ON)
    reads = []
    plain = game.read
    game.read = lambda image: reads.append(game.now) or plain(image)
    bot = game.bot(tmp_path)
    screen = bot.look()
    speed.watch(bot, screen, 3)
    assert len(reads) == 1 and game.now >= speed.WATCH_SECONDS  # spätestens dann liest er wieder
    start = game.now
    sleep = bot._sleep
    bot._sleep = lambda s: (sleep(s), setattr(game, "state", "overview") if game.now > start + 8 else None)
    speed.watch(bot, screen, 3)
    assert game.now < start + 12  # Kampf vorbei, sofort weiter
    assert fight.x2 == speed.ON
