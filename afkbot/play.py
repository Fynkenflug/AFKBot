"""Allein spielen: Der Bot geht immer wieder denselben Ablauf durch (Wunsch von MarmeladenSoos).

1. Alle Belohnungen abholen, mit zehn Einladungen beschwören, einmal leveln und ausrüsten.
2. Story, bis sie nicht mehr weitergeht.
3. AFK Stages, offene Türme, dann die kostenlosen Versuche in Arena und Dream Realm.
4. Haupthelden leveln und bessere Ausrüstung anlegen, danach wieder von vorn mit der Story.

Einen verlorenen Kampf versucht er erst wieder, wenn die Helden stärker geworden sind. Geht gar
nichts mehr, macht er eine Pause, holt neue Belohnungen und probiert es noch einmal. Er hört erst
auf, wenn man das Fenster schließt oder das eingestellte Zeitlimit erreicht ist.

Braucht er Hilfe, meldet er sich sofort über notify, zum Beispiel bei Discord. Aufstiege, Käufe und
Diamanten sind nicht dabei.
"""

from __future__ import annotations

import copy
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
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
EQUIPPED = r"Ausrüstung bei (\d+) Klassen"
FLOORS = r"(\d+) Stockwerke geschafft"
NEEDS_STAGE = re.compile(r"fehlt AFK Stage (\d+), geschafft ist (\d+)")
FIRST = ("belohnungen", "geschenke", "post", "freunde", "quests", "beschwoeren")
AGAIN = ("belohnungen", "geschenke", "beschwoeren")  # sammelt sich auch im Lauf des Tages an
FIGHTS = (
    ("stages", STAGES, "die Story gerade nicht weitergeht"),
    ("tuerme", FLOORS, "es dort Hero Essence und Einladungen gibt"),
)
FREE = ("arena", "dream_realm")  # wenige kostenlose Versuche am Tag
MAX_SAME_QUEST = 3  # so viele Runden ohne neue Quest gelten noch als Fortschritt
MAX_FAILS = 2  # so oft am Tag darf eine Aufgabe scheitern, dann lässt er sie bis morgen aus
MAX_OFFLINE = 2  # so oft hintereinander darf das Spiel nicht erreichbar sein
COLLECT_AGAIN = 2 * 3600  # so oft holt er in einem langen Lauf die AFK-Belohnungen ab
REPORT_EVERY = 3 * 3600
PAUSE, SHORT_PAUSE = 3600, 300
SHOWN_STEPS = 300  # so viele Schritte stehen höchstens im Spielbericht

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

    @property
    def needs_help(self) -> bool:
        """Fehlende AFK Stages holt er selbst, und auf ein Gebiet mit Wartezeit kann er warten."""
        return bool(self.problem) and WAITING not in self.problem and not NEEDS_STAGE.search(self.problem)

    def count(self, pattern: str) -> int:
        """Eine Zahl aus den Meldungen, zum Beispiel wie viele Schritte die Story weiterging."""
        found = re.search(pattern, "\n".join(self.result.notes))
        return int(found[1]) if found else 0

    def total(self, pattern: str) -> int:
        """Wie count, zählt aber alle Zeilen zusammen. Jeder Turm hat zum Beispiel eine eigene."""
        return sum(int(n) for note in self.result.notes for n in re.findall(pattern, note))


@dataclass
class Game:
    connect: Callable[[], Bot]
    max_seconds: float
    clock: Callable[[], float] = time.monotonic
    scan_due: bool = False  # der letzte helden_scan ist zu alt oder fehlt
    notify: Notify = silent
    told: set = field(default_factory=set)
    steps: list[Step] = field(default_factory=list)
    end_reason: str = "läuft noch"
    today: Callable[[], date] = field(default_factory=lambda: game_day)
    closed_until: float = float("-inf")  # so lange ist das nächste Gebiet der Story noch zu
    quest: tuple = ()
    same_quest: int = 0
    going_well: bool = False
    sleep: Callable[[float], None] = time.sleep
    save: Callable[[], None] = lambda: None  # schreibt den Spielbericht nach jedem Schritt
    strength: int = 0  # steigt mit jedem Level, jeder Ausrüstung und jedem neuen Helden
    lost_with: dict = field(default_factory=dict)  # Aufgabe -> Stärke, mit der nichts mehr ging
    fails: Counter = field(default_factory=Counter)
    free_done: set = field(default_factory=set)
    offline: int = 0
    stage_missing: int = 0  # so viele AFK Stages braucht die Story noch
    loot: bool = True  # seit dem letzten Leveln kam neues Material dazu
    active: bool = False  # seit dem letzten Abholen der Quests ist etwas passiert

    def __post_init__(self) -> None:
        self.start = self.reported = self.collected = self.clock()
        self.day = self.today()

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
        self.offline = self.offline + 1 if run.aborted else 0
        if step.grade == "FEHLER" and not run.aborted:
            self.fails[name] += 1
        self._tell(step)
        self.save()
        return step

    def _may(self, name: str) -> bool:
        """Lohnt sich die Aufgabe gerade? Nicht nach zwei Fehlern am Tag oder ohne stärkere Helden."""
        if self.left() <= 0 or self.offline >= MAX_OFFLINE or self.fails[name] >= MAX_FAILS:
            return False
        return self.lost_with.get(name) != self.strength

    def _tell(self, step: Step) -> None:
        """Meldet ein Problem sofort, dasselbe aber nur einmal je Lauf."""
        if not step.needs_help:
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
        self._daily("das jeden Tag bereitliegt")
        while self.left() > 0:
            self._in_between()
            if not self._round() and not self._last_try():
                self._pause()
        self.end_reason = "Zeit ist um"

    def _daily(self, why: str) -> None:
        """Alles, was mit jedem neuen Tag im Spiel wiederkommt."""
        self.day = self.today()
        self.fails.clear()
        self.free_done.clear()
        self.lost_with.clear()
        self.stage_missing = 0  # einmal am Tag nachsehen, falls er sich verzählt hat
        self._collect(FIRST, why)

    def _collect(self, names: tuple[str, ...], why: str) -> None:
        """Holt ab, was bereitliegt, beschwört und macht die Helden damit stärker."""
        self.collected = self.clock()
        summoned = 0
        for name in names:
            if self._may(name) and (step := self.do(name, why)):
                summoned += step.count(SUMMONS)
        # Das Team nach dem Guide kennt nur Helden aus dem Scan.
        if summoned:
            self.strength += 1
            self.do("helden_scan", "nach dem Beschwören neue Helden da sein können")
        elif self.scan_due:
            self.do("helden_scan", "die Heldenliste fürs Team fehlt oder alt ist")
        self.scan_due = False
        self.loot = True
        self._strengthen("neues Material da sein kann")

    def _strengthen(self, why: str) -> int:
        """Levelt und rüstet aus, wenn neues Material da ist. Gibt zurück, wie viel dazukam."""
        if not self.loot:
            return 0
        self.loot = False
        gained = 0
        for name, pattern in (("leveln", LEVELS), ("ausruestung", EQUIPPED)):
            if self._may(name) and (step := self.do(name, why)):
                gained += step.count(pattern)
        self.strength += gained
        return gained

    def _in_between(self) -> None:
        """In einem langen Lauf: neuer Tag, neue AFK-Belohnungen und ab und zu ein Zwischenstand."""
        if self.today() != self.day:
            self._daily("im Spiel ein neuer Tag begonnen hat")
        elif self.clock() - self.collected >= COLLECT_AGAIN:
            self._collect(AGAIN, "sich wieder etwas angesammelt hat")
        if self.clock() - self.reported >= REPORT_EVERY:
            self.reported = self.clock()
            hours = (self.clock() - self.start) / 3600
            self.notify("\n".join([f"**Zwischenstand nach {hours:.0f} Stunden**", *totals(self)]), [])

    def _round(self) -> bool:
        """Einmal Story, Stages, Türme, Arena und Dream Realm, dann leveln. True: Es ging etwas voran."""
        progress = self._play_story()
        for name, pattern, why in FIGHTS:
            if self._may(name) and (step := self.do(name, why)):
                won = step.total(pattern)
                self._fought(name, won)
                progress = progress or won > 0
            # Haben die Stages das nächste Gebiet geöffnet, geht es sofort mit der Story weiter.
            progress = self._play_story() or progress
        for name in FREE:
            if (
                name not in self.free_done
                and self._may(name)
                and (step := self.do(name, "es dort jeden Tag kostenlose Versuche gibt"))
            ):
                self.active = self.loot = True
                if step.grade != "FEHLER":
                    self.free_done.add(name)
        if self._strengthen("stärkere Helden überall weiter kommen"):
            progress = True
        if (self.active or progress) and self._may("quests"):
            self.active = False
            self.do("quests", "jetzt Quests fertig sein können")
        return progress

    def _fought(self, name: str, won: int) -> None:
        """Nach einer Niederlage ohne Sieg lohnt sich der nächste Versuch erst mit stärkeren Helden."""
        self.active = True
        if won:
            self.loot = True
        else:
            self.lost_with[name] = self.strength
        if name.startswith("stages") and self.stage_missing:
            self.stage_missing = max(0, self.stage_missing - won)
            if not self.stage_missing:
                # Am 26.12.2026 blieb die Story liegen, obwohl 36 Stages gewonnen waren.
                self.lost_with.pop("story", None)

    def _play_story(self) -> bool:
        """Spielt die Story, bis sie nicht mehr weitergeht."""
        progress = False
        why = "sie als Erstes dran ist"
        while self._may("story") and not self.stage_missing and self.closed_until <= self.clock():
            steps = self._story(why)
            progress = progress or steps > 0
            if not (steps and self.going_well):
                self.lost_with["story"] = self.strength
                break
            why = "die Story gut vorangeht"
            self._in_between()
        return progress

    def _story(self, why: str) -> int:
        """Ein Stück Story. Gibt die geschafften Schritte zurück, 0 heißt: Hier geht es nicht weiter."""
        self.going_well = False
        story = self.do("story", why)
        if story is None:
            return 0
        self.active = True
        if WAITING in story.problem:
            self.closed_until = self.clock() + wait_seconds(story.problem)
        if needed := NEEDS_STAGE.search(story.problem):
            self.stage_missing = int(needed[1]) - int(needed[2])
            self.lost_with["stages"] = self.strength  # die hat er dafür gerade schon versucht
        steps = story.count(STORY_STEPS)
        self.loot = self.loot or steps > 0 or story.total(STAGES) > 0
        # Antippen allein ist kein Fortschritt: Bleibt die Quest dieselbe, läuft er vielleicht im Kreis.
        stand = quest_key(tuple(n for n in story.result.notes if n.startswith("Stand: ")))
        self.same_quest = self.same_quest + 1 if stand[0] and stand == self.quest else 0
        self.quest = stand
        if self.same_quest >= MAX_SAME_QUEST:
            log.info("Seit %d Runden dieselbe Quest, das zählt nicht mehr als Fortschritt.", self.same_quest)
            return 0
        self.going_well = story.grade == "OK"
        return steps if self.going_well else 0

    def _last_try(self) -> bool:
        """Vor der Pause: AFK Stages mit empfohlenen Aufstellungen. True: Es geht weiter."""
        name = "stages_empfohlen"
        if not self._may(name) or not (step := self.do(name, "mit dem eigenen Team nichts mehr geht")):
            return False
        won = step.count(STAGES)
        self._fought(name, won)
        return won > 0

    def _pause(self) -> None:
        """Wartet, bis es wieder etwas zu tun gibt, und fängt dann mit neuen Belohnungen an."""
        offline = self.offline >= MAX_OFFLINE
        seconds = min(SHORT_PAUSE if offline else PAUSE, max(self.left(), 0))
        what = "Das Spiel ist nicht erreichbar" if offline else "Gerade geht nichts mehr weiter"
        log.info("%s, mache %.0f Minuten Pause.", what, seconds / 60)
        if (what, self.day) not in self.told:
            self.told.add((what, self.day))
            text = f"**{what}.** Ich mache {seconds / 60:.0f} Minuten Pause und versuche es dann wieder."
            self.notify("\n".join([text, *totals(self)]), [])
        end = self.clock() + seconds
        while (rest := end - self.clock()) > 0 and self.today() == self.day:
            self.sleep(min(rest, 60))
        self.offline = 0
        self.lost_with.pop("story", None)  # vielleicht war es nur ein unglücklicher Moment
        if self.left() > 0 and not offline and self.today() == self.day:
            self._collect(AGAIN, "sich in der Pause etwas angesammelt hat")


def wait_seconds(text: str) -> float:
    """Aus "öffnet erst in 8h 31m" werden Sekunden. Ist die Zeit nicht lesbar, wartet er eine Stunde."""
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    found = re.findall(r"(\d+)\s*([dhms])\b", text.partition(WAITING)[2])
    return sum(int(n) * units[unit] for n, unit in found) or 3600


def game_day() -> date:
    """Der Tag im Spiel. Er wechselt um 0 Uhr UTC, bei uns um 1 Uhr, im Sommer um 2 Uhr."""
    return datetime.now(UTC).date()


def totals(game: Game) -> list[str]:
    def total(pattern: str) -> int:
        return sum(s.total(pattern) for s in game.steps)

    return [
        f"Story: {total(STORY_STEPS)} Schritte",
        f"Kämpfe in der Story: {total(STORY_FIGHTS)}",
        f"AFK Stages: {total(STAGES)}",
        f"Türme: {total(FLOORS)} Stockwerke",
        f"Level der Haupthelden: {total(LEVELS)}",
        f"Ausrüstung verbessert: {total(EQUIPPED)} Klassen",
        f"Beschworen: {total(SUMMONS)} Mal",
    ]


def report(game: Game) -> str:
    """Das Zeugnis: was allein klappte und wo der Bot Hilfe gebraucht hätte."""
    tried = [s for s in game.steps if s.grade != "GESPERRT"]
    good = sum(s.grade == "OK" for s in tried)

    lines = [
        f"Spielbericht vom {datetime.now():%d.%m.%Y %H:%M}",
        f"{(game.clock() - game.start) / 60:.0f} Minuten allein gespielt",
        f"{good} von {len(tried)} Aufgaben ohne Hilfe geschafft",
        *totals(game),
        f"Aufgehört, weil: {game.end_reason}",
        "",
        "Ablauf:",
    ]
    if len(game.steps) > SHOWN_STEPS:
        lines.append(f"(nur die letzten {SHOWN_STEPS} von {len(game.steps)} Schritten)")
    for step in game.steps[-SHOWN_STEPS:]:
        lines.append(
            f"[{step.grade}] {TASKS[step.result.name][0]} ({step.minutes:.0f} Min.), weil {step.why}"
        )
        lines += [f"    {text}" for text in filter(None, [step.result.error, *step.result.notes])]
    problems = [s.problem for s in game.steps if s.needs_help]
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
    config["story"]["stages_freispielen"] = True  # fehlende AFK Stages gewinnt er gleich dafür
    config["helden"]["max_levelschritte"] = max(config["helden"]["max_levelschritte"], 150)
    config["kampf"]["max_minuten"] = min(config["kampf"]["max_minuten"], 30)
    return config


def run(
    connect: Callable[[], Bot],
    root: Path,
    max_minutes: float,
    clock=time.monotonic,
    scan_days: int = 7,
    notify: Notify = silent,
    today: Callable[[], date] = game_day,
    sleep: Callable[[float], None] = time.sleep,
) -> Path:
    """max_minutes 0: Er spielt, bis man das Fenster schließt."""
    path = root / FILE
    game = Game(
        connect,
        max_minutes * 60 or float("inf"),
        clock,
        scan_due=not roster.is_fresh(root, scan_days),
        notify=notify,
        today=today,
        sleep=sleep,
    )

    def save() -> None:
        # Beim Schließen des Fensters bleibt keine Zeit mehr zum Schreiben, deshalb nach jedem Schritt.
        try:
            path.write_text(report(game), encoding="utf-8")
        except OSError as error:
            log.warning("Der Spielbericht ließ sich nicht schreiben: %s", error)

    game.save = save
    try:
        game.play()
    except KeyboardInterrupt:
        game.end_reason = "von Hand abgebrochen"
        raise
    finally:
        save()
        log.info("%s", report(game))
    notify(summary(report(game)), [])
    return path
