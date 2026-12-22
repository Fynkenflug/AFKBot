import cv2
import numpy as np
import pytest

from afkbot import cli, schedule
from afkbot.bot import PopupResult
from afkbot.errors import SetupError
from afkbot.runner import single_instance
from afkbot.tasks import TASKS
from afkbot.tasks.hourglass import EVENING_FILE
from afkbot.vision import Line, Screen

FREE = "Use a free Instant AFK attempt to get 120 minutes worth of AFK Rewards. Remaining attempts: {}"


@pytest.fixture
def rewards(game):
    """AFK-Belohnungen mit Sanduhr. Nach den kostenlosen Versuchen kostet sie Diamanten."""
    game.free = 3
    game.used = 0
    game.icon = False

    def use():
        game.free -= 1
        game.used += 1

    def tap():
        if game.free:
            game.ask(FREE.format(game.free), use, icon=game.icon)
        else:
            game.ask(
                "Spend 50 Diamonds for an Instant AFK attempt?", lambda: pytest.fail("Diamanten!"), icon=True
            )

    game.screens["progress"] = {
        "texts": lambda: [("AFK Rewards", 540, 300), ("x9", 200, 900), (f"x{game.free}", 850, 1450)],
        "actions": {(850, 1450): tap}, "blobs": (),
    }  # fmt: skip
    return game


def run(game, tmp_path, task="sanduhr", **config):
    bot = game.bot(tmp_path, **config)
    TASKS[task][1](bot)
    return bot.notes


def test_uses_hourglass_twice(rewards, tmp_path):
    assert run(rewards, tmp_path) == ["Sanduhr 2 von 2 Mal kostenlos benutzt"]
    assert (rewards.used, rewards.free) == (2, 1)


@pytest.mark.parametrize(("free", "used"), [(1, 1), (0, 0)])
def test_never_spends_diamonds(rewards, tmp_path, free, used):
    rewards.free = free
    run(rewards, tmp_path, sanduhr={"anzahl": 5})
    assert rewards.used == used


def test_icon_in_question_is_declined(rewards, tmp_path):
    rewards.icon = True
    run(rewards, tmp_path)
    assert rewards.used == 0


def test_missing_hourglass_is_reported_with_picture(game, tmp_path):
    game.add("progress", [("AFK Rewards", 540, 300)])
    assert "Keine kostenlose Sanduhr" in run(game, tmp_path)[0]
    assert list((tmp_path / "debug").glob("*sanduhr.png"))


def test_does_not_tap_near_a_price(rewards, tmp_path):
    rewards.screens["progress"]["texts"] = lambda: [
        ("AFK Rewards", 540, 300),
        ("x2", 850, 1450),
        ("$4.99", 500, 1500),
    ]
    run(rewards, tmp_path)
    assert [t for t in rewards.taps if t[0] == "progress"] == []


def test_rewards_leave_hourglass_for_the_evening(rewards, tmp_path):
    (tmp_path / EVENING_FILE).write_text("x")
    run(rewards, tmp_path, "belohnungen")
    assert rewards.used == 0
    (tmp_path / EVENING_FILE).unlink()
    rewards.state = "overview"
    run(rewards, tmp_path, "belohnungen")
    assert rewards.used == 3


def test_evening_schedule(tmp_path, monkeypatch, capsys):
    scripts = []
    monkeypatch.setattr(schedule, "_powershell", scripts.append)
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr("builtins.input", lambda _: "")
    cli.setup_evening(None)
    assert "-At '23:50'" in scripts[0]
    assert "'-m afkbot auto sanduhr quests'" in scripts[0]
    assert "-TaskName 'AFKBot-Sanduhr'" in scripts[0]
    assert "StartWhenAvailable" not in scripts[0]
    assert (tmp_path / EVENING_FILE).is_file()
    cli.setup_evening("aus")
    assert "Unregister-ScheduledTask -TaskName 'AFKBot-Sanduhr'" in scripts[1]
    assert not (tmp_path / EVENING_FILE).exists()


def test_main_schedule_stays_as_it_was(tmp_path):
    script = schedule.create_script("06:00", "python", tmp_path, 5)
    assert "'-m afkbot auto'" in script
    assert "-TaskName 'AFKBot'" in script
    assert "StartWhenAvailable" in script


def test_evening_run_waits_for_a_running_bot():
    first = single_instance(47711)
    first.__enter__()
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            first.__exit__(None, None, None)

    with single_instance(47711, wait=600, sleep=sleep):
        assert waits == [30, 30]
        with pytest.raises(SetupError), single_instance(47711, wait=60, sleep=lambda _: None):
            pass


# So liest die Texterkennung den Bildschirm mit Truhe und Sanduhr bei einem neuen Konto (22.12.2026).
NEW_ACCOUNT = [
    ("x3", 812, 538), ("Lvl. 40", 754, 767), ("18", 354, 802), ("+5", 539, 1284), ("00:07:42", 540, 1500),
    ("Battle", 538, 1603), ("4732", 546, 1661), ("Resonating Hall", 538, 1842), ("Chain Proxy", 959, 1846),
]  # fmt: skip


@pytest.mark.parametrize("task", ["belohnungen", "sanduhr"])
def test_real_screen_of_new_account(rewards, tmp_path, task):
    chest = []
    tap = rewards.screens["progress"]["actions"][(850, 1450)]
    rewards.screens["progress"] = {
        "texts": lambda: [*NEW_ACCOUNT, (f"x{rewards.free}", 956, 1478)],
        "actions": {(956, 1478): tap, (520, 1420): lambda: chest.append(1)}, "blobs": (),
    }  # fmt: skip
    run(rewards, tmp_path, task)
    assert rewards.used == (2 if task == "sanduhr" else 3)
    assert bool(chest) == (task == "belohnungen")
    assert not [t for t in rewards.taps if t[1:] == (812, 538)]


# ---- Die echte Frage: bunte Figur neben "Don't remind" und orange Schrift bei den Versuchen ----

QUESTION = [
    Line("Don't remind for 30 days", 272, 586, 113), Line("Use a free Instant AFK attempt to get", 553, 917, 143),
    Line("120 minutes worth of AFK Rewards.", 550, 981, 153), Line("Remaining attempts: 2", 552, 1041, 358),
]  # fmt: skip
ORANGE, DIAMOND = (30, 120, 240), (255, 170, 190)


def real_question(symbol=None, lines=QUESTION):
    image = np.full((1920, 1080, 3), (240, 244, 246), np.uint8)
    image[450:760, 440:690] = (40, 90, 200)  # Figur
    image[1025:1057, 358:746] = ORANGE  # Schrift
    cv2.circle(image, (635, 1275), 82, (240, 244, 246), -1)
    cv2.circle(image, (865, 1275), 82, (90, 150, 80), -1)
    if symbol:
        cv2.circle(image, symbol, 14, DIAMOND, -1)
    return Screen(image, lines)


def answer(game, tmp_path, screen):
    bot = game.bot(tmp_path)
    taps = []
    bot.tap = lambda target, wait=0: taps.append(target)
    return bot.handle_popup(screen), taps


def test_real_question_is_confirmed_without_ticking_the_box(game, tmp_path):
    result, taps = answer(game, tmp_path, real_question())
    assert result is PopupResult.CONFIRMED
    assert len(taps) == 1
    assert abs(taps[0][0] - 865) < 5


@pytest.mark.parametrize("symbol", [(800, 1041), (320, 1041), (880, 950), (550, 1078)])
def test_symbol_next_to_the_text_is_still_a_price(game, tmp_path, symbol):
    screen = real_question(symbol)
    result, _ = answer(game, tmp_path, screen)
    assert result is PopupResult.DECLINED


def test_orange_text_with_a_price_is_declined(game, tmp_path):
    lines = [*QUESTION[:3], Line("Costs 50", 552, 1041, 358)]
    assert answer(game, tmp_path, real_question(lines=lines))[0] is PopupResult.COSTS
    lines[3] = Line("50", 552, 1041, 358)
    assert answer(game, tmp_path, real_question(lines=lines))[0] is PopupResult.DECLINED


HINT = Line("Free attempt +2 in 03:44:59", 742, 1130, 550)


def with_hint(text=HINT.text, symbol=None):
    """Ab dem zweiten Versuch steht darunter blass rot, wann es neue gibt (echtes Spiel, 22.12.2026)."""
    screen = real_question(symbol, [*QUESTION, Line(text, HINT.x, HINT.y, HINT.left)])
    screen.image[1118:1142, 550:934] = (150, 170, 195)
    return screen


def test_time_until_next_free_attempts_is_no_price(game, tmp_path):
    assert answer(game, tmp_path, with_hint())[0] is PopupResult.CONFIRMED


@pytest.mark.parametrize("text", ["Free attempt +2 in 03:44:59 50", "Free attempt 50", "50 in 03:44:59"])
def test_other_numbers_next_to_the_hint_still_count(game, tmp_path, text):
    assert answer(game, tmp_path, with_hint(text))[0] is PopupResult.DECLINED


def test_symbol_next_to_the_hint_is_still_a_price(game, tmp_path):
    assert answer(game, tmp_path, with_hint(symbol=(500, 1130)))[0] is PopupResult.DECLINED
