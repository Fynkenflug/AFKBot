"""Führt Aufgaben aus, wiederholt Fehlgeschlagenes und merkt sich das Ergebnis."""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import memory
from .bot import Bot, Effort
from .errors import BotError, DeviceError, NotAvailable, SetupError
from .tasks import TASKS, graphics

log = logging.getLogger("afkbot")

# So viele Aufgaben dürfen hintereinander scheitern, bevor der Lauf endet.
MAX_FAILURES_IN_ROW = 4
MAX_RECONNECTS = 2
LOCK_PORT = 47653


@dataclass
class Result:
    name: str
    ok: bool
    notes: list[str] = field(default_factory=list)
    error: str = ""
    picture: Path | None = None
    attempts: int = 1
    skipped: bool = False  # im Spiel noch nicht freigeschaltet


@dataclass
class Run:
    """Ein kompletter Lauf. Übersteht Verbindungsabbrüche und Fehler einzelner Aufgaben."""

    names: list[str]
    results: dict[str, Result] = field(default_factory=dict)
    aborted: str = ""

    def failed(self) -> list[str]:
        return [n for n in self.names if n in self.results and not self.results[n].ok]

    def open(self) -> list[str]:
        return [n for n in self.names if n not in self.results]

    def execute(self, bot: Bot, retry: bool = True, deadline: float = float("inf")) -> None:
        self._pass(bot, self.open(), deadline)
        if retry and not self.aborted:
            again = [n for n in self.failed() if self.results[n].attempts == 1]
            if again:
                log.info("Zweiter Versuch für: %s", ", ".join(again))
                self._pass(bot, again, deadline)
        if bot.stay:
            return
        try:
            bot.goto_overview()
        except BotError as error:
            log.warning("%s", error)

    def _pass(self, bot: Bot, names: list[str], deadline: float) -> None:
        in_row = 0
        for name in names:
            if bot.clock() >= deadline:
                self.aborted = "Zeitlimit erreicht"
            elif in_row >= MAX_FAILURES_IN_ROW:
                self.aborted = f"{in_row} Aufgaben hintereinander gescheitert"
            if self.aborted:
                log.warning("Lauf beendet: %s", self.aborted)
                return
            in_row = 0 if self._one(bot, name) else in_row + 1

    def _one(self, bot: Bot, name: str) -> bool:
        attempts = self.results[name].attempts + 1 if name in self.results else 1
        log.info("== %s ==", TASKS[name][0])
        bot.notes.clear()
        bot.effort, begin = Effort(), bot.clock()
        bot.stay = False
        bot.picture = None
        error, picture = "", None
        try:
            TASKS[name][1](bot)
        except DeviceError:
            raise
        except KeyboardInterrupt:
            self.results[name] = Result(name, True, list(bot.notes), attempts=attempts)
            raise
        except NotAvailable as problem:
            log.info("Übersprungen: %s", problem)
            self.results[name] = Result(name, True, [str(problem)], attempts=attempts, skipped=True)
            return True
        except BotError as problem:
            error = str(problem)
        except Exception as problem:  # ein Programmfehler soll nicht den ganzen Lauf beenden
            log.exception("Programmfehler in %s", name)
            error = f"Programmfehler: {problem}"
        if error:
            log.error("%s: %s", name, error)
            picture = bot.save_debug(f"fehler_{name}")
        if not error:
            bot.done.add(name)
            memory.remember(bot.data_dir, name, bot.notes)
        log.info("Dauer %.0f s: %s", bot.clock() - begin, bot.effort)
        self.results[name] = Result(name, not error, list(bot.notes), error, picture or bot.picture, attempts)
        return not error


def run_with_reconnect(
    run: Run,
    connect: Callable[[], Bot],
    max_seconds: float = float("inf"),
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Verbindet sich nach einem Abbruch neu und macht bei der offenen Aufgabe weiter."""
    deadline = clock() + max_seconds
    for attempt in range(MAX_RECONNECTS + 1):
        bot = None
        try:
            bot = connect()
            bot.launch()
            bot.goto_overview()
            graphics.once(bot)
            bot.done.update(n for n, r in run.results.items() if r.ok and not r.skipped)
            run.execute(bot, deadline=deadline)
            return
        except SetupError as error:
            run.aborted = str(error)
        except BotError as error:
            run.aborted = f"Das Spiel startet nicht richtig: {error}"
            if bot is not None:
                _picture(run, bot)
        except DeviceError as error:
            log.error("Verbindung verloren: %s", error)
            if attempt < MAX_RECONNECTS and clock() < deadline:
                sleep(30)
                continue
            run.aborted = f"Verbindung zu BlueStacks: {error}"
        log.error("Lauf beendet: %s", run.aborted)
        return


def _picture(run: Run, bot: Bot) -> None:
    try:
        picture = bot.save_debug("spielstart")
    except DeviceError:
        return
    run.results["spielstart"] = Result("spielstart", False, error=run.aborted, picture=picture)


@contextmanager
def single_instance(port: int = LOCK_PORT, wait: float = 0, sleep: Callable[[float], None] = time.sleep):
    """Verhindert zwei Läufe gleichzeitig. Wartet höchstens wait Sekunden auf einen laufenden.

    Windows gibt die Sperre auch nach einem Absturz frei.
    """
    while (lock := _try_lock(port)) is None:
        if wait <= 0:
            raise SetupError(
                "Der Bot läuft bereits in einem anderen Fenster. "
                "Dort mit Strg+C beenden oder warten, bis er fertig ist."
            )
        log.info("Der Bot läuft bereits, warte auf das Ende.")
        sleep(30)
        wait -= 30
    try:
        yield
    finally:
        lock.close()


def _try_lock(port: int) -> socket.socket | None:
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        lock.bind(("127.0.0.1", port))
    except OSError:
        lock.close()
        return None
    return lock
