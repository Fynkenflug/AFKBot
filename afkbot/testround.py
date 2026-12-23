"""Führt einen Menschen durch die offenen Tests und schreibt einen Bericht.

Der Bericht ist zum Weitergeben gedacht. Deshalb werden Spielernamen, lange
Nummern und der Windows-Benutzername ersetzt, bevor etwas gespeichert wird.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from .bot import Bot
from .errors import BotError, NotAvailable
from .guide import store
from .tasks import TASKS
from .tasks.open_quests import read_all
from .tasks.stages import ready
from .vision import Screen, normalize

log = logging.getLogger("afkbot")

FILE = "testbericht.txt"
OLD_FILE = "testbericht-alt.txt"
Ask = Callable[[str], str]
Say = Callable[[str], None]


class Cleaner:
    """Ersetzt alles, was auf eine Person schließen lässt."""

    def __init__(self, names: list[str]) -> None:
        self.names = [n for n in names if len(normalize(n)) >= 3 or not n.isascii()]
        self.user = os.environ.get("USERNAME", "")

    def __call__(self, text: str) -> str:
        text = re.sub(r"([A-Za-z]:[\\/]+Users[\\/]+)[^\\/\r\n]+", r"\1X", text, flags=re.I)
        if len(self.user) >= 3:
            text = re.sub(re.escape(self.user), "X", text, flags=re.I)
        for name in self.names:
            text = re.sub(re.escape(name), "SPIELER", text, flags=re.I)
        text = re.sub(r"\d{8,}", "NUMMER", text)  # Spieler-ID
        return " ".join(self._word(word) for word in text.split(" "))

    def _word(self, word: str) -> str:
        """Die Texterkennung verliest sich bei Namen leicht, also auch Ähnliches ersetzen."""
        plain = normalize(word)
        for name in map(normalize, self.names):
            if len(name) >= 4 and SequenceMatcher(None, plain, name).ratio() >= 0.75:
                return "SPIELER"
        return word


@dataclass
class Context:
    bot: Bot
    ask: Ask
    say: Say
    clean: Cleaner
    lines: list[str] = field(default_factory=list)

    def write(self, text: str) -> None:
        self.lines += [self.clean(line) for line in text.splitlines() or [""]]


@dataclass(frozen=True)
class Step:
    title: str
    instruction: str
    action: Callable[[Context], None]


def shown(screen: Screen) -> str:
    """Name des Bildschirms, wenn er leicht mit einem anderen verwechselt wird, sonst leer."""
    if screen.menu_open():
        return "Menü"
    if screen.is_overview():
        return "Hauptansicht"
    if screen.has_bar():
        return "Battle Modes"
    return "Aufstellung" if ready(screen) else ""


def read_screen(ctx: Context, expected: str = "") -> None:
    """Schreibt alle erkannten Texte mit Position auf. Tippt nichts an."""
    while True:
        screen = ctx.bot.look()
        ctx.say("Gelesen: " + (", ".join(ln.text for ln in screen.lines[:12]) or "nichts"))
        name = shown(screen)
        if name and name != expected:
            ctx.say(f"Achtung, das sieht nach '{name}' aus. Öffne bitte den richtigen Bildschirm.")
            if ctx.ask("Enter = noch einmal lesen, b = trotzdem behalten: ").strip().lower() != "b":
                continue
            ctx.write(f"(sah aus wie: {name})")
            break
        if ctx.ask("Ist das der richtige Bildschirm? Enter = ja, n = noch einmal lesen: ").lower() != "n":
            break
    ctx.write(_texts(screen))


def read_formation(ctx: Context) -> None:
    read_screen(ctx, expected="Aufstellung")


def _texts(screen: Screen) -> str:
    rows = [f"{ln.x:5} {ln.y:5}  {ln.text}" for ln in screen.lines]
    rows += [f"{ln.x:5} {ln.y:5}  {ln.text}  (unsicher)" for ln in screen.faint]
    return "\n".join(rows) or "(kein Text erkannt)"


def question(text: str) -> Callable[[Context], None]:
    def action(ctx: Context) -> None:
        ctx.write(f"Frage: {text}")
        ctx.write("Antwort: " + (ctx.ask(f"{text} ").strip() or "(keine)"))

    return action


def both(*actions: Callable[[Context], None]) -> Callable[[Context], None]:
    def action(ctx: Context) -> None:
        for single in actions:
            single(ctx)

    return action


class _Collector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def run_task(name: str) -> Callable[[Context], bool]:
    """Führt eine Aufgabe aus und schreibt alle Meldungen mit. Liefert, ob sie geklappt hat."""

    def action(ctx: Context) -> bool:
        collector = _Collector()
        log.addHandler(collector)
        done = False
        try:
            TASKS[name][1](ctx.bot)
            done = True
            result = "ohne Fehler"
        except NotAvailable as problem:
            result = f"übersprungen: {problem}"
        except BotError as problem:
            ctx.bot.save_debug(f"testrunde_{name}")
            result = f"FEHLER: {problem}"
        finally:
            log.removeHandler(collector)
        ctx.write("\n".join(collector.messages))
        ctx.write(f"Ergebnis: {result}")
        ctx.say(f"Ergebnis: {result}")
        return done

    return action


def read_quests(ctx: Context) -> None:
    for quest in read_all(ctx.bot):
        kind = quest.task or ("keine Aufgabe" if quest.known else "UNBEKANNT")
        ctx.write(f"{quest.text} -> {kind}")
    ctx.bot.goto_overview()


def scan_twice(ctx: Context) -> None:
    if not run_task("helden_scan")(ctx):
        ctx.write("Zweiter Scan ausgelassen, weil der erste nicht geklappt hat.")
        ctx.bot.goto_overview()
        return
    first = {h["name"]: h["aufstieg"] for h in store.load_roster(ctx.bot.data_dir).get("helden", [])}
    ctx.bot.goto_overview()
    run_task("helden_scan")(ctx)
    second = {h["name"]: h["aufstieg"] for h in store.load_roster(ctx.bot.data_dir).get("helden", [])}
    ctx.bot.goto_overview()
    changed = [n for n in first.keys() | second.keys() if first.get(n) != second.get(n)]
    ctx.write("Unterschiede zwischen beiden Scans: " + (", ".join(sorted(changed)) or "keine"))
    question("Vergleiche die Liste oben mit dem Spiel. Welche Helden oder Aufstiege sind falsch?")(ctx)


STEPS = (
    Step("Sieg", "Gewinne von Hand einen Kampf bei den AFK Stages. Bleib auf dem Bildschirm danach.", read_screen),
    Step(
        "Nach dem Sieg",
        "Tippe jetzt selbst auf 'Battle' und warte zwei Sekunden.",
        both(read_formation, question("Kam die Aufstellung, oder hat der Kampf direkt begonnen?")),
    ),
    Step("Niederlage", "Verliere einen Kampf, zum Beispiel mit nur einem Helden. Bleib danach dort.", read_screen),
    Step(
        "Aufstellung",
        "Öffne die Aufstellung vor einem Kampf.",
        both(read_formation, question("Stellt man Helden durch Antippen oder durch Ziehen auf?")),
    ),
    Step(
        "Resonating Hall",
        "Öffne die Resonating Hall und bleib auf der Übersicht mit den Heldenbildern.",
        both(
            read_screen,
            question("Tippe den ersten Helden an und blättere mit dem Pfeil: Gleiche Reihenfolge wie die Bilder?"),
            question("Sehen die Bilder dort genauso aus wie in der Aufstellung?"),
        ),
    ),
    Step("Events", "Öffne unten rechts das Menü und dort 'Events', nicht den Reiter unter 'Battle Modes'.", read_screen),
    Step("Lucky Flip", "Öffne unter 'Quests' die Seite 'Lucky Flip'.", read_screen),
    Step("Growth Trials", "Öffne unter 'Quests' die Seite 'Growth Trials'.", read_screen),
    Step(
        "Sanduhr",
        "Öffne in der Hauptansicht 'AFK Progress', wo Truhe und Sanduhr zu sehen sind. Tippe die Sanduhr nicht an.",
        both(
            read_screen,
            question("Was steht unter oder neben der Sanduhr, und wo ist sie (links/rechts, Höhe der Truhe)?"),
        ),
    ),
    Step(
        "Sanduhr-Frage",
        "Tippe jetzt selbst auf die Sanduhr. Lies die Frage, aber bestätige sie nicht.",
        both(read_screen, question("Ist in der Frage ein Bild oder Symbol zu sehen? Danach bitte abbrechen.")),
    ),
    Step("Belohnungen", "Der Bot holt jetzt die AFK-Belohnungen ab. Schau zu.", run_task("belohnungen")),
    Step("Freunde", "Der Bot sendet und empfängt Freundschaftspunkte. Schau zu.", run_task("freunde")),
    Step("Tagesquests", "Der Bot liest die Liste der Tagesquests. Er startet und holt nichts.", read_quests),
    Step("Helden-Scan", "Der Bot blättert zweimal durch alle Helden. Das kann einige Minuten dauern.", scan_twice),
    Step(
        "Aufstiegsfenster",
        "Der Bot öffnet das Aufstiegsfenster eines Helden, liest es und geht zurück. Schau zu.",
        both(run_task("aufstieg_vorschau"), question("Hat er nur gelesen und nichts bestätigt?")),
    ),
)  # fmt: skip


def run(bot: Bot, ask: Ask | None = None, say: Say = print) -> Path:
    ask = ask or input
    path = bot.data_dir / FILE
    say("Testrunde: Ich führe dich durch die offenen Tests. Jeden Schritt kannst du überspringen.")
    names = ask("Spielername und Gildenname, mit Komma getrennt. Ich entferne sie aus dem Bericht: ")
    clean = Cleaner([n.strip() for n in names.split(",") if n.strip()])
    if path.is_file():
        path.replace(bot.data_dir / OLD_FILE)
    ctx = Context(bot, ask, say, clean)
    ctx.write(f"Testbericht vom {datetime.now():%d.%m.%Y %H:%M}")
    for number, step in enumerate(STEPS, 1):
        say(f"\n[{number}/{len(STEPS)}] {step.title}\n{step.instruction}")
        answer = ask("Enter = bereit, s = überspringen, q = beenden: ").strip().lower()
        if answer == "q":
            break
        ctx.write(f"\n== {step.title} ==")
        if answer == "s":
            ctx.write("(übersprungen)")
        else:
            try:
                step.action(ctx)
            except BotError as problem:
                ctx.write(f"FEHLER: {problem}")
                say(f"Das hat nicht geklappt: {problem}")
        # Nach jedem Schritt speichern, damit bei einem Abbruch nichts verloren geht.
        path.write_text("\n".join(ctx.lines) + "\n", encoding="utf-8")
    if not path.is_file():
        say("Beendet, es gibt nichts zu berichten.")
        return path
    say(f"\nFertig. Der Bericht steht in {FILE}.")
    say("Bitte einmal durchlesen, ob noch ein Name darin steht. Danach kann dein Claude ihn auswerten.")
    return path
