import cv2
import numpy as np
import pytest

from afkbot import device
from afkbot.config import DEFAULTS
from afkbot.device import Device
from afkbot.errors import DeviceError, SetupError


class Result:
    def __init__(self, stdout=b"", returncode=0, stderr=b""):
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr


@pytest.fixture
def adb(monkeypatch, tmp_path):
    """Nachgestelltes adb. answers: Teil des Befehls -> Ausgabe oder Fehler."""
    program = tmp_path / "adb.exe"
    program.write_text("")
    answers = {
        "get-state": b"device\n",
        "sys.boot_completed": b"1\n",
        "path": b"package:/x\n",
        "pidof": b"42\n",
    }
    calls = []

    def run(command, **_options):
        calls.append(command[1:])
        for part, answer in answers.items():
            if part in command:
                if isinstance(answer, Exception):
                    raise answer
                return answer if isinstance(answer, Result) else Result(answer)
        return Result()

    monkeypatch.setattr(device.subprocess, "run", run)
    config = {**DEFAULTS["geraet"], "adb_pfad": str(program), "adresse": "127.0.0.1:5555"}
    return config, answers, calls


def test_connects(adb):
    config, _, calls = adb
    assert Device.connect(config).address == "127.0.0.1:5555"
    assert calls[0] == ["connect", "127.0.0.1:5555"]


@pytest.mark.parametrize(("part", "answer", "message"), [
    ("get-state", b"offline\n", "nicht bereit"),
    ("get-state", Result(returncode=1, stderr=b"device not found"), "device not found"),
    ("sys.boot_completed", b"\n", "Android startet noch"),
    ("path", b"", "nicht installiert"),
    ("connect", OSError("weg"), "antwortet nicht"),
])  # fmt: skip
def test_explains_why_it_cannot_connect(adb, part, answer, message):
    config, answers, _ = adb
    answers[part] = answer
    with pytest.raises(DeviceError, match=message):
        Device.connect(config)


def test_missing_adb_is_a_setting_problem(monkeypatch, tmp_path):
    with pytest.raises(SetupError, match="existiert nicht"):
        device.find_adb(str(tmp_path / "fehlt.exe"))
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.setattr(device.shutil, "which", lambda _: None)
    with pytest.raises(SetupError, match="BlueStacks 5 installiert"):
        device.find_adb()


def test_finds_adb_of_bluestacks(monkeypatch, tmp_path):
    program = tmp_path / "BlueStacks_nxt" / "HD-Adb.exe"
    program.parent.mkdir()
    program.write_text("")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert device.find_adb() == str(program)


def test_screenshot(adb):
    config, answers, _ = adb
    phone = Device.connect(config)
    image = np.zeros((1920, 1080, 3), np.uint8)
    answers["screencap"] = cv2.imencode(".png", image)[1].tobytes()
    assert phone.screenshot().shape == (1920, 1080, 3)
    answers["screencap"] = b""
    with pytest.raises(DeviceError, match="kein Bildschirmfoto"):
        phone.screenshot()


def test_inputs(adb):
    config, answers, calls = adb
    phone = Device.connect(config)
    calls.clear()
    phone.tap(1, 2)
    phone.swipe(1, 2, 3, 4, 500)
    phone.back()
    phone.start_game()
    phone.stop_game()
    sent = [" ".join(c[3:]) for c in calls]
    assert sent[:3] == ["input tap 1 2", "input swipe 1 2 3 4 500", "input keyevent 4"]
    assert "com.farlightgames.igame.gp" in sent[3]
    assert sent[4] == "am force-stop com.farlightgames.igame.gp"
    assert phone.game_running()
    answers["pidof"] = b""
    assert not phone.game_running()


def test_only_plain_text_reaches_the_shell(adb):
    config, _, calls = adb
    connected = Device.connect(config)
    connected.type_text("CHRISTMAS2026")
    assert calls[-1][-3:] == ["input", "text", "CHRISTMAS2026"]
    for text in ("", "a b", "x;reboot", "$(id)", "Ä"):
        with pytest.raises(ValueError):
            connected.type_text(text)


@pytest.mark.parametrize("extra", [b"", b"\0\0\0\0"])
def test_raw_picture(extra):
    pixels = np.array([[[1, 2, 3, 255], [4, 5, 6, 255]]], np.uint8)
    data = np.array([2, 1, 1], "<u4").tobytes() + extra + pixels.tobytes()
    assert device.raw_picture(data).tolist() == [[[3, 2, 1], [6, 5, 4]]]
    assert device.raw_picture(data[:-1]) is None
    assert device.raw_picture(b"") is None


def test_falls_back_to_png(adb):
    config, answers, calls = adb
    connected = Device.connect(config)
    answers["-p"] = cv2.imencode(".png", np.full((4, 3, 3), 7, np.uint8))[1].tobytes()
    answers["screencap"] = b"unbekannt"
    assert connected.screenshot().shape == (4, 3, 3)
    connected.screenshot()
    assert [c[-1] for c in calls if "screencap" in c] == ["screencap", "-p", "-p"]
