"""Startet BlueStacks und beendet es wieder, wenn der Bot es selbst gestartet hat."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from .device import Device, bluestacks_conf
from .errors import DeviceError, SetupError

log = logging.getLogger("afkbot")

BOOT_SECONDS = 240


def find_player() -> Path | None:
    base = os.environ.get("ProgramFiles")
    for folder in ("BlueStacks_nxt", "BlueStacks_nxt_cn"):
        if base and (path := Path(base) / folder / "HD-Player.exe").is_file():
            return path
    return None


def instance_for(address: str, conf: str) -> str | None:
    """Name der Instanz zu einer Adresse, ohne Adresse die erste."""
    found = re.findall(r'^bst\.instance\.([^.=]+)\.status\.adb_port="(\d+)"', conf, re.M)
    if not address:
        return found[0][0] if found else None
    port = address.rpartition(":")[2]
    return next((name for name, p in found if p == port), None)


class BlueStacks:
    def __init__(self, config: dict, sleep: Callable[[float], None] = time.sleep, clock=time.monotonic) -> None:
        self.config = config
        self.sleep = sleep
        self.clock = clock
        self.process: subprocess.Popen | None = None

    def connect(self) -> Device:
        """Verbindet sich. Startet BlueStacks, wenn es noch nicht läuft."""
        try:
            return Device.connect(self.config)
        except SetupError:
            raise
        except DeviceError as error:
            player = find_player()
            if player is None:
                raise
            log.info("BlueStacks antwortet nicht (%s). Starte es ...", str(error).splitlines()[0])
        self._start(player)
        end = self.clock() + BOOT_SECONDS
        while True:
            self.sleep(10)
            try:
                return Device.connect(self.config)
            except SetupError:
                raise
            except DeviceError:
                if self.clock() >= end:
                    raise

    def _start(self, player: Path) -> None:
        command = [str(player)]
        if name := instance_for(self.config["adresse"], bluestacks_conf()):
            command += ["--instance", name]
        try:
            process = subprocess.Popen(command)
        except OSError as error:
            raise DeviceError(f"BlueStacks ließ sich nicht starten ({error})") from error
        # Lief es schon, beendet sich der zweite Aufruf gleich wieder.
        self.sleep(10)
        if process.poll() is None:
            self.process = process

    def close(self) -> None:
        """Beendet nur das BlueStacks, das der Bot selbst gestartet hat."""
        if self.process is None or self.process.poll() is not None:
            return
        log.info("Beende BlueStacks.")
        self.process.terminate()
        self.process = None
