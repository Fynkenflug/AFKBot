"""Allein spielen: Der Bot entscheidet nach jedem Schritt selbst, was als Nächstes dran ist.

Erst holt er ab, was bereitliegt, auch alle Geschenke in der Hauptansicht. Dann kämpft er in den
offenen Türmen, denn dort gibt es Hero Essence, und levelt die Helden. Das verbraucht Gold und
Erfahrung. Danach spielt er die Story. Kommt er dort nicht weiter, versucht er die AFK Stages und
danach die Story noch einmal. Bringt beides nichts mehr, hört er auf und schreibt ein Zeugnis.
Ausrüsten ist nicht dabei und die Arena erst, wenn sie im Spiel getestet ist.

Braucht er Hilfe, meldet er sich sofort über notify, zum Beispiel bei Discord.
"""

from __future__ import annotations

import copy
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .bot import Bot
from .runner import Result, Run, run_with_reconnect
from .tasks import TASKS, roster
from .tasks.story import CALL_FOR_HELP, WAITING, quest_key

log = logging.getLogger("afkbot")

FILE = "spielbericht.txt"
STORY_STEPS = r"Story: (\d+) Schritte"
STORY_FIGHTS = r"(\d+) Kämpfe"
SUMMONS = r"(\d+) Mal mit Einladungen beschworen"
LEVELS = r"(\d+) Levelschritte"
STAGES = r"(\d+) Stages geschafft"
FIRST = ("belohnungen", "geschenke", "post", "freunde", "beschwoeren")
LAST = ("quests",)
FLOORS = r"(\d+) Stockwerke geschafft"
MAX_ROUNDS = 5

Notify = Callable[[str, list[Path]], None]  # Text und Bilder


def silent(_text: str, _files: list[Path]) -> None:
    """Ohne Discord bleibt alles im Spielbericht."""


@dataclass
class Step:
    result: Result
    minutes: float
    why: str

    @property
    def stuck(self) -> bool:
        return any(CALL_FOR_HELP in note for note in self.result.notes)

    @property
    def grade(self) -> str:
        if not self.result.ok:
            return "FEHLER"
        if self.result.skipped:
            return "GESPERRT"
        return "HÄNGT" if self.stuck else "OK"

    @property
    def problem(self) -> str:
        """Wobei er Hilfe braucht, sonst nichts."""
        if self.grade not in ("FEHLER", "HÄNGT"):
            return ""
        return self.result.error or self.result.notes[-1]

    def count(self, pattern: str) -> int:
        """Eine Zahl aus den Meldungen, zum Beispiel wie viele Schritte die Story weiterging."""
        found = re.search(pattern, "\n".join(self.result.notes))
        return int(found[1]) if found else 0


@dataclass
class Game:
    connect: Callable[[], Bot]
    max_seconds: float
    clock: Callable[[], float] = time.monotonic
    scan_due: bool = False  # der letzte helden_scan ist zu alt oder fehlt
    notify: Notify = silent
    told: set = field(default_factory=set)
    steps: list[Step] = field(default_factory=list)
    end_reason: str = "Test abgebrochen"

    def __post_init__(self) -> None:
        self.start = self.clock()

    def left(self) -> float:
        return self.max_seconds - (self.clock() - self.start)

    def do(self, name: str, why: str) -> Step | None:
        """Führt eine Aufgabe aus. Jede beginnt in der Hauptansicht, notfalls startet das Spiel neu."""
        if self.left() <= 0:
            return None
        log.info("Entscheidung: %s, weil %s", TASKS[name][0], why)
        begin = self.clock()
        run = Run([name])
        run_with_reconnect(run, self.connect, self.left(), clock=self.clock)
        result = run.results.get(name) or Result(name, False, error=run.aborted or "nicht gestartet")
        step = Step(result, (self.clock() - begin) / 60, why)
        self.steps.append(step)
        self._tell(step)
        return step

    def _tell(self, step: Step) -> None:
        """Meldet ein Problem sofort, dasselbe aber nur einmal je Lauf."""
        if not step.problem:
            return
        where = next((n for n in step.result.notes if n.startswith("Stand: ")), "")
        key = (step.result.name, step.problem, quest_key((where,)))
        if key in self.told:
            return
        self.told.add(key)
        lines = [f"**AFKBot braucht Hilfe:** {TASKS[step.result.name][0]}", step.problem, where]
        lines.append("Er versucht inzwischen etwas anderes.")
        picture = step.result.picture
        self.notify("\n".join(filter(None, lines)), [picture] if picture else [])

    def play(self) -> None:
        for name in FIRST:
            self.do(name, "das jeden Tag bereitliegt")
        # Das Team nach dem Guide kennt nur Helden aus dem Scan.
        if any(step.count(SUMMONS) for step in self.steps):
            self.do("helden_scan", "nach dem Beschwören neue Helden da sein können")
        elif self.scan_due:
            self.do("helden_scan", "die Heldenliste fürs Team fehlt oder alt ist")
        self.do("tuerme", "es dort Hero Essence zum Leveln und Einladungen gibt")
        self.end_reason = self._story_and_stages()
        for name in LAST:
            self.do(name, "jetzt Quests fertig sein können")

    def _story_and_stages(self) -> str:
        self.do("leveln", "stärkere Helden weiter kommen")
        why = "die Helden jetzt gelevelt sind"
        waiting = False  # das nächste Gebiet öffnet erst in ein paar Stunden
        for _ in range(MAX_ROUNDS):
            steps = 0
            if not waiting:
                story = self.do("story", why)
                if story is None:
                    return "Zeit ist um"
                steps = story.count(STORY_STEPS)
                if story.grade == "OK" and steps:
                    why = "die Story gut vorangeht"
                    continue
                waiting = WAITING in story.problem
            stages = self.do("stages", "die Story gerade nicht weitergeht")
            if stages is None:
                return "Zeit ist um"
            levels = self.do("leveln", "es für die Kämpfe nicht gereicht hat")
            if levels is None:
                return "Zeit ist um"
            if not steps and not stages.count(STAGES) and not levels.count(LEVELS):
                return "Story, AFK Stages und Leveln gehen alle nicht weiter"
            why = "Stages und Leveln vielleicht geholfen haben"
        return "genug Runden gespielt"


def report(game: Game) -> str:
    """Das Zeugnis: was allein klappte und wo der Bot Hilfe gebraucht hätte."""
    tried = [s for s in game.steps if s.grade != "GESPERRT"]
    good = sum(s.grade == "OK" for s in tried)

    def total(pattern: str) -> int:
        return sum(s.count(pattern) for s in game.steps)

    # Für jeden Turm steht eine eigene Zeile in den Meldungen.
    floors = sum(int(n) for s in game.steps for note in s.result.notes for n in re.findall(FLOORS, note))
    lines = [
        f"Spielbericht vom {datetime.now():%d.%m.%Y %H:%M}",
        f"{(game.clock() - game.start) / 60:.0f} Minuten allein gespielt",
        f"{good} von {len(tried)} Aufgaben ohne Hilfe geschafft",
        f"Story: {total(STORY_STEPS)} Schritte",
        f"Kämpfe in der Story: {total(STORY_FIGHTS)}",
        f"AFK Stages: {total(STAGES)}",
        f"Türme: {floors} Stockwerke",
        f"Level der Haupthelden: {total(LEVELS)}",
        f"Aufgehört, weil: {game.end_reason}",
        "",
        "Ablauf:",
    ]
    for step in game.steps:
        lines.append(
            f"[{step.grade}] {TASKS[step.result.name][0]} ({step.minutes:.0f} Min.), weil {step.why}"
        )
        lines += [f"    {text}" for text in filter(None, [step.result.error, *step.result.notes])]
    problems = [s.problem for s in game.steps if s.problem]
    lines += ["", "Hier brauchte er Hilfe:"]
    lines += [f"- {text}" for text in dict.fromkeys(problems)] or ["- nirgends"]
    return "\n".join(lines) + "\n"


def summary(text: str) -> str:
    """Kurzer Bericht fürs Handy, ohne den Ablauf."""
    head, _, rest = text.partition("\n\nAblauf:")
    needed = rest[rest.index("Hier brauchte er Hilfe:") :]
    return f"**AFKBot ist fertig**\n{head}\n\n{needed}"


def settings(config: dict) -> dict:
    """Eigene Einstellungen, aber mit kürzeren Kämpfen und ohne fremde Aufstellungen zu kopieren."""
    config = copy.deepcopy(config)
    config["kampf"].update(auto_battle=True, bei_niederlage_aufhoeren=True)
    config["helden"]["max_levelschritte"] = max(config["helden"]["max_levelschritte"], 150)
    config["kampf"]["max_minuten"] = min(config["kampf"]["max_minuten"], 15)
    return config


def run(
    connect: Callable[[], Bot],
    root: Path,
    max_minutes: float,
    clock=time.monotonic,
    scan_days: int = 7,
    notify: Notify = silent,
) -> Path:
    game = Game(
        connect, max_minutes * 60, clock, scan_due=not roster.is_fresh(root, scan_days), notify=notify
    )
    by_hand = False
    path = root / FILE
    try:
        game.play()
    except KeyboardInterrupt:
        by_hand = True
        raise
    finally:  # auch nach Strg+C soll das Zeugnis geschrieben werden
        text = report(game)
        path.write_text(text, encoding="utf-8")
        log.info("%s", text)
        if not by_hand:  # wer selbst abbricht, sitzt davor
            notify(summary(text), [])
    return path
