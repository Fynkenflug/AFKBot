"""Verbindung zum Emulator über ADB: Bildschirmfoto, Tippen, Wischen, App starten."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .errors import DeviceError, SetupError

DEFAULT_ADDRESS = "127.0.0.1:5555"


def _bluestacks_dirs(env: str, folders: tuple[str, ...]) -> list[Path]:
    base = os.environ.get(env)
    return [Path(base) / f for f in folders] if base else []


def find_adb(configured: str = "") -> str:
    if configured:
        if Path(configured).is_file():
            return configured
        raise SetupError(f"adb_pfad existiert nicht: {configured}")
    for folder in _bluestacks_dirs("ProgramFiles", ("BlueStacks_nxt", "BlueStacks_nxt_cn")):
        candidate = folder / "HD-Adb.exe"
        if candidate.is_file():
            return str(candidate)
    if found := shutil.which("adb"):
        return found
    raise SetupError(
        "adb nicht gefunden. Ist BlueStacks 5 installiert? "
        "Sonst den Pfad zu HD-Adb.exe als adb_pfad in eigene-config.toml eintragen."
    )


def parse_bluestacks_ports(text: str) -> list[str]:
    """Liest die ADB-Ports aller Instanzen aus bluestacks.conf."""
    ports = re.findall(r'^bst\.instance\.[^=]+\.status\.adb_port="(\d+)"', text, re.M)
    return list(dict.fromkeys(ports))


def bluestacks_conf() -> str:
    """Inhalt aller gefundenen bluestacks.conf."""
    texts = []
    for folder in _bluestacks_dirs("ProgramData", ("BlueStacks_nxt", "BlueStacks_nxt_cn")):
        conf = folder / "bluestacks.conf"
        if conf.is_file():
            texts.append(conf.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(texts)


def candidate_addresses(configured: str = "") -> list[str]:
    if configured:
        return [configured]
    found = [f"127.0.0.1:{p}" for p in parse_bluestacks_ports(bluestacks_conf())]
    return list(dict.fromkeys([*found, DEFAULT_ADDRESS]))


def raw_picture(data: bytes) -> np.ndarray | None:
    """Bild von "screencap" ohne -p: Breite, Höhe, Format (1 = RGBA), ab Android 9 noch ein Farbraum, dann Punkte."""
    if len(data) < 12:
        return None
    width, height, kind = (int(v) for v in np.frombuffer(data, "<u4", 3))
    head = len(data) - width * height * 4
    if kind not in (1, 2) or head not in (12, 16) or not width or not height:
        return None
    pixels = np.frombuffer(data, np.uint8, offset=head).reshape(height, width, 4)
    return cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGR)


class Device:
    def __init__(self, adb: str, address: str, package: str) -> None:
        self.adb = adb
        self.address = address
        self.package = package
        self.raw = True  # ungepackte Bilder sparen dem Emulator das Packen als PNG

    @classmethod
    def connect(cls, cfg: dict) -> Device:
        """Verbindet sich mit der ersten erreichbaren Instanz, auf der das Spiel installiert ist."""
        adb = find_adb(cfg["adb_pfad"])
        problems = []
        for address in candidate_addresses(cfg["adresse"]):
            device = cls(adb, address, cfg["paket"])
            try:
                if re.search(r":\d+$", address):
                    device._run([adb, "connect", address])
                if device._adb("get-state").strip() != b"device":
                    problems.append(f"{address}: nicht bereit")
                elif device.shell("getprop", "sys.boot_completed").strip() != "1":
                    problems.append(f"{address}: Android startet noch")
                elif not device.shell("pm", "path", device.package).strip():
                    problems.append(f"{address}: AFK Journey ist dort nicht installiert")
                else:
                    return device
            except DeviceError as error:
                problems.append(f"{address}: {error}")
        raise DeviceError(
            "Kein passender Emulator gefunden. Läuft BlueStacks, und ist unter "
            "Einstellungen > Erweitert 'Android Debug Bridge' eingeschaltet?\n  " + "\n  ".join(problems)
        )

    def _run(self, command: list[str], check: bool = True) -> bytes:
        try:
            # Der Dienst von adb startet mit dem ersten Befehl und soll nicht die niedrige Priorität des Bots erben.
            normal = getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0)
            result = subprocess.run(
                command, capture_output=True, timeout=30, check=False, creationflags=normal
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DeviceError(f"adb antwortet nicht ({error})") from error
        if check and result.returncode != 0:
            message = (result.stderr or result.stdout).decode(errors="replace").strip()
            raise DeviceError(message or f"adb-Fehler {result.returncode}")
        return result.stdout

    def _adb(self, *args: str, check: bool = True) -> bytes:
        return self._run([self.adb, "-s", self.address, *args], check)

    def shell(self, *args: str) -> str:
        # pidof und pm melden "nichts gefunden" als Fehlercode; ein echter
        # Verbindungsabbruch fällt spätestens beim nächsten Bildschirmfoto auf.
        return self._adb("shell", *args, check=False).decode(errors="replace")

    def screenshot(self) -> np.ndarray:
        if self.raw:
            image = raw_picture(self._adb("exec-out", "screencap"))
            if image is not None:
                return image
            self.raw = False  # dieses Android liefert ein anderes Format, dann eben gepackt
        data = self._adb("exec-out", "screencap", "-p")
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
        if image is None:
            raise DeviceError("Der Emulator hat kein Bildschirmfoto geliefert.")
        return image

    def tap(self, x: int, y: int) -> None:
        self._adb("shell", "input", "tap", str(x), str(y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int) -> None:
        self._adb("shell", "input", "swipe", *map(str, (x1, y1, x2, y2, ms)))

    def type_text(self, text: str) -> None:
        """Schreibt in das offene Eingabefeld. Nur Buchstaben und Ziffern, denn adb reicht den Text an eine Shell."""
        if not re.fullmatch(r"[A-Za-z0-9]+", text):
            raise ValueError(f"Nur Buchstaben und Ziffern sind erlaubt: {text!r}")
        self._adb("shell", "input", "text", text)

    def back(self) -> None:
        self._adb("shell", "input", "keyevent", "4")

    def game_running(self) -> bool:
        return bool(self.shell("pidof", self.package).strip())

    def start_game(self) -> None:
        self.shell("monkey", "-p", self.package, "-c", "android.intent.category.LAUNCHER", "1")

    def stop_game(self) -> None:
        self.shell("am", "force-stop", self.package)
