"""Karte mit Belohnungen neben dem Hamster auf der Seite der AFK Stages (Bilder vom 29. und 30.12.2026)."""

import pytest

from afkbot.tasks import TASKS, stages

GOLD, WHITE = (20, 210, 255), (240, 244, 248)
PAGE = [
    ("AFK Rewards", 266, 521),
    ("Battle", 538, 1603),
    ("Resonating Hall", 539, 1842),
    ("Chain Proxy", 958, 1846),
]


@pytest.fixture
def page(game):
    game.card = GOLD
    game.add("progress", PAGE, {stages.REWARD_CARD: "won"})
    game.add("won", [("Rewards Obtained", 529, 521), ("You have claimed rewards from AFK Stages 3-35", 539, 619),
                     ("Tap to close", 540, 1812)], {(540, 1812): close})  # fmt: skip
    game.screens["won"]["actions"][(540, 1812)] = lambda: close(game)
    plain = game.screenshot

    def screenshot():
        image = plain()
        if game.state == "progress" and game.card:
            image[460:572, 675:890] = game.card
        return image

    game.screenshot = screenshot
    return game


def close(game):
    game.card, game.state = WHITE, "progress"


def cards(game):
    return [t for t in game.taps if t == ("progress", *stages.REWARD_CARD)]


def test_glowing_card_is_claimed_once(page, tmp_path):
    bot = page.bot(tmp_path)
    TASKS["belohnungen"][1](bot)
    TASKS["belohnungen"][1](bot)
    assert len(cards(page)) == 1
    assert bot.notes.count("Belohnungen für geschaffte AFK Stages abgeholt") == 1


@pytest.mark.parametrize("color", [WHITE, None])
def test_speech_bubble_is_not_tapped(page, tmp_path, color):
    page.card = color
    TASKS["belohnungen"][1](page.bot(tmp_path))
    assert cards(page) == []


def test_no_tap_next_to_a_price(page, tmp_path):
    page.screens["progress"]["texts"].append(("€4.99", 780, 540))
    TASKS["belohnungen"][1](page.bot(tmp_path))
    assert cards(page) == []


def test_unknown_window_leaves_a_picture(page, tmp_path):
    page.screens["progress"]["actions"][stages.REWARD_CARD] = lambda: page.ask(
        "Spend 100 Diamonds?", icon=True
    )
    page.state = "progress"
    assert not stages.claim_card(page.bot(tmp_path))
    assert page.confirmed == []
    assert list((tmp_path / "debug").glob("*stage_belohnung.png"))
