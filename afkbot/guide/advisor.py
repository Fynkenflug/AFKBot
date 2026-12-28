"""Bestimmt aus dem Investitionsplan genau einen nächsten Aufstieg.

Das ist ein Probelauf: Der Vorschlag wird nur angezeigt und in vorschlaege.csv
notiert, damit Menschen ihn mit dem Spiel vergleichen können. Ist etwas unklar,
gibt es keinen Vorschlag, sondern die Gründe dafür. Lieber keiner als ein falscher.
"""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from .. import invest
from .store import key

log = logging.getLogger("afkbot")

FILE = "vorschlaege.csv"
COLUMNS = ("Datum", "Held", "Stand", "Nächster Aufstieg", "Kopien", "Eicheln", "Grund", "Stimmt?")
MAX_SCAN_DAYS = 7
MAX_CHECK_DAYS = 3  # so alt darf der letzte erfolgreiche Abruf der Rangliste sein
MAX_RANKING_DAYS = 60  # und so alt ihr eigenes Datum
NEEDED_CONFIRMATIONS = 3  # so viele Vorschläge sollen Menschen geprüft haben
NO_ADVICE = "kein Vorschlag"
NEEDED_READINGS = 2  # so oft hintereinander muss der Scan denselben Aufstieg lesen


@dataclass(frozen=True)
class Advice:
    """Entweder ein Schritt oder die Gründe, warum es keinen gibt."""

    step: invest.Step | None = None
    phase: str = ""
    doubts: list[str] = field(default_factory=list)
    steps: list[invest.Step] = field(default_factory=list)  # alle empfohlenen, wichtigster zuerst

    def lines(self) -> list[str]:
        if self.step is None:
            return ["Probelauf: Der Bot würde gerade niemanden aufsteigen lassen."] + [
                f"  - {doubt}" for doubt in self.doubts
            ]
        s = self.step
        return [
            f"Probelauf: Der Bot würde als Nächstes {s.hero.name} aufsteigen lassen.",
            f"  {s.hero.ascension} -> {s.next_tier}, Kosten: {s.cost_text()}",
            f"  Ziel laut Guide: {s.goal} ({self.phase})",
            "  Ob genug Kopien da sind, sieht der Bot erst im Spiel (Aufgabe aufstieg).",
        ]


def advise(
    guide: dict,
    plan: list[invest.Entry],
    everyone: list[invest.Hero],
    roster: dict,
    own: list[invest.Hero],
    wanted_phase: str,
    now: datetime,
    goals: tuple[str, ...] = (),
) -> Advice:
    doubts = _old_data(guide, roster, now) + _open_questions(plan, everyone, wanted_phase)
    doubts += _contradictions(roster, own)
    if doubts:
        return Advice(doubts=doubts)
    phase = invest.find_phase(plan, everyone, wanted_phase, goals)
    steps = invest.plan_ascensions(plan, phase)
    if not steps:
        return Advice(doubts=["Laut Plan ist gerade kein Aufstieg sinnvoll."])
    step = steps[0]
    if doubt := _unconfirmed(step.hero, roster, own):
        return Advice(doubts=[doubt], steps=steps)
    return Advice(step, invest.PHASES[phase.key], steps=steps)


def _old_data(guide: dict, roster: dict, now: datetime) -> list[str]:
    doubts = []
    if not roster:
        return ["Es gibt noch keinen Helden-Scan (helden-scannen.bat)."]
    age = (now.timestamp() - roster["gescannt"]) / 86400
    if not 0 <= age <= MAX_SCAN_DAYS:
        doubts.append(f"Der Helden-Scan ist älter als {MAX_SCAN_DAYS} Tage.")
    if not roster.get("vollstaendig"):
        doubts.append("Der letzte Helden-Scan war nicht vollständig.")
    if (now.timestamp() - guide["geprueft"]) / 86400 > MAX_CHECK_DAYS:
        doubts.append("Die Rangliste ließ sich zuletzt nicht aktualisieren.")
    if (now.date() - datetime.fromisoformat(guide["stand"]).date()).days > MAX_RANKING_DAYS:
        doubts.append(f"Die Rangliste selbst ist älter als {MAX_RANKING_DAYS} Tage.")
    return doubts


def _open_questions(plan: list[invest.Entry], everyone: list[invest.Hero], wanted_phase: str) -> list[str]:
    """Lücken, die einen anderen Vorschlag ergeben könnten."""
    doubts = []
    relevant = [(hero, kind) for hero, tier, kind in plan if tier in "SAB"]
    if unread := [hero.name for hero, _ in relevant if hero.ascension is None]:
        doubts.append("Aufstieg nicht gelesen bei: " + ", ".join(unread))
    if nameless := [hero.name for hero, kind in relevant if invest.cost_group(kind) is None]:
        doubts.append("Seltenheit unbekannt bei: " + ", ".join(nameless))
    if wanted_phase == "auto":
        most = [h if h.ascension else replace(h, ascension="Supreme+") for h in everyone]
        if invest.find_phase(plan, everyone).key != invest.find_phase(plan, most).key:
            doubts.append("Die Spielphase ist unklar, weil bei zu vielen Helden der Aufstieg fehlt.")
    return doubts


def _contradictions(roster: dict, own: list[invest.Hero]) -> list[str]:
    """Eigene Angaben veralten leicht. Widersprechen sie dem Scan, entscheidet ein Mensch."""
    scanned = {key(h["name"]): h["aufstieg"] for h in roster.get("helden", [])}
    return [
        f"{h.name}: eigene-config.toml sagt {h.ascension}, der Scan {scanned[key(h.name)]}."
        for h in own
        if h.ascension and scanned.get(key(h.name)) not in (None, h.ascension)
    ]


def _unconfirmed(hero: invest.Hero, roster: dict, own: list[invest.Hero]) -> str | None:
    if any(key(h.name) == key(hero.name) and h.ascension for h in own):
        return None  # von einem Menschen eingetragen
    readings = next(
        (h.get("gleich_gelesen", 1) for h in roster["helden"] if key(h["name"]) == key(hero.name)), 0
    )
    if readings >= NEEDED_READINGS:
        return None
    return f"{hero.name} wäre dran, aber der Aufstieg ({hero.ascension}) wurde erst einmal so gelesen."


def _read_history(path: Path) -> tuple[list[list[str]], str]:
    """Zeilen und Zeichensatz. Excel speichert CSV-Dateien gern in der alten Windows-Kodierung."""
    if not path.is_file():
        return [], "utf-8-sig"
    data = path.read_bytes()
    try:
        text, encoding = data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = data.decode("cp1252", errors="replace"), "cp1252"
    return [row for row in csv.reader(text.splitlines(), delimiter=";") if row], encoding


def record(root: Path, advice: Advice, now: datetime) -> None:
    """Notiert neue Vorschläge. Wiederholt sich der letzte, bleibt die Datei, wie sie ist."""
    path = root / FILE
    if advice.step is None:
        row = ["", "", NO_ADVICE, "", "", " ".join(advice.doubts)]
    else:
        s = advice.step
        row = [
            s.hero.name,
            s.hero.ascension,
            s.next_tier,
            s.copies,
            s.acorns,
            f"Ziel {s.goal}, {advice.phase}",
        ]
    row = [str(value) for value in row]
    try:
        old, encoding = _read_history(path)
        if old and old[-1][1:7] == row:
            return
        with path.open("a", encoding=encoding, errors="replace", newline="") as file:
            writer = csv.writer(file, delimiter=";")
            if not old:
                writer.writerow(COLUMNS)
            writer.writerow([f"{now:%d.%m.%Y %H:%M}", *row, ""])
    except (OSError, csv.Error) as error:
        log.warning("%s konnte nicht geschrieben werden, ist sie in Excel offen? (%s)", FILE, error)


@dataclass(frozen=True)
class Trust:
    confirmed: int
    text: str

    @property
    def enough(self) -> bool:
        return self.confirmed >= NEEDED_CONFIRMATIONS


def trust(root: Path) -> Trust:
    """Zählt von Menschen bestätigte Vorschläge. Ein "nein" setzt die Zählung zurück."""
    try:
        rows, _ = _read_history(root / FILE)
    except (OSError, csv.Error):
        rows = []
    good: set[tuple[str, ...]] = set()  # derselbe Vorschlag zählt nur einmal
    for row in rows[1:]:
        answer = row[7].strip().lower() if len(row) > 7 else ""
        if row[3:4] == [NO_ADVICE]:
            continue
        if answer in ("ja", "j"):
            good.add(tuple(row[1:4]))
        elif answer:
            good.clear()
    confirmed = len(good)
    shown = min(confirmed, NEEDED_CONFIRMATIONS)
    return Trust(confirmed, f"Von euch bestätigte Vorschläge: {shown} von {NEEDED_CONFIRMATIONS} ({FILE})")
