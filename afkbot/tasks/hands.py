"""Tauscht in der Resonating Hall Haupthelden gegen weiter aufgestiegene.

Nur die fünf Helden unter "Hands of Resonance" lassen sich leveln, alle anderen ziehen auf das niedrigste
Level mit. Deshalb zählt nicht, wer laut Guide stark ist, sondern wer am weitesten aufgestiegen ist: Der
Aufstieg hebt die Levelgrenze (Hinweis von Fynkenflug, 29.12.2026). Chippy und Hammie können gar nicht
aufsteigen und kommen deshalb immer zuerst dran.

Der runde Knopf rechts neben "Hands of Resonance" öffnet die Seite "Choose the hero to be replaced": oben die
fünf Haupthelden, darunter die anderen, unten "Confirm" (Bild vom 29.12.2026). Das Tauschen kostet nichts und
lässt sich jederzeit rückgängig machen. Trotzdem prüft der Bot danach in der Halle, ob der neue Held da ist.
Klappt es nicht, versucht er es an dem Tag nicht noch einmal. Unbekannte Fragen lehnt er ab.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import cv2
import numpy as np

from ..bot import Bot, PopupResult
from ..guide import store
from ..guide.store import key
from ..invest import ASCENSIONS, TEAM_SIZE, Hero, parse_entry
from ..vision import LOWER, Screen
from . import portraits

log = logging.getLogger("afkbot")

FILE = "haupthelden.json"
CHANGE = (996, 688)  # Knopf mit Helm und Feder
CHOOSE = "Choose the hero"
HANDS_ROW = 343  # Höhe der Haupthelden auf der Tauschseite, die Spalten sind dieselben wie in der Halle
OTHERS_LIST = slice(660, 1700)  # die anderen Helden darunter
Point = tuple[int, int]


@dataclass
class Hall:
    """Wer gerade wo steht.

    companions: Plätze der Haupthelden ohne Aufstieg, also Chippy und Hammie. unknown: Plätze der
    Haupthelden, deren Bild der Bot nicht kennt.
    """

    hands: dict[str, Point] = field(default_factory=dict)
    others: dict[str, Point] = field(default_factory=dict)
    unknown: list[Point] = field(default_factory=list)
    companions: list[Point] = field(default_factory=list)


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
    ranking = store.load_ranking(bot.data_dir)
    order = {key(name): -place for place, name in enumerate(ranking, 1)}
    order = {k: order.get(k, -len(ranking) - 1) for k in ranks}
    swapped = 0
    for _ in range(TEAM_SIZE):
        hall = read_hall(bot.look(), pictures)
        pair = next_swap(hall, ranks, order)
        if pair is None:
            break
        new, place = pair
        if not _replace(bot, pictures, new, place):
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


def is_companion(screen: Screen, place: Point, below: bool) -> bool:
    """Chippy und Hammie haben unten einen hellblauen Streifen (Farbton 100), Elite Lila (ab 112)."""
    x, y = place
    width, down = (60, 86) if below else (72, 105)
    strip = screen.image[y + down : y + down + 6, x - width : x - width // 3]
    hue, saturation, _ = np.median(cv2.cvtColor(strip, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0)
    return bool(94 <= hue <= 106 and saturation > 50)


def read_hall(screen: Screen, pictures: dict[str, np.ndarray]) -> Hall:
    hall = Hall()
    border = screen.find("Resonance Heroes", contains=True)
    if border is None:
        return hall
    for place, crop in portraits.slots(screen):
        below = place[1] > border.y
        if is_companion(screen, place, below):
            if not below:
                hall.companions.append(place)
            continue
        name = portraits.name_of(crop, pictures)
        if below:
            if name:
                hall.others[name] = place
        elif name:
            hall.hands[name] = place
        else:
            hall.unknown.append(place)
    return hall


def next_swap(
    hall: Hall, ranks: dict[str, int], order: dict[str, int] | None = None
) -> tuple[str, Point] | None:
    """Der am weitesten aufgestiegene Held kommt auf den Platz des Haupthelden mit der niedrigsten Stufe.

    Sind mehrere gleich weit, kommt der bessere aus der Rangliste (order) zuerst. Ist der Hauptheld schon gleich
    weit, bleibt alles, wie es ist. Wessen Stufe der Bot nicht kennt, den rührt er nicht an.
    """
    if len(hall.hands) + len(hall.unknown) + len(hall.companions) != TEAM_SIZE:
        return None
    order = order or {}
    new = max(
        (n for n in hall.others if n in ranks and n not in hall.hands),
        key=lambda n: (ranks[n], order.get(n, 0)),
        default=None,
    )
    old = min((n for n in hall.hands if n in ranks), key=ranks.get, default=None)
    if new is not None and hall.companions:
        return new, min(hall.companions)
    if new is None or old is None or ranks[new] <= ranks[old]:
        return None
    return new, hall.hands[old]


def _replace(bot: Bot, pictures: dict[str, np.ndarray], name: str, place: Point) -> bool:
    """Tauscht den Haupthelden bei place gegen name. True nur, wenn er danach wirklich dort steht."""
    if not bot.tap_point(CHANGE, "Hands of Resonance", wait=3):
        return False
    done = _choose(bot, pictures[name], place)
    for _ in range(3):
        if bot.look().find(*portraits.HALL_LABELS):
            break
        bot.back(wait=2)
    return done and name in read_hall(bot.look(), pictures).hands


def _choose(bot: Bot, picture: np.ndarray, place: Point) -> bool:
    if not bot.tap_point((place[0], HANDS_ROW), CHOOSE, wait=2):
        return False
    hit = portraits.find_in(bot.look().image, OTHERS_LIST, picture)
    if hit is None:
        log.info("Der neue Held ist auf der Tauschseite nicht zu sehen.")
        return False
    if not bot.tap_point((hit.x, hit.y), "Confirm", wait=2):
        return False
    bot.save_once("haupthelden_auswahl")
    confirm = bot.look().find("Confirm", region=LOWER)
    if confirm is None:
        return False
    bot.tap(confirm, wait=3)
    return bot.handle_popup() not in (PopupResult.DECLINED, PopupResult.COSTS)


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
