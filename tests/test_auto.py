import json
import os
import subprocess
import time
import urllib.error
from email.message import Message

import numpy as np
import pytest

import afkbot.auto as auto_module
from afkbot import bluestacks, discord, runner, schedule
from afkbot.auto import NEEDS_HEROES, with_scan
from afkbot.config import DEFAULTS
from afkbot.errors import BotError, DeviceError, NotAvailable, SetupError
from afkbot.runner import Result, Run, run_with_reconnect, single_instance
from afkbot.tasks import TASKS, portraits

URL = "https://discord.com/api/webhooks/123456/geheim-ABC_def"


@pytest.fixture
def tasks(monkeypatch):
    """Ersetzt Aufgaben durch einfache Funktionen."""

    def install(**functions):
        for name, function in functions.items():
            monkeypatch.setitem(TASKS, name, (name.title(), function))

    return install


def failing(times, error=None):
    left = [times]

    def task(bot):
        if left[0]:
            left[0] -= 1
            raise error or BotError("kaputt")
        bot.note("geklappt")

    return task


# ---- Ablauf ----


def test_failed_task_is_retried_once(game, tmp_path, tasks):
    tasks(post=failing(1), arena=failing(5), freunde=failing(0))
    run = Run(["post", "arena", "freunde"])
    run.execute(game.bot(tmp_path))
    assert run.failed() == ["arena"]
    assert run.results["post"].attempts == run.results["arena"].attempts == 2
    assert run.results["post"].notes == ["geklappt"]
    assert run.results["arena"].picture.is_file()


def test_programming_error_does_not_end_run(game, tmp_path, tasks):
    tasks(post=failing(9, KeyError("x")), freunde=failing(0))
    run = Run(["post", "freunde"])
    run.execute(game.bot(tmp_path))
    assert run.failed() == ["post"]
    assert run.results["freunde"].ok


def test_stops_after_many_failures(game, tmp_path, tasks):
    names = ["post", "freunde", "arena", "gilde", "events", "quests"]
    tasks(**{n: failing(9) for n in names})
    run = Run(names)
    run.execute(game.bot(tmp_path))
    assert "hintereinander" in run.aborted
    assert run.open() == ["events", "quests"]
    assert all(r.attempts == 1 for r in run.results.values())


def test_locked_features_do_not_count_as_failures(game, tmp_path, tasks):
    names = ["post", "freunde", "arena", "gilde", "dream_realm", "quests"]
    tasks(**{n: failing(9, NotAvailable("fehlt")) for n in names[:-1]}, quests=failing(0))
    run = Run(names)
    run.execute(game.bot(tmp_path))
    assert not run.failed()
    assert not run.aborted
    assert run.results["post"].attempts == 1
    text = discord.report(run, 1)
    assert "1 geschafft, 0 fehlgeschlagen, 5 übersprungen" in text
    assert "⏭️ Post: fehlt" in text


def test_time_limit(game, tmp_path, tasks):
    tasks(post=lambda bot: bot.sleep(100), freunde=failing(0))
    run = Run(["post", "freunde"])
    bot = game.bot(tmp_path)
    run.execute(bot, deadline=bot.clock() + 50)
    assert run.aborted == "Zeitlimit erreicht"
    assert run.open() == ["freunde"]


def test_reconnect_continues_with_open_task(game, tmp_path, tasks):
    done = []
    tasks(
        post=lambda bot: done.append("post"),
        arena=failing(1, DeviceError("weg")),
        freunde=lambda bot: done.append("freunde"),
    )
    run = Run(["post", "arena", "freunde"])
    run_with_reconnect(run, lambda: game.bot(tmp_path), sleep=lambda _: None)
    assert done == ["post", "freunde"]
    assert not run.aborted
    assert not run.failed()


def test_gives_up_after_reconnects():
    calls = []

    def connect():
        calls.append(1)
        raise DeviceError("aus")

    run = Run(["post"])
    run_with_reconnect(run, connect, sleep=lambda _: None)
    assert len(calls) == 3
    assert "BlueStacks" in run.aborted


def test_wrong_setting_is_not_retried():
    calls = []

    def connect():
        calls.append(1)
        raise SetupError("Auflösung falsch")

    run = Run(["post"])
    run_with_reconnect(run, connect, sleep=lambda _: None)
    assert len(calls) == 1
    assert run.aborted == "Auflösung falsch"


def test_only_one_run_at_a_time():
    with single_instance(47699), pytest.raises(SetupError, match="läuft bereits"), single_instance(47699):
        pass
    with single_instance(47699):
        pass


# ---- BlueStacks ----

CONF = 'bst.instance.Pie64.status.adb_port="5555"\nbst.instance.Rvc64_2.status.adb_port="5575"\n'


def test_instance_name():
    assert bluestacks.instance_for("", CONF) == "Pie64"
    assert bluestacks.instance_for("127.0.0.1:5575", CONF) == "Rvc64_2"
    assert bluestacks.instance_for("127.0.0.1:1", CONF) is None
    assert bluestacks.instance_for("", "") is None


class Process:
    """HD-Player.exe: code ist der Rückgabewert, None heißt läuft noch."""

    pid = 4711

    def __init__(self, code=None):
        self.code, self.terminated = code, False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True


@pytest.fixture
def player(monkeypatch, tmp_path):
    """BlueStacks mit nachgestelltem Windows. Liefert (BlueStacks, Prozess, Befehle)."""

    def build(exit_code=None, closes=True):
        process, commands = Process(exit_code), []
        answers = [DeviceError("aus"), DeviceError("bootet"), "gerät"]

        def connect(_cfg):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        def taskkill(command, **_options):
            commands.append(command)
            if closes:
                process.code = 0

        now = [0.0]
        monkeypatch.setattr(bluestacks.Device, "connect", connect)
        monkeypatch.setattr(bluestacks, "find_player", lambda: tmp_path / "HD-Player.exe")
        monkeypatch.setattr(bluestacks, "bluestacks_conf", lambda: CONF)
        monkeypatch.setattr(bluestacks.subprocess, "Popen", lambda c, **_o: commands.append(c) or process)
        monkeypatch.setattr(bluestacks.subprocess, "run", taskkill)
        emulator = bluestacks.BlueStacks(
            DEFAULTS["geraet"], sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0]
        )
        return emulator, process, commands

    return build


def test_starts_and_closes_bluestacks_gently(player, tmp_path):
    emulator, process, commands = player()
    assert emulator.connect() == "gerät"
    emulator.close()
    assert commands == [
        [str(tmp_path / "HD-Player.exe"), "--instance", "Pie64"],
        ["taskkill", "/PID", "4711"],
    ]
    assert not process.terminated
    emulator.close()  # ein zweiter Aufruf schadet nicht
    assert len(commands) == 2


def test_foreign_bluestacks_stays_open(player):
    emulator, process, commands = player(exit_code=0)
    emulator.connect()
    emulator.close()
    assert len(commands) == 1
    assert not process.terminated


def test_hanging_bluestacks_is_ended(player):
    emulator, process, _ = player(closes=False)
    emulator.connect()
    emulator.close()
    assert process.terminated


# ---- Zeitplan ----


def test_times():
    assert schedule.parse_time("6:05") == "06:05"
    assert schedule.parse_time("23.59") == "23:59"
    for bad in ("24:00", "6", "06:60", "06:00'; rm"):
        with pytest.raises(ValueError, match="Uhrzeit"):
            schedule.parse_time(bad)


def test_paths_with_quotes_are_escaped(tmp_path):
    script = schedule.create_script("06:00", r"C:\Ben's Bot\python.exe", tmp_path, 5)
    assert r"'C:\Ben''s Bot\python.exe'" in script
    assert "-Hours 5" in script


@pytest.mark.skipif(os.name != "nt", reason="braucht PowerShell unter Windows")
def test_windows_understands_the_script(tmp_path):
    """Prüft nur die Schreibweise, legt nichts an."""
    script = schedule.create_script("06:00", r"C:\Ben's Bot\python.exe", tmp_path, 5)
    check = f"[void][scriptblock]::Create({schedule._quote(script)})"
    result = subprocess.run(["powershell", "-NoProfile", "-Command", check], capture_output=True, check=False)
    assert result.returncode == 0, result.stderr


# ---- Bericht ----


def sample():
    run = Run(["saison_stages", "arena", "post"])
    run.results["saison_stages"] = Result("saison_stages", True, ["12 Stages geschafft"])
    run.results["arena"] = Result("arena", False, error="Kein Gegner erkannt.")
    run.aborted = "Zeitlimit erreicht"
    return run


def test_report_text():
    text = discord.report(sample(), 41.6)
    assert "abgebrochen** nach 42 Minuten: 1 geschafft, 1 fehlgeschlagen" in text
    assert "✅ Saison-Stages pushen: 12 Stages geschafft" in text
    assert "Kein Gegner erkannt." in text
    assert "Nicht mehr drangekommen: post" in text
    run = sample()
    run.results["arena"].notes = ["2 Kämpfe"]
    assert "Kein Gegner erkannt.; 2 Kämpfe" in discord.report(run, 1)
    run = sample()
    run.results["arena"].error = "x" * 5000
    assert len(discord.report(run, 1)) <= discord.MAX_TEXT


def test_webhook_address_is_checked(tmp_path):
    for bad in (
        "",
        "http://discord.com/api/webhooks/1/a",
        "https://evil.example/api/webhooks/1/a",
        URL + "/x?y",
    ):
        with pytest.raises(discord.DiscordError):
            discord.save_url(tmp_path, bad)
    assert discord.load_url(tmp_path) is None
    discord.save_url(tmp_path, f" {URL}\n")
    assert discord.load_url(tmp_path) == URL


def test_message_with_picture(tmp_path):
    picture = tmp_path / "a.png"
    picture.write_bytes(b"\x89PNG daten")
    body, content_type = discord.build_body("Hallo @everyone ✅", [picture])
    boundary = content_type.split("boundary=")[1].encode()
    parts = body.split(b"--" + boundary)
    payload = json.loads(parts[1].split(b"\r\n\r\n", 1)[1])
    assert payload["content"] == "Hallo @everyone ✅"
    assert payload["allowed_mentions"] == {"parse": []}
    assert parts[2].endswith(b"\x89PNG daten\r\n")
    assert parts[3] == b"--\r\n"


def test_errors_never_show_the_address():
    def deny(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "x", Message(), None)

    def offline(request, timeout):
        raise urllib.error.URLError(request.full_url)

    for opener in (deny, offline):
        with pytest.raises(discord.DiscordError) as caught:
            discord.send(URL, "x", opener=opener)
        assert "geheim" not in str(caught.value)


# ---- Alles zusammen ----


def test_auto_reports_and_cleans_up(game, tmp_path, tasks, monkeypatch):
    tasks(post=failing(0), helden_scan=failing(0), arena=failing(9))
    sent, closed = [], []

    class Player:
        def __init__(self, _config): ...
        def connect(self):
            return game

        def close(self):
            closed.append(1)

    monkeypatch.setattr(auto_module, "BlueStacks", Player)
    monkeypatch.setattr(auto_module, "make_ocr_reader", lambda _cores: game.read)
    monkeypatch.setattr(auto_module, "Bot", lambda device, *_: game.bot(tmp_path))
    monkeypatch.setattr(auto_module, "update_guide", lambda *_: True)
    monkeypatch.setattr(discord, "send", lambda url, text, files: sent.append((url, text, files)))
    monkeypatch.setattr(runner.time, "sleep", lambda _: None)
    discord.save_url(tmp_path, URL)
    config = {**DEFAULTS, "ablauf": {"aufgaben": ["post", "arena"], "neustart_erlaubt": True, "merken": True}}
    assert auto_module.auto(config, tmp_path) == 2
    ((url, text, files),) = sent
    assert url == URL
    assert "2 geschafft, 1 fehlgeschlagen" in text  # vor der Arena kommt der helden_scan
    assert len(files) == 1
    assert closed == [1]


def test_old_debug_files_are_removed(tmp_path):
    old, new, other = (
        tmp_path / n for n in ("20260101-000000-1_x.png", "20261222-000000-1_x.png", "notiz.png")
    )
    for path in (old, new, other):
        path.write_text("x")
    os.utime(old, (1, 1))
    os.utime(other, (1, 1))
    auto_module.clean_debug(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["20261222-000000-1_x.png", "notiz.png"]


def test_notify_needs_setup_and_never_stops_the_game(tmp_path, monkeypatch, caplog):
    sent = []
    monkeypatch.setattr(discord, "send", lambda url, text, files: sent.append((text, files)))
    discord.notify(tmp_path, "Hilfe", [])
    assert sent == []  # noch nicht eingerichtet
    discord.save_url(tmp_path, URL)
    discord.notify(tmp_path, "x" * 5000, [tmp_path / "gibt-es-nicht.png"])
    assert len(sent[0][0]) == discord.MAX_TEXT
    assert sent[0][1] == []

    def offline(*_):
        raise discord.DiscordError("Discord ist nicht erreichbar.")

    monkeypatch.setattr(discord, "send", offline)
    discord.notify(tmp_path, "Hilfe", [])
    assert "nicht erreichbar" in caplog.text
    assert URL not in caplog.text


# ---- Helden-Scan bei Bedarf ----


@pytest.fixture
def scanned(tmp_path):
    (tmp_path / "helden.json").write_text(json.dumps({"gescannt": time.time() - 60, "helden": []}))
    portraits.save(tmp_path, "Valen", np.zeros((84, 96, 3), np.uint8))
    return tmp_path


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["story"], ["helden_scan", "story"]),
        (["post", "arena", "quests", "helden_scan"], ["post", "helden_scan", "arena", "quests"]),
        (["helden_scan", "story"], ["helden_scan", "story"]),
        (["post", "quests"], ["post", "quests"]),
    ],
)
def test_missing_scan_comes_before_the_first_task_that_needs_it(tmp_path, names, expected):
    assert with_scan(names, DEFAULTS, tmp_path) == expected


def test_no_scan_when_known_or_switched_off(scanned, tmp_path):
    assert with_scan(["story"], DEFAULTS, scanned) == ["story"]
    off = {**DEFAULTS, "helden": {**DEFAULTS["helden"], "automatisch_scannen": False}}
    assert with_scan(["story"], off, tmp_path / "leer") == ["story"]


def test_old_scan_or_missing_pictures_mean_a_new_scan(scanned):
    for path in (scanned / portraits.FOLDER).iterdir():
        path.unlink()
    assert with_scan(["story"], DEFAULTS, scanned) == ["helden_scan", "story"]
    portraits.save(scanned, "Valen", np.zeros((84, 96, 3), np.uint8))
    (scanned / "helden.json").write_text(json.dumps({"gescannt": time.time() - 8 * 86400, "helden": []}))
    assert with_scan(["story"], DEFAULTS, scanned) == ["helden_scan", "story"]


def test_tasks_that_need_heroes_exist():
    assert set(TASKS) >= NEEDS_HEROES
