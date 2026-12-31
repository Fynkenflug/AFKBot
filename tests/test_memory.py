import copy
from datetime import UTC, datetime

import pytest

from afkbot import memory
from afkbot.auto import planned_tasks
from afkbot.config import DEFAULTS
from afkbot.errors import BotError, NotAvailable
from afkbot.runner import Run
from afkbot.tasks import TASKS

NOON = datetime(2026, 12, 31, 12, tzinfo=UTC).timestamp()
HOUR = 3600


def test_rests_for_its_time_only(tmp_path):
    for name in ("belohnungen", "post", "arena", "stages"):
        memory.remember(tmp_path, name, [], NOON)
    assert memory.recent(tmp_path, NOON + HOUR) == {"belohnungen": HOUR, "post": HOUR, "arena": HOUR}
    assert set(memory.recent(tmp_path, NOON + 3 * HOUR)) == {"post", "arena"}
    assert set(memory.recent(tmp_path, NOON + 11 * HOUR)) == {"arena"}


def test_new_day_in_the_game_makes_everything_due(tmp_path):
    late = NOON + 11.9 * HOUR
    for name in ("belohnungen", "arena"):
        memory.remember(tmp_path, name, [], late)
    assert set(memory.recent(tmp_path, late + 60)) == {"belohnungen", "arena"}
    assert memory.recent(tmp_path, late + HOUR / 2) == {}


def test_changed_clock_and_broken_file_leave_nothing_out(tmp_path):
    memory.remember(tmp_path, "post", [], NOON)
    assert memory.recent(tmp_path, NOON - 60) == {}
    for text in ("kaputt", "[]", '{"post": "x"}'):
        (tmp_path / memory.FILE).write_text(text, encoding="utf-8")
        assert memory.recent(tmp_path, NOON) == {}


@pytest.mark.parametrize(
    "note",
    ["Unklar, ob die AFK-Belohnungen abgeholt sind", "Bild siehe Ordner debug", "Probelauf: 20 Einladungen"],
)
def test_unsure_results_are_not_remembered(tmp_path, note):
    memory.remember(tmp_path, "belohnungen", [note], NOON)
    assert memory.recent(tmp_path, NOON) == {}


def test_only_success_is_remembered(game, tmp_path, monkeypatch):
    def outcome(error=None):
        def task(_bot):
            if error:
                raise error

        return "", task

    monkeypatch.setitem(TASKS, "post", outcome())
    monkeypatch.setitem(TASKS, "freunde", outcome(BotError("kaputt")))
    monkeypatch.setitem(TASKS, "gilde", outcome(NotAvailable("gesperrt")))
    Run(["post", "freunde", "gilde"]).execute(game.bot(tmp_path))
    assert set(memory.recent(tmp_path)) <= {"post"}
    assert (tmp_path / memory.FILE).read_text(encoding="utf-8").count(":") == 1


def test_quests_and_levels_wait_for_something_before_them():
    done = {"post": 1, "leveln": 1, "quests": 1}
    assert memory.still_due(["post", "leveln", "quests"], done) == []
    assert memory.still_due(["post", "leveln", "stages", "quests"], done) == ["stages", "quests"]
    assert memory.still_due(["belohnungen", "leveln"], done) == ["belohnungen", "leveln"]


def test_second_start_leaves_out_what_is_done(tmp_path, monkeypatch):
    monkeypatch.setattr(memory.time, "time", lambda: NOON)
    config = copy.deepcopy(DEFAULTS)
    first = planned_tasks(config, tmp_path)
    assert first == config["ablauf"]["aufgaben"]
    for name in first:
        memory.remember(tmp_path, name, [])
    second = planned_tasks(config, tmp_path)
    assert "belohnungen" not in second and "arena" not in second and "leveln" not in second
    assert second[0] == "saison_stages" and "quests" in second
    config["ablauf"]["merken"] = False
    assert planned_tasks(config, tmp_path) == first
