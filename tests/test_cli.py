import pytest

from afkbot import cli, discord, schedule
from afkbot.tasks import TASKS


@pytest.fixture
def app(game, tmp_path, monkeypatch):
    """Befehle gegen das simulierte Spiel, ohne echte Dateien im Bot-Ordner."""
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "_logging", lambda: None)
    monkeypatch.setattr(cli.Device, "connect", lambda _config: game)
    monkeypatch.setattr(cli, "make_ocr_reader", lambda _cores: game.read)
    monkeypatch.setattr(cli, "Bot", lambda *_: game.bot(tmp_path))
    monkeypatch.setattr(cli, "update_guide", lambda *_: True)
    game.address = "test"
    return lambda *args: cli.main(["--config", str(tmp_path / "config.toml"), *args])


def test_list_shows_every_task(app, capsys):
    assert app("list") == 0
    shown = capsys.readouterr().out
    assert all(name in shown for name in TASKS)


def test_check_taps_nothing(app, game, capsys):
    assert app("check") == 0
    assert "Hauptansicht erkannt: ja" in capsys.readouterr().out
    assert game.taps == []


def test_check_shows_popup(app, game, capsys):
    game.ask("Hallo?")
    app("check")
    assert "Popup erkannt: Hallo?" in capsys.readouterr().out
    assert game.popup


def test_screenshot(app, tmp_path):
    assert app("screenshot") == 0
    assert list((tmp_path / "debug").glob("*_manuell.png"))


def test_run_reports_success_and_failure(app, monkeypatch):
    done = []
    monkeypatch.setitem(TASKS, "post", ("Post", lambda bot: done.append("post")))
    assert app("run", "post") == 0
    assert app("run", "arena") == 2
    assert done == ["post"]


def test_run_uses_own_config(app, tmp_path, monkeypatch):
    done = []
    monkeypatch.setitem(TASKS, "freunde", ("Freunde", lambda bot: done.append("freunde")))
    (tmp_path / "eigene-config.toml").write_text('[ablauf]\naufgaben = ["freunde"]\n')
    assert app("run") == 0
    assert done == ["freunde"]


def test_mistakes_are_explained(app, tmp_path, caplog):
    assert app("run", "putzen") == 1
    assert "Unbekannte Aufgabe: putzen" in caplog.text
    (tmp_path / "eigene-config.toml").write_text("[kampf]\nversuche = 'x'\n")
    assert app("run") == 1
    assert "eigene-config.toml" in caplog.text


def test_schedule_command(app, monkeypatch, capsys):
    scripts = []
    monkeypatch.setattr(schedule, "_powershell", scripts.append)
    assert app("zeitplan", "6:00") == 0
    assert "06:00 Uhr" in capsys.readouterr().out
    assert app("zeitplan", "aus") == 0
    assert "Register-ScheduledTask" in scripts[0]
    assert "Unregister-ScheduledTask" in scripts[1]
    assert app("zeitplan", "morgens") == 1


def test_discord_command(app, tmp_path, monkeypatch, capsys):
    url = "https://discord.com/api/webhooks/1/geheim"
    sent = []
    monkeypatch.setattr("builtins.input", lambda _: url)
    monkeypatch.setattr(discord, "send", lambda *args: sent.append(args))
    assert app("discord") == 0
    assert sent[0][0] == url
    assert discord.load_url(tmp_path) == url
    assert "geheim" not in capsys.readouterr().out


def test_testrunde_can_be_left_at_once(app, game, tmp_path, monkeypatch):
    answers = iter(["", "q"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert app("testrunde") == 0
    assert game.taps == []
