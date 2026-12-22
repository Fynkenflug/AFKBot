import pytest

from afkbot import cli, schedule
from afkbot.errors import SetupError
from afkbot.runner import single_instance
from afkbot.tasks import TASKS
from afkbot.tasks.hourglass import EVENING_FILE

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
