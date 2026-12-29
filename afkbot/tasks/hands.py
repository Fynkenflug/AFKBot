"""Tauscht in der Resonating Hall Haupthelden gegen weiter aufgestiegene.

Nur die fünf Helden unter "Hands of Resonance" lassen sich leveln, alle anderen ziehen auf das niedrigste
Level mit. Deshalb zählt nicht, wer laut Guide stark ist, sondern wer am weitesten aufgestiegen ist: Der
Aufstieg hebt die Levelgrenze (Hinweis von Fynkenflug, 29.12.2026). Laut mehreren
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
from ..guide import store
from ..guide.store import key
from ..invest import ASCENSIONS, TEAM_SIZE, Hero, parse_entry
from ..vision import Screen
from . import portraits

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
    """Holt weiter aufgestiegene Helden unter die fünf Haupthelden. Die Halle muss offen sein. Gibt die Zahl zurück."""
    if not bot.config["helden"]["haupthelden_tauschen"] or _failed_today(bot.data_dir):
        return 0
    pictures = portraits.load(bot.data_dir)
    heroes = own_heroes(bot)
    ranks = {k: ASCENSIONS.index(h.ascension) for k, h in heroes.items() if h.ascension and k in pictures}
    if not ranks:
        log.info("Zum Tauschen der Haupthelden fehlt ein helden_scan.")
        return 0
    swapped = 0
    for _ in range(TEAM_SIZE):
        hall = read_hall(bot.look(), pictures)
        pair = next_swap(hall, ranks)
        if pair is None:
            break
        new, place = pair
        if not _drag(bot, pictures, new, hall.others[new], place):
            bot.save_debug("haupthelden_tausch")
            bot.note(f"{heroes[new].name} ließ sich nicht als Hauptheld einsetzen, Bild siehe Ordner debug")
            _remember_failure(bot.data_dir)
            break
        swapped += 1
        bot.note(f"Neuer Hauptheld: {heroes[new].name} ({heroes[new].ascension})")
    if not swapped:
        log.info("Bei den Haupthelden gibt es gerade nichts zu tauschen.")
    return swapped


def own_heroes(bot: Bot) -> dict[str, Hero]:
    """Die Helden aus dem Scan mit ihrem Aufstieg, dazu eure Angaben aus der Konfiguration."""
    own = [parse_entry(text) for text in bot.config["guide"]["helden"]]
    return {key(h.name): h for h in store.merge_heroes(store.load_roster(bot.data_dir), own)}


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


def next_swap(hall: Hall, ranks: dict[str, int]) -> tuple[str, Point] | None:
    """Der am weitesten aufgestiegene Held kommt auf den Platz des Haupthelden mit der niedrigsten Stufe.

    Bei gleicher Stufe bleibt alles, wie es ist. Wessen Stufe der Bot nicht kennt, den rührt er nicht an.
    """
    if len(hall.hands) + len(hall.unknown) != TEAM_SIZE:
        return None
    new = max((n for n in hall.others if n in ranks and n not in hall.hands), key=ranks.get, default=None)
    old = min((n for n in hall.hands if n in ranks), key=ranks.get, default=None)
    if new is None or old is None or ranks[new] <= ranks[old]:
        return None
    return new, hall.hands[old]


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
