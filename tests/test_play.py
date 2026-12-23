import pytest

from afkbot import play
from afkbot.config import DEFAULTS
from afkbot.errors import BotError, NotAvailable
from afkbot.tasks import TASKS
from afkbot.tasks.story import CALL_FOR_HELP


@pytest.fixture
def script(game, tmp_path, monkeypatch):
    """Ersetzt Story und Stages durch vorbereitete Ergebnisse und merkt sich die Reihenfolge."""
    done = []

    def prepare(story, stages, minutes=5):
        plans = {"story": list(story), "stages": list(stages)}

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
                    else:
                        bot.note(f"Story: {steps} Schritte, 1 Kämpfe, 0 Gespräche übersprungen")
                        bot.note(f"Rätsel. {CALL_FOR_HELP}" if help_needed else "Zeit ist um")

            return action

        for name in (*play.FIRST, "story", "stages", *play.LAST):
            monkeypatch.setitem(TASKS, name, (name, task(name)))

    def run(minutes=60):
        path = play.run(lambda: game.bot(tmp_path), tmp_path, minutes, clock=lambda: game.now)
        return path.read_text(encoding="utf-8")

    return prepare, run, done


def test_decides_by_itself_what_comes_next(script):
    prepare, run, done = script
    prepare(story=[4, (2, True), (0, True)], stages=[3, 0], minutes=1)
    text = run()
    assert done == [*play.FIRST, "story", "story", "stages", "story", "stages", *play.LAST]
    assert "Story: 6 Schritte" in text
    assert "AFK Stages: 3" in text
    assert "gehen beide nicht weiter" in text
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
    assert "6 von 7 Aufgaben ohne Hilfe" in text


def test_stops_when_time_is_up(script):
    prepare, run, done = script
    prepare(story=[9] * 9, stages=[], minutes=15)
    text = run(minutes=85)
    assert done == [*play.FIRST, "story"]
    assert "Zeit ist um" in text


def test_report_is_written_after_ctrl_c(script, tmp_path):
    prepare, run, _ = script
    prepare(story=[], stages=[])
    TASKS["story"] = ("story", lambda bot: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        run()
    assert "abgebrochen" in (tmp_path / play.FILE).read_text(encoding="utf-8")


def test_nothing_that_costs_resources():
    names = {*play.FIRST, *play.LAST, "story", "stages"}
    assert not names & {"leveln", "ausruestung", "arena"}


def test_settings_keep_the_original():
    changed = play.settings(DEFAULTS)
    assert changed["kampf"]["bei_niederlage_aufhoeren"] is True
    assert changed["kampf"]["max_minuten"] == 15
    assert DEFAULTS["kampf"]["bei_niederlage_aufhoeren"] is False
