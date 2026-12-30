"""Liest in der Resonating Hall, welche Helden das Konto hat.

Der Bot blättert nur von Held zu Held. Er öffnet weder den Aufstieg noch die
Ausrüstung und gibt nichts aus. Ergebnis: helden.json im Bot-Ordner.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np

from ..bot import Bot
from ..errors import BotError
from ..guide import store
from ..guide.web import GuideError
from ..invest import ASCENSIONS
from ..vision import Line
from . import portraits
from .heroes import HALL_LABELS, first_hero, open_hall, unlock_heroes

log = logging.getLogger("afkbot")

NEXT_HERO = (1045, 1080)
# Ausschnitte des Heldenbildschirms: links, oben, rechts, unten
NAME_AREA = (110, 60, 950, 260)
RANK_AREA = (5, 5, 130, 170)
EX_AREA = (10, 1400, 450, 1650)
# Begleiter ohne Aufstieg. Sie stehen am Ende der Liste, bei neuen Konten aber oft unter den Haupthelden: Am
# 29.12.2026 kam Hammie gleich nach Valen, und der Scan hörte nach einem einzigen Helden auf.
COMPANIONS = ("Chippy", "Hammie")
MAX_HEROES = 220
MAX_UNKNOWN = 3
BASES = ("Supreme", "Legendary", "Mythic", "Epic", "Elite")


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w and w != "and"]


def _split_name(lines: list[Line], names: list[str]) -> str | None:
    """Setzt Namen zusammen, die durch Schnörkel getrennt gelesen wurden, wie "Hewy" und "nn".

    Die Teile müssen nebeneinander stehen und zusammen genau den Namen ergeben.
    """
    whole = {"".join(_words(name)): name for name in names if len(name) >= 5}
    for left in lines:
        for right in lines:
            if left.x < right.x and abs(left.y - right.y) < 40:
                joined = "".join(_words(left.text) + _words(right.text))
                if joined in whole:
                    return whole[joined]
    return None


def match_name(lines: list[Line], names: list[str]) -> str | None:
    """Findet den Heldennamen. Vergleicht ganze Wörter, denn daneben steht oft ein Titel."""
    ordered = sorted(names, key=lambda n: (-len(_words(n)), -len(n)))
    text = [w for ln in sorted(lines, key=lambda ln: (ln.y // 25, ln.x)) for w in _words(ln.text)]
    for name in ordered:
        want = _words(name)
        if any(text[i : i + len(want)] == want for i in range(len(text))):
            return name
    if name := _split_name(lines, ordered):
        return name
    # Kleine Lesefehler nur bei längeren Namen verzeihen, sonst droht eine Verwechslung.
    best = (0.0, None)
    for name in ordered:
        want = "".join(_words(name))
        if len(want) < 5:
            continue
        size = len(_words(name))
        for i in range(len(text)):
            for n in {1, size}:
                ratio = SequenceMatcher(None, "".join(text[i : i + n]), want).ratio()
                best = max(best, (ratio, name), key=lambda b: b[0])
    return best[1] if best[0] >= 0.83 else None


def match_rank(text: str) -> str | None:
    """Liest die Aufstiegsstufe, z. B. "Mythic+" oder "Paragon 2"."""
    if m := re.search(r"paragon\s*([1-4])", text, re.I):
        return f"Paragon {m[1]}"
    for word in re.findall(r"[A-Za-z]+\s*\+?", text):
        letters = re.sub(r"[^a-z]", "", word.lower())
        for base in BASES:
            if len(letters) >= 4 and SequenceMatcher(None, letters, base.lower()).ratio() >= 0.8:
                rank = base + ("+" if "+" in word else "")
                return rank if rank in ASCENSIONS else base
    return None


def match_ex(text: str, rank: str | None) -> int | None:
    """Liest die EX-Stufe. None heißt: nicht erkannt."""
    if rank and ASCENSIONS.index(rank) < ASCENSIONS.index("Mythic+"):
        return 0  # vorher gibt es keine exklusive Ausrüstung
    values = [int(v) for v in re.findall(r"\+\s*(\d{1,2})(?!\d|\s*%)", text)]
    values = [v for v in values if v <= 29]
    return max(values) if values else None


def _read(bot: Bot, image: np.ndarray, area: tuple[int, int, int, int], scale: int) -> list[Line]:
    x1, y1, x2, y2 = area
    crop = cv2.resize(image[y1:y2, x1:x2], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return bot.reader(crop)


def _name_on_screen(bot: Bot, image: np.ndarray, names: list[str]) -> str | None:
    """Zweiter Versuch über das ganze Bild. Verschnörkelte Namen liest er manchmal besser."""
    x1, y1, x2, y2 = NAME_AREA
    lines = [ln for ln in bot.reader(image) if x1 < ln.x < x2 and y1 < ln.y < y2]
    name = match_name(lines, names)
    if name is None:
        log.info("Kein Heldenname erkannt, gelesen: %s", " | ".join(ln.text for ln in lines) or "nichts")
    return name


def read_hero(bot: Bot, image: np.ndarray, names: list[str]) -> dict | None:
    name = match_name(_read(bot, image, NAME_AREA, 2), names) or _name_on_screen(bot, image, names)
    if name is None:
        return None
    if name in COMPANIONS:
        return {"name": name, "aufstieg": None, "ex": None}
    rank = match_rank(" ".join(ln.text for ln in _read(bot, image, RANK_AREA, 4)))
    ex = match_ex(" ".join(ln.text for ln in _read(bot, image, EX_AREA, 3)), rank)
    return {"name": name, "aufstieg": rank, "ex": ex}


def _collect(bot: Bot, names: list[str]) -> tuple[dict[str, dict], bool]:
    """Liest alle Helden. Der zweite Wert sagt, ob die Liste sicher vollständig ist."""
    complete = True
    heroes: dict[str, dict] = {}
    companions: set[str] = set()
    unknown = repeated = 0
    for number in range(MAX_HEROES):
        image = bot.device.screenshot()
        hero = read_hero(bot, image, names)
        if hero is None:  # vielleicht war die Blätteranimation noch nicht fertig
            bot.sleep(2)
            image = bot.device.screenshot()
            hero = read_hero(bot, image, names)
        if hero is None:
            unknown += 1
            complete = False
            bot.save_debug("held_unbekannt")
            if unknown >= MAX_UNKNOWN:
                log.warning("Drei Helden hintereinander nicht erkannt, breche den Scan ab.")
                break
        elif hero["name"] in COMPANIONS and hero["name"] not in companions:
            companions.add(hero["name"])
            unknown = repeated = 0
        elif hero["name"] in heroes or hero["name"] in companions:
            # Einmal kann ein Tipp verloren gehen, danach ist die Liste zu Ende.
            repeated += 1
            if repeated >= 2:
                break
        else:
            unknown = repeated = 0
            heroes[hero["name"]] = hero
            rank, ex = hero["aufstieg"] or "Aufstieg ?", hero["ex"]
            log.info("%d. %s, %s, EX%s", len(heroes), hero["name"], rank, "?" if ex is None else f"+{ex}")
            if number < 3:
                bot.save_debug("held_beispiel")  # zum Prüfen, ob richtig gelesen wird
        bot.tap(NEXT_HERO, wait=1.5)
    else:
        complete = False
        log.warning("Der Scan hat die Obergrenze erreicht.")
    return heroes, complete


def scan(bot: Bot) -> None:
    try:
        names = store.hero_names(bot.data_dir)
    except GuideError as error:
        raise BotError(f"Ohne Heldenliste kein Scan: {error}") from error
    open_hall(bot)
    unlock_heroes(bot)
    if not bot.tap_point(first_hero(bot.look()), *HALL_LABELS, wait=4):
        raise BotError("Die Resonating Hall sieht anders aus als erwartet.")
    heroes, complete = _collect(bot, names)
    if not heroes:
        raise BotError("Kein Held erkannt. Der Heldenbildschirm sieht anders aus als erwartet.")
    previous = load(bot.data_dir)
    if len(heroes) < 0.7 * len(previous.get("helden", [])):
        raise BotError(
            f"Nur {len(heroes)} Helden erkannt, deutlich weniger als zuletzt. Behalte die alte Liste."
        )
    data = {
        "gescannt": time.time(),
        "stand": f"{datetime.now():%d.%m.%Y %H:%M}",
        "vollstaendig": complete,
        "gesehen": previous.get("gesehen", 0),
        "helden": count_readings(list(heroes.values()), previous.get("helden", [])),
    }
    store.write_json(bot.data_dir / store.ROSTER_FILE, data)
    unsure = sum(h["aufstieg"] is None or h["ex"] is None for h in heroes.values())
    bot.note(f"{len(heroes)} Helden gefunden, bei {unsure} fehlt Aufstieg oder EX-Stufe")
    _learn_pictures(bot, names)


def _learn_pictures(bot: Bot, names: list[str]) -> None:
    """Merkt sich neue Heldenbilder für die Aufstellung. Der Scan gilt auch, wenn das nicht klappt."""

    def read_name() -> str | None:
        hero = read_hero(bot, bot.device.screenshot(), names)
        return hero["name"] if hero else None

    try:
        if learned := portraits.learn(bot, lambda: open_hall(bot), read_name):
            bot.note(f"{learned} Heldenbilder gespeichert")
    except BotError as error:
        log.warning("Heldenbilder: %s", error)
        bot.note("Neue Heldenbilder konnte ich nicht speichern")


def count_readings(heroes: list[dict], previous: list[dict]) -> list[dict]:
    """Zählt, wie oft hintereinander derselbe Aufstieg gelesen wurde."""
    old = {h["name"]: h for h in previous}
    counted = []
    for hero in heroes:
        before = old.get(hero["name"], {})
        same = hero["aufstieg"] is not None and before.get("aufstieg") == hero["aufstieg"]
        counted.append({**hero, "gleich_gelesen": before.get("gleich_gelesen", 1) + 1 if same else 1})
    return counted


def load(folder: Path) -> dict:
    return store.load_roster(folder)


def is_fresh(folder: Path, days: int) -> bool:
    age = time.time() - load(folder).get("gescannt", 0)
    return 0 <= age < days * 86400
