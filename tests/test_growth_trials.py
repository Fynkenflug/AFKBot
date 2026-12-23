import pytest

from afkbot.bot import PopupResult
from afkbot.tasks import TASKS

BAR = ("Growth Trials", 600, 1850)
DAILY = [("Daily Quests", 218, 67), BAR]


def test_finished_trials_are_claimed_but_go_is_not_tapped(game, tmp_path):
    rows = [("Growth Trials", 218, 67), BAR, ("Claim", 886, 597), ("Go", 861, 889)]
    game.add("quests", DAILY, {(600, 1850): "trials"})
    game.add("trials", rows, {(886, 597): lambda: rows.remove(("Claim", 886, 597))})
    game.screens["trials"]["texts"] = lambda: rows
    bot = game.bot(tmp_path)
    TASKS["quests"][1](bot)
    assert [t for t in game.taps if t[0] == "trials"] == [("trials", 886, 597)]
    assert bot.notes == ["1 Knöpfe bei Growth Trials angetippt"]


def test_missing_entry_is_no_error_and_leaves_a_picture(game, tmp_path):
    game.add("quests", DAILY[:1])
    TASKS["quests"][1](game.bot(tmp_path))
    assert list((tmp_path / "debug").glob("*growth_trials.png"))


def test_page_that_does_not_open_is_left_alone(game, tmp_path):
    game.add("quests", DAILY)
    bot = game.bot(tmp_path)
    TASKS["quests"][1](bot)
    assert bot.notes == []


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Use a free Instant AFK attempt. Remaining attempts: 1", PopupResult.CONFIRMED),
        ("Use a free Instant AFK attempt. Remaining attempts 1", PopupResult.CONFIRMED),
        ("Use a free Instant AFK attempt 50", PopupResult.DECLINED),
        ("Use a free Instant AFK attempt 50 Remaining attempts: 1", PopupResult.DECLINED),
        ("Use a free Instant AFK attempt. Remaining attempts: 150", PopupResult.DECLINED),
    ],
)
def test_bare_number_after_attempt_may_be_a_price(game, tmp_path, text, answer):
    game.ask(text)
    assert game.bot(tmp_path).handle_popup() is answer


def test_nothing_finished_is_reported(game, tmp_path):
    game.add("quests", DAILY, {(600, 1850): "trials"})
    game.add("trials", [("Growth Trials", 440, 178), BAR, ("Go", 861, 889)])
    bot = game.bot(tmp_path)
    TASKS["quests"][1](bot)
    assert bot.notes == ["Bei Growth Trials war nichts fertig"]
