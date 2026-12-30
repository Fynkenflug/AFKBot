"""Stellt die Wunschliste in der Noble Tavern ein (Plan 25, Wunsch von Fynkenflug).

Das Spiel hat schon 16 Helden vorausgewählt, der Bot tauscht nur aus. Wen er möchte, sagt guide/wishlist.py. Namen
stehen dort nicht, er erkennt die Helden an ihren Gesichtern (guide/faces.py).

Übersicht: vier Reihen mit je zwei S- und zwei A-Level-Helden, unten "Tap to close". Ein Tipp auf einen Helden öffnet
die Seite zum Ändern: oben die Reihen, darunter "Please select the following S-Level hero.", die Auswahl und "Save"
(Bilder vom 30.12.2026). Nach jedem Tausch sieht der Bot nach, ob der neue Held wirklich in der Reihe steht. Nur wenn
alles stimmt, tippt er auf "Save", sonst geht er ohne Speichern zurück.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import cv2

from .. import guide
from ..bot import Bot, PopupResult
from ..guide import faces, store, wishlist
from ..vision import LOWER, Line, Screen
from . import hands

log = logging.getLogger("afkbot")

FILE = "wunschliste.json"
TITLE = "ero Wish List"
LEVELS = ("S", "S", "A", "A")  # Plätze einer Reihe von links nach rechts
# Karte je Platz: linker Rand des ersten, Abstand, Breite, Höhe und wie weit die Karte über der Mitte des Namens beginnt
ROW = (363, 139.5, 119, 168, 11)
SELECTED_ROW = (353, 147, 127, 180, 14)  # die Reihe mit "Selecting..." ist etwas größer
ROWS_END = 1130  # darunter beginnt die Auswahl
# Auswahl: linker Rand, Abstand, Breite, Höhe, Abstand der Reihen, "Owned" steht so weit unter dem oberen Rand
GRID = (35.5, 172.3, 150, 210)
GRID_ROW, LABEL_BELOW = 279, 229
GRID_TOP, GRID_END = 1222, 1684
FACE_END = 156  # bis hier muss eine Karte zu sehen sein
UP, DOWN = (540, 1600, 540, 1350, 900), (540, 1300, 540, 1640, 500)
MAX_SCROLLS, MAX_CHANGES = 12, 16
Point = tuple[int, int]


class Doubt(Exception):
    """Etwas sieht anders aus als erwartet. Dann wird nichts gespeichert."""


def read_rows(screen: Screen) -> dict[str, list[tuple[str | None, Point]]]:
    """Je Fraktion die vier Helden mit ihrer Mitte. Reihen, die nicht ganz zu sehen sind, fehlen."""
    end = ROWS_END if editing(screen) else 1550
    rows = {}
    for faction in wishlist.FACTIONS:
        label = screen.find(faction, region=(0, 0, 0.3, 1))
        if label is None:
            continue
        chosen = _selecting(screen, label)
        left, step, width, height, above = SELECTED_ROW if chosen else ROW
        top = label.y - above
        if top + height > end:
            continue
        slots = []
        for i in range(4):
            x = round(left + step * i)
            card = screen.image[top : top + height, x : x + width]
            slots.append((faces.name_of(card), (x + width // 2, top + height // 2)))
        rows[faction] = slots
    return rows


def _selecting(screen: Screen, label: Line) -> bool:
    """Steht "Selecting..." in dieser Reihe?"""
    return any(ln.text.startswith("Selecting") and 100 < ln.y - label.y < 220 for ln in screen.lines)


def editing(screen: Screen) -> bool:
    return bool(
        screen.find("Please select the following", contains=True) and screen.find("Save", region=LOWER)
    )


def choices(screen: Screen) -> dict[str, Point]:
    """Die Helden in der Auswahl unten, soweit ihr Gesicht ganz zu sehen ist."""
    labels = [ln.y for ln in screen.lines if GRID_TOP < ln.y < GRID_END + 20 and ln.text.endswith("Owned")]
    if not labels:
        return {}
    left, step, width, height = GRID
    first = (labels[0] - LABEL_BELOW - GRID_TOP) % GRID_ROW + GRID_TOP
    found = {}
    for top in range(first, GRID_END - FACE_END, GRID_ROW):
        for i in range(6):
            x = round(left + step * i)
            card = screen.image[top : top + height, x : x + width]
            if name := faces.name_of(card):
                found[name] = (x + width // 2, top + 90)
    return found


def next_change(current: list[str], order: list[str], missing: set[str]) -> tuple[str, str] | None:
    """(alter Held, neuer Held), wenn ein besserer auf die Liste passt. order: der beste zuerst."""

    def place(name: str) -> int:
        return order.index(name) if name in order else len(order)

    worst = max(current, key=place)
    new = next((n for n in order if n not in current and n not in missing), None)
    return (worst, new) if new is not None and place(new) < place(worst) else None


def update(bot: Bot) -> None:
    """Die Übersicht der Wunschliste muss offen sein. Danach ist sie wieder zu."""
    changes: list[str] = []
    try:
        wanted = _wanted(bot)
        rows = read_rows(bot.look())
        if len(rows) < len(wanted) or any(name is None for row in rows.values() for name, _ in row):
            raise Doubt("Nicht alle Helden auf der Liste sind zu erkennen")
        for faction, levels in wanted.items():
            for level, order in levels.items():
                changes += _change_level(bot, faction, level, order, [n for n, _ in rows[faction]])
        if changes:
            _save(bot)
            bot.note("Wunschliste geändert: " + ", ".join(changes))
        else:
            log.info("Die Wunschliste passt schon.")
    except Doubt as doubt:
        bot.save_debug("wunschliste_fehler")
        bot.note(f"Wunschliste nicht geändert: {doubt}. Bild siehe Ordner debug")
    _remember(bot.data_dir)
    _close(bot)


def _wanted(bot: Bot) -> dict[str, dict[str, list[str]]]:
    try:
        ranking = store.refresh(bot.data_dir / store.RANKING_FILE)[0]["helden"]
    except guide.GuideError as error:
        log.info("Keine aktuelle Rangliste, nehme die gespeicherte: %s", error)
        ranking = store.load_ranking(bot.data_dir)
    heroes = list(hands.own_heroes(bot).values())
    return wishlist.choose(list(bot.config["guide"]["ziele"]), heroes, ranking)


def _change_level(bot: Bot, faction: str, level: str, order: list[str], row: list[str]) -> list[str]:
    places = [i for i, other in enumerate(LEVELS) if other == level]
    current = [row[i] for i in places]
    changes, missing = [], set()
    while change := next_change(current, order, missing):
        old, new = change
        spot = places[current.index(old)]
        _select(bot, faction, spot, level, old)
        point = _find_choice(bot, new)
        if point is None:
            log.info("%s steht nicht zur Auswahl.", new)
            missing.add(new)
            continue
        if not bot.tap_point(point, "Please select the following", wait=2):
            raise Doubt("Die Auswahl der Helden ist nicht mehr offen")
        now = [name for name, _ in _row(bot, faction)]
        current = [now[i] for i in places]
        if new not in current or old in current or None in current:
            raise Doubt(f"{new} steht nach dem Tippen nicht statt {old} auf der Liste")
        changes.append(f"{new} statt {old}")
    return changes


def _row(bot: Bot, faction: str) -> list[tuple[str | None, Point]]:
    """Die Reihe einer Fraktion. Liegt sie unter der Auswahl, schiebt er die Reihen hoch oder herunter."""
    for swipe in (None, (200, 1000, 200, 700, 700), (200, 1000, 200, 700, 700), (200, 700, 200, 1050, 700)):
        if swipe:
            bot.device.swipe(*swipe)
            bot.sleep(1.5)
        if row := read_rows(bot.look()).get(faction):
            return row
    raise Doubt(f"Die Reihe {faction} ist nicht zu sehen")


def _select(bot: Bot, faction: str, spot: int, level: str, old: str) -> None:
    row = _row(bot, faction)
    if row[spot][0] != old or not bot.tap_point(row[spot][1], TITLE, wait=2.5):
        raise Doubt(f"{old} ließ sich nicht antippen")
    screen = bot.look()
    text = screen.find("Please select the following", contains=True)
    label = screen.find(faction, region=(0, 0, 0.3, 1))
    if not editing(screen) or label is None or not _selecting(screen, label):
        raise Doubt(f"Für {faction} hat sich die Auswahl nicht geöffnet")
    if f"{level}-Level" not in text.text.replace(" ", ""):
        raise Doubt(f"Die Auswahl für {faction}, {level}-Level hat sich nicht geöffnet")


def _find_choice(bot: Bot, name: str) -> Point | None:
    """Blättert die Auswahl von oben nach unten durch."""
    for _ in range(4):
        if not _scroll(bot, DOWN):
            break
    for _ in range(MAX_SCROLLS):
        if point := choices(bot.look()).get(name):
            return point
        if not _scroll(bot, UP):
            break
    return None


def _scroll(bot: Bot, swipe: tuple[int, ...]) -> bool:
    """False: Es ging nicht weiter."""
    area = (slice(GRID_TOP + 20, GRID_END - 40), slice(30, 1050))
    before = bot.glance().image[area]
    bot.device.swipe(*swipe)
    bot.sleep(1.5)
    return float(cv2.absdiff(before, bot.glance().image[area]).mean()) > 4


def _save(bot: Bot) -> None:
    screen = bot.look()
    button = screen.find("Save", region=LOWER)
    if button is None or bot.price_near(screen, (button.x, button.y)):
        raise Doubt("Der Knopf 'Save' fehlt")
    bot.tap(button, wait=3)
    bot.save_once("wunschliste_gespeichert")  # was danach kommt, haben wir noch nicht gesehen
    if bot.handle_popup() in (PopupResult.DECLINED, PopupResult.COSTS):
        raise Doubt("Beim Speichern kam eine unbekannte Rückfrage")


def _close(bot: Bot) -> None:
    for _ in range(4):
        screen = bot.look()
        if not screen.find(TITLE, contains=True):
            return
        if not bot.close_reward(timeout=1):
            bot.back(wait=2)
            bot.handle_popup()


def due(folder: Path) -> bool:
    """Einmal am Tag genügt, außer es gibt neue Helden oder Aufstiege."""
    try:
        return json.loads((folder / FILE).read_text(encoding="utf-8")) != _state(folder)
    except (OSError, ValueError):
        return True


def _state(folder: Path) -> dict:
    heroes = store.load_roster(folder).get("helden", [])
    return {
        "tag": date.today().isoformat(),
        "helden": sorted(f"{hero['name']} {hero['aufstieg']}" for hero in heroes),
    }


def _remember(folder: Path) -> None:
    try:
        store.write_json(folder / FILE, _state(folder))
    except OSError as error:
        log.warning("Der Stand der Wunschliste ließ sich nicht merken: %s", error)
