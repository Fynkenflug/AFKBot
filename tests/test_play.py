import json
import time
from datetime import date

import pytest

from afkbot import play
from afkbot.config import DEFAULTS
from afkbot.errors import BotError, NotAvailable
from afkbot.tasks import TASKS
from afkbot.tasks.stages import TEAMS_LOST
from afkbot.tasks.story import CALL_FOR_HELP

TODAY = date(2026, 12, 26)
STRONGER = ["leveln", "ausruestung"]
START = [*play.FIRST, "aufstieg", *STRONGER, "inventar"]
SCANNED = [*play.FIRST, "helden_scan", "aufstieg", *STRONGER, "inventar"]


TEXTS = {
    "stages": "{} Stages geschafft",
    "stages_empfohlen": "{} Stages geschafft",
    "leveln": "{} Levelschritte",
    "ausruestung": "Ausrüstung bei {} Klassen verbessert",
    "aufstieg": "{} Aufstiege geschafft",
    "tuerme": "Tower of Will: {} Stockwerke geschafft, Start bei Stockwerk 1",
    "beschwoeren": "{} Mal mit Einladungen beschworen",
    "truhen": "{} Truhen geöffnet, 0 nicht. Zeit ist um",
    "story": "Story: {} Schritte, 1 Kämpfe, 0 Gespräche übersprungen",
}


def report(bot, name, outcome):
    if isinstance(outcome, Exception):
        raise outcome
    count, problem = outcome if isinstance(outcome, tuple) else (outcome, "")
    if name in TEXTS:
        bot.note(TEXTS[name].format(count))
    if name == "story":
        bot.note(f"{problem}. {CALL_FOR_HELP}" if problem else "Zeit ist um")


@pytest.fixture
def script(game, tmp_path, monkeypatch):
    """Ersetzt alle Aufgaben durch vorbereitete Ergebnisse und merkt sich die Reihenfolge."""
    done = []

    def prepare(minutes=1, **plans):
        """Je Aufgabe eine Liste: Zahl, (Zahl, Problem) oder ein Fehler. Danach geht nichts mehr."""
        plans = {name: list(plan) for name, plan in plans.items()}

        def task(name):
            def action(bot):
                done.append(name)
                game.now += minutes * 60
                report(bot, name, plans[name].pop(0) if plans.get(name) else 0)

            return action

        for name in {*SCANNED, *play.FREE, *TEXTS}:
            monkeypatch.setitem(TASKS, name, (name, task(name)))

    (tmp_path / "helden.json").write_text(json.dumps({"gescannt": time.time() - 60, "helden": []}))

    def sleep(seconds):
        if not done or done[-1] != "Pause":
            done.append("Pause")
        game.now += seconds

    def run(minutes=60, **options):
        options = {"today": lambda: TODAY, "sleep": sleep, "now": lambda: 1e9 + game.now} | options
        path = play.run(lambda: game.bot(tmp_path), tmp_path, minutes, clock=lambda: game.now, **options)
        return path.read_text(encoding="utf-8")

    return prepare, run, done


def test_order_is_the_one_marmeladensoos_wants(script):
    """Belohnungen, beschwören, Story, AFK Stages, Türme, Arena und andere, dann leveln und ausrüsten."""
    prepare, run, done = script
    prepare(story=[4, 2, 0], stages=[3, 0], tuerme=[5, 0], leveln=[20, 1], ausruestung=[0, 2])
    text = run(minutes=60)
    first = [
        *START,
        "story",
        "story",
        "story",
        "stages",
        "tuerme",
        "arena",
        "dream_realm",
        *STRONGER,
        "quests",
    ]
    second = [
        "story",
        "stages",
        "tuerme",
        "quests",
        "story",
        "quests",
        "truhen",
    ]
    assert done == [*first, *second]
    assert "nichts mehr zu tun" in text
    assert "Story: 6 Schritte" in text
    assert "AFK Stages: 3" in text
    assert "Türme: 5 Stockwerke" in text
    assert "Level der Haupthelden: 21" in text
    assert "Ausrüstung verbessert: 2 Klassen" in text


def test_nothing_with_costs_is_part_of_it():
    names = {
        *play.FIRST,
        *play.AGAIN,
        *play.FREE,
        *(n for n, _, _ in play.FIGHTS),
        "leveln",
        "ausruestung",
        "inventar",
    }
    assert not names & {"shop_vorschau", "aufstieg_vorschau"}


def test_ascensions_make_the_heroes_stronger(script):
    prepare, run, _ = script
    prepare(aufstieg=[2])
    assert "Aufstiege: 2\n" in run(minutes=9)


def test_lost_fights_wait_for_stronger_heroes(script):
    """Nachts verlor er dieselbe Stage immer wieder mit demselben Team (26.12.2026)."""
    prepare, run, done = script
    prepare(truhen=[3, 2, 0], leveln=[0, 0, 0, 1])
    run(minutes=0)
    # Erst nach den zweiten Truhen kam ein Level dazu, also erst dann ein neuer Kampf.
    assert done.count("stages") == done.count("tuerme") == 2
    chests = [i for i, name in enumerate(done) if name == "truhen"]
    assert "stages" not in done[chests[0] : chests[1]]


def test_chests_are_the_last_thing_before_he_stops(script):
    """MarmeladenSoos: keine Pausen, Truhen als Allerletztes, und dann darf er aufhören."""
    prepare, run, done = script
    prepare(truhen=[4, 0])
    messages = []
    text = run(minutes=0, notify=lambda text, _files: messages.append(text))
    assert "Pause" not in done
    assert done[-1] == "truhen"
    assert "Truhen: 4" in text
    assert "nichts mehr zu tun" in messages[-1]


def test_free_attempts_only_once_a_day(script, game):
    prepare, run, done = script
    prepare(story=[5] * 6, stages=[1] * 6, truhen=[1] * 99)
    begin = game.now
    run(minutes=5 * 60, today=lambda: date(2026, 12, 26 + (game.now - begin > 9000)))
    for name in ("arena", "dream_realm", "post"):
        assert done.count(name) == 2


def test_diamonds_once_a_day_after_collecting_and_only_when_on(script, monkeypatch):
    prepare, run, done = script
    monkeypatch.setitem(TASKS, "diamanten", ("diamanten", lambda _bot: done.append("diamanten")))
    prepare(story=[1, 1, 0], stages=[2, 1, 0])
    run(minutes=60, late=("diamanten",))
    assert done.count("diamanten") == 1
    assert done.index("beschwoeren") < done.index("diamanten") < done.index("story")
    done.clear()
    prepare()
    run(minutes=60)
    assert "diamanten" not in done


def test_second_start_goes_straight_to_the_story(script):
    prepare, run, done = script
    prepare(story=[0])
    text = run(minutes=60, done_before=dict.fromkeys([*START, *play.FREE], 600))
    assert done[0] == "story"
    assert not {"belohnungen", "arena", "dream_realm", "inventar"} & set(done)
    assert "Beim Start schon erledigt: belohnungen" in text


def test_what_is_due_still_runs_and_makes_heroes_stronger(script):
    prepare, run, done = script
    prepare(story=[0])
    before = dict.fromkeys([*START, *play.FREE], 600)
    del before["belohnungen"], before["arena"]
    run(minutes=60, done_before=before)
    assert done[:5] == ["belohnungen", "quests", "aufstieg", *STRONGER]
    assert "arena" in done and "dream_realm" not in done


def test_rewards_come_again_two_hours_after_the_last_time(script):
    prepare, run, done = script
    prepare(minutes=20, story=[1] * 30, stages=[1] * 30)
    before = dict.fromkeys([*START, *play.FREE], 5400)  # vor anderthalb Stunden
    run(minutes=100, done_before=before)
    assert 1 <= done.index("belohnungen") <= 3


def test_too_few_diamonds_are_tried_again_after_collecting(script, monkeypatch):
    prepare, run, done = script

    def buy(bot):
        bot.note(
            f"Diamanten: 100 {play.TOO_FEW} für 210" if "diamanten" not in done else "Diamanten: erledigt"
        )
        done.append("diamanten")

    monkeypatch.setitem(TASKS, "diamanten", ("diamanten", buy))
    prepare(minutes=20, story=[1] * 30, stages=[1] * 30)
    run(minutes=900, late=("diamanten",))
    assert done.count("diamanten") == 2
    assert "belohnungen" in done[done.index("diamanten") :]


def test_failing_task_is_left_out_until_tomorrow(script):
    prepare, run, done = script
    prepare(arena=[BotError("Kein Gegner")] * 9, story=[1, 0] * 9, stages=[1] * 9)
    text = run(minutes=120)
    assert done.count("arena") == 2 * play.MAX_FAILS  # der Runner versucht es je Mal zweimal
    assert done.count("stages") > 6  # alles andere geht weiter
    assert text.count("- Kein Gegner") == 1


def test_chests_only_when_wanted(script):
    """MarmeladenSoos, 02.01.2027: Truhen dauern zu lange, in spielen.bat sollen sie nicht mehr vorkommen."""
    prepare, run, done = script
    prepare(truhen=[3] * 9)
    assert "alles erledigt" in run(minutes=600, chests=False)
    assert "truhen" not in done
    assert DEFAULTS["truhen"]["in_spielen"] is False


def test_chests_stop_at_the_time_limit(script):
    """MarmeladenSoos: Truhen brauchen ein Zeitlimit. Es gilt für den ganzen Lauf."""
    prepare, run, done = script
    prepare(truhen=[3] * 9)
    text = run(minutes=600, chest_limit=30)
    assert 1 <= done.count("truhen") <= 30
    assert "alles erledigt" in text


def test_result_of_an_interrupted_task_is_in_the_report(monkeypatch, game, tmp_path):
    """Am 29.12.2026 stand "Truhen: 0" im Bericht, dabei waren es 13."""

    def stopped(bot):
        bot.note("13 Truhen geöffnet, 6 nicht")
        raise KeyboardInterrupt

    monkeypatch.setitem(TASKS, "truhen", ("Truhen", stopped))
    one = play.Game(connect=lambda: game.bot(tmp_path), max_seconds=600)
    with pytest.raises(KeyboardInterrupt):
        one.do("truhen", "Test")
    assert "Truhen: 13" in play.report(one)


def test_story_waits_until_enough_stages_are_won(script):
    """Für das nächste Gebiet fehlte Stage 255. Vorher lief er in jeder Runde umsonst hin."""
    prepare, run, done = script
    locked = "Für das nächste Gebiet fehlt AFK Stage 255, geschafft ist 229"
    prepare(story=[(3, locked), 7], stages=[10, 10, 6], leveln=[1] * 9)
    messages = []
    run(minutes=60, notify=lambda text, _files: messages.append(text))
    fights = [n for n in done if n in ("story", "stages")]
    # Die Stages hat die Story gerade selbst versucht. Erst nach dem Leveln lohnt es sich wieder, und
    # sobald genug gewonnen sind, geht es sofort mit der Story weiter.
    assert fights[:5] == ["story", "stages", "stages", "stages", "story"]
    second = [i for i, name in enumerate(done) if name == "story"][1]
    assert done[second - 1] == "stages"
    assert not any("braucht Hilfe" in m for m in messages)


def test_time_of_the_main_quest_is_remembered(script, tmp_path):
    """Die Hauptquest öffnet erst in 13 Stunden. Nach einem Neustart weiß er das noch."""
    prepare, run, done = script
    prepare(story=[(0, f"{play.WAITING} 13h 3m")])
    text = run(minutes=0)
    assert "Hauptquest geht weiter:" in text
    assert done.count("story") == 1
    run(minutes=0)
    assert done.count("story") == 1
    run(minutes=0, now=lambda: 2e9)
    assert done.count("story") > 1
    (tmp_path / play.STATE).write_text("kaputt")
    assert play.read_state(tmp_path / play.STATE) == 0


def test_main_quest_opens_while_he_looks_for_chests(script):
    prepare, run, done = script
    prepare(story=[(0, f"{play.WAITING} 1h 30m"), 3], truhen=[1] * 30)
    run(minutes=0)
    first, second = [i for i, name in enumerate(done) if name == "story"][:2]
    assert "truhen" in done[first:second]
    assert "Pause" not in done


def test_short_wait_for_the_main_quest(script):
    prepare, run, done = script
    prepare(story=[(0, f"{play.WAITING} 25m"), 3])
    text = run(minutes=0)
    assert done[done.index("Pause") + 1] == "story"
    assert "Story: 3 Schritte" in text


def test_game_stays_unreachable(script, game, monkeypatch):
    prepare, run, done = script
    prepare()

    def reconnect(run_, *_args, **_kwargs):
        game.now += 60
        run_.aborted = "Verbindung zu BlueStacks: weg"

    monkeypatch.setattr(play, "run_with_reconnect", reconnect)
    assert "nicht erreichbar" in run(minutes=0)
    assert set(done) == {"Pause"}


def test_game_that_cannot_be_reached(script, game, monkeypatch):
    """BlueStacks ist zu: kurz warten und wieder versuchen, statt alle Aufgaben scheitern zu lassen."""
    prepare, run, done = script
    prepare()
    broken = {"left": 6}
    connect = play.run_with_reconnect

    def reconnect(run_, *args, **kwargs):
        if broken["left"]:
            broken["left"] -= 1
            game.now += 60
            run_.aborted = "Verbindung zu BlueStacks: weg"
            return
        connect(run_, *args, **kwargs)

    monkeypatch.setattr(play, "run_with_reconnect", reconnect)
    messages = []
    run(minutes=60, notify=lambda text, _files: messages.append(text))
    assert "story" in done
    assert sum("nicht erreichbar" in m for m in messages) == 1


def test_errors_do_not_stop_the_test(script):
    prepare, run, _ = script
    prepare(story=[BotError("Knopf fehlt")] * 2, stages=[NotAvailable("gesperrt")])
    text = run()
    assert "[FEHLER] story" in text
    assert "[GESPERRT] stages" in text
    assert "- Knopf fehlt" in text


def test_stops_when_time_is_up(script):
    prepare, run, done = script
    prepare(story=[9] * 9, minutes=10)
    text = run(minutes=105)
    assert done == [*START, "story"]
    assert "Zeit ist um" in text


def test_report_is_written_after_every_step(script, tmp_path):
    """Beim Schließen des Fensters bleibt keine Zeit mehr zum Schreiben."""
    prepare, run, _ = script
    prepare()
    seen = []

    def story(_bot):
        seen.append((tmp_path / play.FILE).read_text(encoding="utf-8"))
        raise KeyboardInterrupt

    TASKS["story"] = ("story", story)
    messages = []
    with pytest.raises(KeyboardInterrupt):
        run(notify=lambda text, _files: messages.append(text))
    assert "läuft noch" in seen[0] and "leveln" in seen[0]
    assert "von Hand abgebrochen" in (tmp_path / play.FILE).read_text(encoding="utf-8")
    assert messages == []


def test_settings_keep_the_original():
    changed = play.settings(DEFAULTS)
    assert changed["kampf"]["bei_niederlage_aufhoeren"] is True
    assert changed["kampf"]["max_minuten"] == 30
    assert changed["helden"]["max_levelschritte"] == 150
    assert changed["story"]["stages_freispielen"] is True
    assert DEFAULTS["helden"]["max_levelschritte"] == 50
    assert DEFAULTS["kampf"]["bei_niederlage_aufhoeren"] is False


def test_new_heroes_are_scanned_before_the_fights(script):
    """Sonst kennt das Team nach dem Guide die gerade beschworenen Helden nicht."""
    prepare, run, done = script
    prepare(beschwoeren=[10])
    run()
    assert done[: len(SCANNED)] == SCANNED


def test_missing_hero_list_is_scanned_first(script, tmp_path):
    prepare, run, done = script
    prepare()
    (tmp_path / "helden.json").unlink()
    run()
    assert done[: len(SCANNED)] == SCANNED
    assert done.count("helden_scan") == 1


def test_asks_for_help_at_once_but_only_once(script):
    prepare, run, done = script
    prepare(story=[(1, "Rätsel"), (0, "Rätsel")], leveln=[0, 1])
    messages = []
    run(notify=lambda text, files: messages.append((len(done), text)))
    when, first = messages[0]
    assert done[when - 1] == "story"  # sofort, nicht erst am Ende
    assert "braucht Hilfe" in first and "Rätsel" in first
    assert sum("braucht Hilfe" in text for _, text in messages) == 1
    assert "AFKBot ist fertig" in messages[-1][1]
    assert "- Rätsel" in messages[-1][1]
    assert "Ablauf" not in messages[-1][1]


def test_error_is_reported_with_picture(script):
    prepare, run, _ = script
    prepare(story=[BotError("Knopf fehlt")] * 2)
    messages = []
    run(notify=lambda text, files: messages.append((text, files)))
    assert "Knopf fehlt" in messages[0][0]
    assert messages[0][1][0].suffix == ".png"


def test_floors_of_all_towers_are_added_up(script, monkeypatch):
    prepare, run, _ = script
    prepare()

    def towers(bot):
        bot.note("Tower of Nature: 12 Stockwerke geschafft, Start bei Stockwerk 1")
        bot.note("Tower of Eternity: 14 Stockwerke geschafft, Start bei Stockwerk 1")

    monkeypatch.setitem(TASKS, "tuerme", ("tuerme", towers))
    text = run(minutes=13)
    assert "Türme: 26 Stockwerke" in text


def test_collects_and_reports_in_a_long_run(script):
    prepare, run, done = script
    prepare(story=[5] * 40, minutes=10)
    messages = []
    run(minutes=8 * 60, notify=lambda text, _files: messages.append(text))
    assert done.count("belohnungen") >= 3
    reports = [m for m in messages if m.startswith("**Zwischenstand")]
    assert len(reports) == 2
    assert reports[0].startswith("**Zwischenstand nach 3 Stunden**")


@pytest.mark.parametrize(("levels", "times"), [(0, 1), (5, 2)])
def test_no_new_try_at_the_stage_where_both_teams_lost(script, monkeypatch, levels, times):
    """Erst mit stärkeren Helden. Fremde Aufstellungen kopiert er beim Spielen nicht."""
    prepare, run, done = script
    prepare(leveln=[0, levels])

    def fight(bot):
        done.append("stages")
        bot.note(TEAMS_LOST)
        bot.note(f"{56 if done.count('stages') == 1 else 0} Stages geschafft")

    monkeypatch.setitem(TASKS, "stages", ("stages", fight))
    text = run(minutes=60)
    assert done.count("stages") == times
    assert "stages_empfohlen" not in done
    assert "AFK Stages: 56" in text


def test_same_quest_again_and_again_is_no_progress(script, monkeypatch):
    prepare, run, done = script
    prepare()

    def story(bot):
        done.append("story")
        bot.note("Story: 7 Schritte, 0 Kämpfe, 0 Gespräche übersprungen")
        bot.note("Stand: Thorned Sage | Meet with Eomir (0/1)")
        bot.note("Zeit ist um")

    monkeypatch.setitem(TASKS, "story", ("story", story))
    run(minutes=60)
    assert done[: done.index("stages")].count("story") == play.MAX_SAME_QUEST + 1


def test_waiting_time_is_read():
    text = f"AFK Stage 255 fehlt. {play.WAITING} 8h 31m. Bitte hier helfen"
    assert play.wait_seconds(text) == 8 * 3600 + 31 * 60
    assert play.wait_seconds(f"{play.WAITING} bald") == 3600


def test_report_shows_the_ranks():
    game = play.Game(connect=None, max_seconds=1, ranks=lambda: ["Platz Arena: Adept I (Stand 28.12.)"])
    text = play.report(game)
    assert "Platz Arena: Adept I (Stand 28.12.)" in text
    assert "Platz Arena" in play.summary(text)


def test_new_heroes_are_scanned_at_once(script, monkeypatch):
    prepare, run, done = script
    prepare(story=[1, 0])

    def level(bot):
        if "leveln" not in done:
            bot.note("2 neue Helden freigeschaltet")
        done.append("leveln")

    monkeypatch.setitem(TASKS, "leveln", ("leveln", level))
    run()
    assert done[done.index("ausruestung") + 1] == "helden_scan"


def test_codes_run_once_a_day_when_wanted(script, monkeypatch):
    prepare, run, done = script
    prepare()
    monkeypatch.setitem(TASKS, "codes", ("codes", lambda _bot: done.append("codes")))
    run(extra=("codes",))
    assert done[0] == "codes" and done.count("codes") == 1


def test_nothing_is_recycled_after_equipping_failed(script):
    """Sonst schmilzt er vielleicht etwas ein, das noch jemand tragen sollte."""
    prepare, run, done = script
    prepare(ausruestung=[BotError("Knopf fehlt")] * 9)
    run()
    assert "inventar" not in done


def test_heroes_from_soulstones_are_scanned(script, monkeypatch):
    prepare, run, done = script
    prepare()

    def inventory(bot):
        done.append("inventar")
        bot.note("1 Mal Seelensteine eingelöst")

    monkeypatch.setitem(TASKS, "inventar", ("inventar", inventory))
    run()
    assert done[done.index("inventar") + 1] == "helden_scan"
