"""Tauscht in der Resonating Hall schwächere Haupthelden gegen bessere aus dem Guide.

Nur die fünf Helden unter "Hands of Resonance" lassen sich leveln, alle anderen ziehen mit. Laut mehreren
Guides (afk.global, lootbar.com) darf man sie jederzeit kostenlos tauschen, indem man einen anderen Helden
darauf zieht. Im echten Spiel haben wir das noch nicht gesehen (29.12.2026). Deshalb prüft der Bot nach jedem
Ziehen am Bild, wer dort steht. Klappt es nicht, versucht er es an dem Tag nicht noch einmal. Fragt das
Spiel dabei etwas Unbekanntes, lehnt er ab und speichert ein Bild.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..guide import teams
from ..guide.modes import STAGES
from ..guide.store import key, load_kinds
from ..invest import TEAM_SIZE
from ..vision import Screen
from . import formation, portraits

log = logging.getLogger("afkbot")

FILE = "haupthelden.json"
Point = tuple[int, int]


@dataclass
class Hall:
    """Wer gerade wo steht. unknown: Plätze der Haupthelden, deren Bild der Bot nicht kennt."""

    hands: dict[str, Point] = field(default_factory=dict)
    others: dict[str, Point] = field(default_factory=dict)
    unknown: list[Point] = field(default_factory=list)


def swap(bot: Bot) -> int:
    """Holt bessere Helden unter die fünf Haupthelden. Die Halle muss offen sein. Gibt die Zahl zurück."""
    if not bot.config["helden"]["haupthelden_tauschen"] or _failed_today(bot.data_dir):
        return 0
    pictures = portraits.load(bot.data_dir)
    names = _best_five(bot, pictures)
    if not names:
        return 0
    swapped = 0
    for _ in range(TEAM_SIZE):
        hall = read_hall(bot.look(), pictures)
        pair = next_swap(hall, list(names))
        if pair is None:
            break
        new, place = pair
        if not _drag(bot, pictures, new, hall.others[new], place):
            bot.save_debug("haupthelden_tausch")
            bot.note(f"{names[new]} ließ sich nicht als Hauptheld einsetzen, Bild siehe Ordner debug")
            _remember_failure(bot.data_dir)
            break
        swapped += 1
        bot.note(f"Neuer Hauptheld: {names[new]}")
    if not swapped:
        log.info("Bei den Haupthelden gibt es gerade nichts zu tauschen.")
    return swapped


def _best_five(bot: Bot, pictures: dict[str, np.ndarray]) -> dict[str, str]:
    """Das beste Team nach dem Guide, nur aus Helden mit gespeichertem Bild."""
    if not pictures:
        log.info("Ohne Heldenbilder kann ich keine Haupthelden tauschen, bitte helden_scan starten.")
        return {}
    try:
        entries = [e for e in formation.own_heroes(bot, STAGES)[1] if key(e[0].name) in pictures]
    except (BotError, NotAvailable) as error:
        log.info("Haupthelden bleiben, wie sie sind: %s", error)
        return {}
    chosen, _ = teams.choose(STAGES, entries, load_kinds(bot.data_dir))
    if len(chosen) < TEAM_SIZE:
        log.info("Haupthelden bleiben, wie sie sind: Erst %d gute Helden vorhanden.", len(chosen))
        return {}
    return {key(entry[0].name): entry[0].name for entry in chosen}


def read_hall(screen: Screen, pictures: dict[str, np.ndarray]) -> Hall:
    hall = Hall()
    border = screen.find("Resonance Heroes", contains=True)
    if border is None:
        return hall
    for place, crop in portraits.slots(screen):
        name = portraits.name_of(crop, pictures)
        if place[1] > border.y:
            if name:
                hall.others[name] = place
        elif name:
            hall.hands[name] = place
        else:
            hall.unknown.append(place)
    return hall


def next_swap(hall: Hall, wanted: list[str]) -> tuple[str, Point] | None:
    """Welcher bessere Held auf welchen Platz soll. None: nichts zu tun oder nicht sicher genug.

    Einen Haupthelden, den der Bot nicht erkennt, tauscht er nur aus, wenn er alle guten Helden sieht.
    Sonst könnte es selbst einer davon sein.
    """
    if len(hall.hands) + len(hall.unknown) != TEAM_SIZE:
        return None
    new = next((name for name in wanted if name in hall.others and name not in hall.hands), None)
    if new is None:
        return None
    weaker = [place for name, place in hall.hands.items() if name not in wanted]
    if all(name in hall.hands or name in hall.others for name in wanted):
        weaker += hall.unknown
    return (new, min(weaker)) if weaker else None


def _drag(bot: Bot, pictures: dict[str, np.ndarray], name: str, start: Point, target: Point) -> bool:
    """Zieht einen Helden auf den Platz. Erst mit kurzem Festhalten, dann als langsames Wischen."""
    for move in (bot.device.drag, bot.device.swipe):
        move(*start, *target, 1200)
        bot.sleep(2)
        screen = bot.look()
        if bot.handle_popup(screen) in (PopupResult.DECLINED, PopupResult.COSTS):
            return False
        screen = bot.look()
        if not screen.find(*portraits.HALL_LABELS):
            log.info("Beim Ziehen ging etwas anderes auf, gehe zurück.")
            bot.back(wait=2)
            screen = bot.look()
        hall = read_hall(screen, pictures)
        if name in hall.hands:
            return True
        if hall.others.get(name) != start:
            return False  # verschoben oder gewischt, dann nicht blind noch einmal ziehen
    return False


def _failed_today(folder: Path) -> bool:
    try:
        known = json.loads((folder / FILE).read_text(encoding="utf-8"))
        return known["fehlgeschlagen"] == date.today().isoformat()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _remember_failure(folder: Path) -> None:
    try:
        text = json.dumps({"fehlgeschlagen": date.today().isoformat()})
        (folder / FILE).write_text(text, encoding="utf-8")
    except OSError as error:
        log.warning("Der Stand der Haupthelden ließ sich nicht merken: %s", error)
