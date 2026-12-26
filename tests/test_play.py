import json
import time
from datetime import date

import pytest

from afkbot import play
from afkbot.config import DEFAULTS
from afkbot.errors import BotError, NotAvailable
from afkbot.tasks import TASKS
from afkbot.tasks.story import CALL_FOR_HELP

TODAY = date(2026, 12, 26)
START = [*play.FIRST, "tuerme", "dream_realm", "leveln"]
SCANNED = [*play.FIRST, "helden_scan", "tuerme", "dream_realm", "leveln"]


@pytest.fixture
def script(game, tmp_path, monkeypatch):
    """Ersetzt Story und Stages durch vorbereitete Ergebnisse und merkt sich die Reihenfolge."""
    done = []

    def prepare(story, stages, levels=(), minutes=5):
        plans = {"story": list(story), "stages": list(stages), "leveln": list(levels)}

        def task(name):
            def action(bot):
                done.append(name)
                game.now += minutes * 60
                if name in plans:
                    outcome = plans[name].pop(0) if plans[name] else 0
                    if isinstance(outcome, Exception):
                        raise outcome
                    steps, help_needed = outcome if isinstance(outcome, tuple) else (outcome, False)
                    if name == "stages":
                        bot.note(f"{steps} Stages geschafft")
                    elif name == "leveln":
                        bot.note(f"{steps} Levelschritte")
                    else:
                        bot.note(f"Story: {steps} Schritte, 1 Kämpfe, 0 Gespräche übersprungen")
                        bot.note(f"Rätsel. {CALL_FOR_HELP}" if help_needed else "Zeit ist um")

            return action

        for name in (*SCANNED, "story", "stages", "stages_empfohlen", *play.LAST):
            monkeypatch.setitem(TASKS, name, (name, task(name)))

    (tmp_path / "helden.json").write_text(json.dumps({"gescannt": time.time() - 60, "helden": []}))

    def run(minutes=60, **options):
        options = {"today": lambda: TODAY} | options
        path = play.run(lambda: game.bot(tmp_path), tmp_path, minutes, clock=lambda: game.now, **options)
        return path.read_text(encoding="utf-8")

    return prepare, run, done


def test_decides_by_itself_what_comes_next(script):
    prepare, run, done = script
    prepare(story=[4, (2, True), (0, True), (0, True)], stages=[3, 0, 0], levels=[20, 0, 5, 0], minutes=1)
    text = run()
    assert done == [
        *START, "story", "story", "stages", "leveln", "story", "stages", "leveln",
        "story", "stages", "leveln", "stages_empfohlen", *play.LAST,
    ]  # fmt: skip
    assert "Story: 6 Schritte" in text
    assert "AFK Stages: 3" in text
    assert "Level der Haupthelden: 25" in text
    assert "gehen alle nicht weiter" in text
    assert text.count("- Rätsel") == 1


def test_errors_do_not_stop_the_test(script):
    prepare, run, done = script
    prepare(
        story=[BotError("Knopf fehlt"), BotError("Knopf fehlt")], stages=[NotAvailable("gesperrt")], minutes=1
    )
    text = run()
    assert done[-1] == "quests"
    assert "[FEHLER] story" in text
    assert "[GESPERRT] stages" in text
    assert "- Knopf fehlt" in text
    assert "11 von 12 Aufgaben ohne Hilfe" in text


def test_stops_when_time_is_up(script):
    prepare, run, done = script
    prepare(story=[9] * 9, stages=[], minutes=14)
    text = run(minutes=118)
    assert done == [*START, "story"]
    assert "Zeit ist um" in text


def test_report_is_written_after_ctrl_c(script, tmp_path):
    prepare, run, _ = script
    prepare(story=[], stages=[])
    TASKS["story"] = ("story", lambda bot: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        run()
    assert "abgebrochen" in (tmp_path / play.FILE).read_text(encoding="utf-8")


def test_equipment_and_arena_are_left_out():
    names = {*play.FIRST, *play.LAST, "story", "stages"}
    assert not names & {"ausruestung", "arena"}


def test_settings_keep_the_original():
    changed = play.settings(DEFAULTS)
    assert changed["kampf"]["bei_niederlage_aufhoeren"] is True
    assert changed["kampf"]["max_minuten"] == 15
    assert changed["helden"]["max_levelschritte"] == 150
    assert DEFAULTS["helden"]["max_levelschritte"] == 50
    assert DEFAULTS["kampf"]["bei_niederlage_aufhoeren"] is False


def test_new_heroes_are_scanned_before_the_fights(script, monkeypatch):
    """Sonst kennt das Team nach dem Guide die gerade beschworenen Helden nicht."""
    prepare, run, done = script
    prepare(story=[], stages=[], minutes=1)

    def summon(bot):
        done.append("beschwoeren")
        bot.note("10 Mal mit Einladungen beschworen")

    monkeypatch.setitem(TASKS, "beschwoeren", ("beschwoeren", summon))
    run()
    assert done[: len(SCANNED)] == SCANNED


def test_missing_hero_list_is_scanned_first(script, tmp_path):
    prepare, run, done = script
    prepare(story=[], stages=[], minutes=1)
    (tmp_path / "helden.json").unlink()
    run()
    assert done[: len(SCANNED)] == SCANNED


def test_asks_for_help_at_once_but_only_once(script):
    prepare, run, done = script
    prepare(story=[(1, True), (0, True)], stages=[1, 0], levels=[0, 0], minutes=1)
    messages = []
    run(notify=lambda text, files: messages.append((len(done), text)))
    when, first = messages[0]
    assert done[when - 1] == "story"  # sofort, nicht erst am Ende
    assert "braucht Hilfe" in first and "Rätsel" in first
    assert len(messages) == 2
    assert "AFKBot ist fertig" in messages[1][1]
    assert "- Rätsel" in messages[1][1]
    assert "Ablauf" not in messages[1][1]


def test_error_is_reported_with_picture(script):
    prepare, run, _ = script
    prepare(story=[BotError("Knopf fehlt")] * 2, stages=[], minutes=1)
    messages = []
    run(notify=lambda text, files: messages.append((text, files)))
    assert "Knopf fehlt" in messages[0][0]
    assert messages[0][1][0].suffix == ".png"


def test_no_message_after_ctrl_c(script):
    prepare, run, _ = script
    prepare(story=[], stages=[])
    TASKS["story"] = ("story", lambda bot: (_ for _ in ()).throw(KeyboardInterrupt()))
    messages = []
    with pytest.raises(KeyboardInterrupt):
        run(notify=lambda text, files: messages.append(text))
    assert messages == []


def test_story_is_not_repeated_while_the_area_is_closed(script, monkeypatch):
    """Dreimal lief er umsonst zum gesperrten Gebiet (25.12.2026). Stages und Leveln gehen weiter."""
    prepare, run, done = script
    prepare(story=[], stages=[3, 0], levels=[0, 0, 0], minutes=1)

    def closed(bot):
        done.append("story")
        bot.note("Story: 0 Schritte, 0 Kämpfe, 0 Gespräche übersprungen")
        bot.note(f"{play.WAITING} 8h 31m. {CALL_FOR_HELP}")

    monkeypatch.setitem(TASKS, "story", ("story", closed))
    run()
    assert done.count("story") == 1
    assert done.count("stages") == 2


def test_floors_of_all_towers_are_added_up(script, monkeypatch):
    prepare, run, _ = script
    prepare(story=[], stages=[], minutes=1)

    def towers(bot):
        bot.note("Tower of Nature: 12 Stockwerke geschafft, Start bei Stockwerk 1")
        bot.note("Tower of Eternity: 14 Stockwerke geschafft, Start bei Stockwerk 1")

    monkeypatch.setitem(TASKS, "tuerme", ("tuerme", towers))
    assert "Türme: 26 Stockwerke" in run()


def test_plays_without_a_time_limit(script):
    """MarmeladenSoos: Er soll durchlaufen, bis er nicht weiterkommt."""
    prepare, run, done = script
    prepare(story=[5] * 40, stages=[2] * 20, minutes=9)
    text = run(minutes=0)
    assert done.count("story") > 40
    assert "Story: 200 Schritte" in text and "AFK Stages: 40" in text
    assert "gehen alle nicht weiter" in text


def test_collects_and_reports_in_a_long_run(script):
    prepare, run, done = script
    prepare(story=[5] * 40, stages=[], minutes=10)
    messages = []
    run(minutes=0, notify=lambda text, _files: messages.append(text))
    assert done.count("belohnungen") >= 4
    assert [m.splitlines()[0] for m in messages][:2] == [
        "**Zwischenstand nach 3 Stunden**",
        "**Zwischenstand nach 6 Stunden**",
    ]


def test_new_day_brings_everything_daily_again(script, game):
    prepare, run, done = script
    prepare(story=[5] * 10, stages=[], minutes=10)
    begin = game.now
    run(minutes=0, today=lambda: date(2026, 12, 26 + (game.now - begin > 9000)))
    assert done.count("tuerme") == done.count("dream_realm") == done.count("post") == 2


def test_recommended_teams_are_the_last_try(script, monkeypatch):
    prepare, run, done = script
    prepare(story=[], stages=[], minutes=1)
    wins = [4, 0]

    def records(bot):
        done.append("stages_empfohlen")
        bot.note(f"{wins.pop(0)} Stages geschafft")

    monkeypatch.setitem(TASKS, "stages_empfohlen", ("stages_empfohlen", records))
    text = run(minutes=0)
    assert done.count("stages_empfohlen") == 2
    assert done.count("stages") == 2  # nach dem Erfolg geht es mit dem eigenen Team weiter
    assert "AFK Stages: 4" in text


def test_same_quest_again_and_again_is_no_progress(script, monkeypatch):
    prepare, run, done = script
    prepare(story=[], stages=[], minutes=1)

    def story(bot):
        done.append("story")
        bot.note("Story: 7 Schritte, 0 Kämpfe, 0 Gespräche übersprungen")
        bot.note("Stand: Thorned Sage | Meet with Eomir (0/1)")
        bot.note("Zeit ist um")

    monkeypatch.setitem(TASKS, "story", ("story", story))
    run(minutes=0)
    assert done.count("story") == play.MAX_SAME_QUEST + 1


def test_waiting_time_is_read():
    assert (
        play.wait_seconds(f"AFK Stage 255 fehlt. {play.WAITING} 8h 31m. Bitte hier helfen")
        == 8 * 3600 + 31 * 60
    )
    assert play.wait_seconds(f"{play.WAITING} bald") == 3600
