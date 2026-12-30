"""Aufgehobene Sanduhren ("Saved Attempts"), Bild vom 30.12.2026."""

import pytest

from afkbot.tasks import dailies, hourglass

GREEN, ORANGE = (90, 160, 100), (50, 150, 230)
AFK = [
    ("AFK Rewards", 266, 521),
    ("Claim", 888, 1255),
    ("Resonating Hall", 539, 1842),
    ("Chain Proxy", 958, 1846),
]
SAVED = [("Saved Attempts", 400, 696), ("12/29", 123, 835), ("Expires in 6d.", 150, 884), ("x2", 136, 991),
         ("Claim All", 420, 1770), ("Claim All", 846, 1788), ("5310/50", 436, 1828)]  # fmt: skip


@pytest.fixture
def page(game):
    game.color, game.claimed = ORANGE, 0

    def claim():
        game.claimed += 1
        game.state = "won"

    game.add("progress", AFK, {(888, 1255): "saved"})
    game.add("saved", SAVED, {(846, 1788): claim, (420, 1770): lambda: pytest.fail("Diamanten!")})
    game.add("won", [("Rewards Obtained", 529, 521), ("Tap to close", 540, 1812)], {(540, 1812): "progress"})
    game.state = "progress"
    plain = game.screenshot

    def screenshot():
        image = plain()
        if game.state == "saved":
            image[1718:1860, 215:627] = GREEN
            image[1718:1860, 642:1053] = game.color
        return image

    game.screenshot = screenshot
    return game


def test_only_the_free_button_is_tapped(page, tmp_path):
    bot = page.bot(tmp_path)
    assert hourglass.claim_saved(bot)
    assert page.claimed == 1
    assert bot.notes == ["Aufgehobene Sanduhren kostenlos abgeholt"]


def test_nothing_when_the_right_button_looks_different(page, tmp_path):
    page.color = GREEN
    assert not hourglass.claim_saved(page.bot(tmp_path))
    page.color, page.state = ORANGE, "progress"
    page.screens["saved"]["texts"].append(("5310/50", 860, 1828))
    assert not hourglass.claim_saved(page.bot(tmp_path))
    assert page.claimed == 0


def test_general_claiming_keeps_away_from_this_page(page, tmp_path):
    page.state = "saved"
    assert dailies.claim_visible(page.bot(tmp_path)) == 0
    assert page.taps == []


def test_without_saved_attempts(page, tmp_path):
    page.screens["progress"]["texts"].pop(1)
    assert not hourglass.claim_saved(page.bot(tmp_path))
    assert page.taps == []


def test_without_a_reward_window_the_button_tells(page, tmp_path):
    """Am 30.12.2026 kam kein Fenster, auf dem Knopf stand danach "All Claimed"."""

    def claim():
        page.color = (90, 90, 90)
        page.screens["saved"]["texts"] = [*SAVED[:5], ("All Claimed", 845, 1789)]

    page.screens["saved"]["actions"][(846, 1788)] = claim
    bot = page.bot(tmp_path)
    assert hourglass.claim_saved(bot)
    assert bot.notes == ["Aufgehobene Sanduhren kostenlos abgeholt"]
    page.state = "progress"
    assert not hourglass.claim_saved(bot)
