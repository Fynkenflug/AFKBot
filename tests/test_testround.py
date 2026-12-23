import pytest

from afkbot import testround
from afkbot.errors import BotError, DeviceError
from afkbot.tasks import TASKS
from afkbot.testround import Cleaner, Step


class Person:
    """Beantwortet Fragen der Reihe nach, danach immer mit Enter."""

    def __init__(self, *answers):
        self.answers, self.asked, self.heard = list(answers), [], []

    def ask(self, text):
        self.asked.append(text)
        return self.answers.pop(0) if self.answers else ""

    def say(self, text):
        self.heard.append(text)


def play(game, tmp_path, person, *steps, monkeypatch):
    monkeypatch.setattr(testround, "STEPS", steps)
    return testround.run(game.bot(tmp_path), person.ask, person.say).read_text(encoding="utf-8")


def test_cleaner(monkeypatch):
    monkeypatch.setenv("USERNAME", "Benni")
    clean = Cleaner(["Sacrifar", "龍"])
    assert clean(r"Bild: C:\Users\Benni K\AFKBot\debug\x.png") == r"Bild: C:\Users\X\AFKBot\debug\x.png"
    assert clean("  540   827  Sacrifar") == "  540   827  SPIELER"
    assert clean("Sacrlfar grüßt 龍") == "SPIELER grüßt SPIELER"
    assert clean("ID 123456789, Kampfkraft 1905") == "ID NUMMER, Kampfkraft 1905"
    assert clean("Battle Modes AFK Progress") == "Battle Modes AFK Progress"


def test_reads_screen_without_tapping(game, tmp_path, monkeypatch):
    game.add("victory", [("Sacrifar", 540, 827), ("Battle", 748, 1801)])
    game.state = "victory"
    person = Person("Sacrifar", "", "n", "")
    text = play(
        game, tmp_path, person, Step("Sieg", "Gewinne", testround.read_screen), monkeypatch=monkeypatch
    )
    assert "== Sieg ==" in text
    assert "  748  1801  Battle" in text
    assert "SPIELER" in text
    assert "Sacrifar" not in text
    assert sum("richtige Bildschirm" in q for q in person.asked) == 2
    assert game.taps == []


def test_task_messages_and_errors_are_recorded(game, tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO", logger="afkbot")

    def broken(bot):
        bot.note("angefangen")
        raise BotError("Knopf fehlt")

    monkeypatch.setitem(TASKS, "post", ("Post", broken))
    text = play(
        game, tmp_path, Person(), Step("Post", "", testround.run_task("post")), monkeypatch=monkeypatch
    )
    assert "angefangen" in text
    assert "Ergebnis: FEHLER: Knopf fehlt" in text


def test_skip_quit_and_questions(game, tmp_path, monkeypatch):
    steps = [Step(t, "", testround.question(f"{t}?")) for t in ("Eins", "Zwei", "Drei")]
    text = play(game, tmp_path, Person("", "s", "", "Antippen", "q"), *steps, monkeypatch=monkeypatch)
    assert "== Eins ==\n(übersprungen)" in text
    assert "Frage: Zwei?\nAntwort: Antippen" in text
    assert "Drei" not in text


def test_report_survives_lost_connection_and_old_one_is_kept(game, tmp_path, monkeypatch):
    def lost(_ctx):
        raise DeviceError("weg")

    (tmp_path / testround.FILE).write_text("alt")
    good = Step("Eins", "", testround.question("Und?"))
    with pytest.raises(DeviceError):
        play(game, tmp_path, Person(), good, Step("Zwei", "", lost), monkeypatch=monkeypatch)
    assert "== Eins ==" in (tmp_path / testround.FILE).read_text(encoding="utf-8")
    assert (tmp_path / testround.OLD_FILE).read_text() == "alt"


def test_quests_are_only_read(game, tmp_path, monkeypatch):
    rows = [
        ("Daily Quests", 218, 67),
        ("Give Favor x1.", 420, 473),
        ("Go", 861, 600),
        ("Quick Claim", 849, 1521),
    ]
    game.add("quests", rows)
    text = play(game, tmp_path, Person(), Step("Quests", "", testround.read_quests), monkeypatch=monkeypatch)
    assert "Give Favor x1. -> keine Aufgabe" in text
    assert [t for t in game.taps if t[0] == "quests"] == []


def test_second_scan_shows_differences(game, tmp_path, monkeypatch):
    ranks = iter(["Mythic", "Mythic+"])

    def scan(bot):
        hero = {"name": "Gunnar", "aufstieg": next(ranks), "ex": 0}
        testround.store.write_json(tmp_path / testround.store.ROSTER_FILE, {"gescannt": 1, "helden": [hero]})

    monkeypatch.setitem(TASKS, "helden_scan", ("Scan", scan))
    text = play(game, tmp_path, Person(), Step("Scan", "", testround.scan_twice), monkeypatch=monkeypatch)
    assert "Unterschiede zwischen beiden Scans: Gunnar" in text


def test_every_real_step_can_be_skipped(game, tmp_path):
    person = Person("", *["s"] * len(testround.STEPS))
    text = testround.run(game.bot(tmp_path), person.ask, person.say).read_text(encoding="utf-8")
    assert text.count("(übersprungen)") == len(testround.STEPS)
    assert game.taps == []


def test_wrong_screen_is_noticed(game, tmp_path, monkeypatch):
    game.add("result", [("Retry", 749, 1826)])
    person = Person("", "")
    plain = person.ask

    def ask(text):
        if "noch einmal lesen, b" in text:
            game.state = "result"
        return plain(text)

    person.ask = ask
    step = Step("Niederlage", "", testround.read_screen)
    text = play(game, tmp_path, person, step, monkeypatch=monkeypatch)
    assert any("'Hauptansicht'" in line for line in person.heard)
    assert "Retry" in text
    assert "Mystical" not in text


def test_formation_is_right_only_where_expected(game, tmp_path, monkeypatch):
    game.add("prep", [("Auto Battle", 300, 1789), ("Battle", 897, 1789)])
    game.state = "prep"
    person = Person("", "", "", "", "b")
    steps = [Step("Eins", "", testround.read_formation), Step("Zwei", "", testround.read_screen)]
    text = play(game, tmp_path, person, *steps, monkeypatch=monkeypatch)
    assert text.count("sah aus wie: Aufstellung") == 1
    assert "sah aus wie" in text.split("== Zwei ==")[1]


def test_failed_scan_is_not_repeated(game, tmp_path, monkeypatch):
    def broken(_bot):
        raise BotError("kaputt")

    monkeypatch.setitem(TASKS, "helden_scan", ("Scan", broken))
    person = Person()
    text = play(game, tmp_path, person, Step("Scan", "", testround.scan_twice), monkeypatch=monkeypatch)
    assert text.count("kaputt") == 1
    assert "Zweiter Scan ausgelassen" in text
    assert not any("Vergleiche" in q for q in person.asked)
