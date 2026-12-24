"""Füllt in einer Aufstellung nur die freien Plätze. Wer schon steht, bleibt stehen.

Antippen setzt einen Helden sofort aufs Feld, aber immer nach vorn. Fernkämpfer und Unterstützer
zieht der Bot danach nach hinten und prüft am Bild, ob es geklappt hat. Sonst nimmt er den Helden
wieder herunter und versucht den nächsten. Das kostet nichts, und den Kampf startet er hier nie.
"""

from __future__ import annotations

import logging

import cv2
import numpy as np

from .. import team
from ..bot import Bot
from ..errors import BotError
from ..guide.store import key
from ..invest import TEAM_SIZE, Entry
from ..vision import Screen
from . import formation, portraits

log = logging.getLogger("afkbot")

# Mitten der Heldenbilder in der Liste. Aufgestellte sind grün überdeckt.
PORTRAITS = [(x, y) for y in (1290, 1535) for x in (115, 285, 455, 626, 796, 966)]
BACK_ROLES = ("Support", "Mage", "Marksman")
BATTLE_AREA = (0.35, 0.9, 1.0, 0.96)
FIELD = (560, 1060)  # oben und unten, darunter beginnt die Liste
# Schritte vom vorderen Platz nach hinten, gemessen am Feld von AFK Stage 22 (23.12.2026)
BACKWARDS = [(68, 250), (-75, 250), (0, 163), (150, 163), (-150, 163), (75, 82), (-75, 82)]
NEW_HERO = 2500  # so viele geänderte Bildpunkte hat ein neuer Held mindestens
Point = tuple[int, int]


def is_placed(screen: Screen, place: Point) -> bool:
    x, y = place
    patch = cv2.cvtColor(screen.image[y - 90 : y + 90, max(0, x - 65) : x + 65], cv2.COLOR_BGR2HSV)
    green = (patch[:, :, 0] > 45) & (patch[:, :, 0] < 85) & (patch[:, :, 1] > 70)
    return bool(green.mean() > 0.35)  # aufgestellt ab 0,56, sonst höchstens 0,07


def placed_heroes(screen: Screen) -> int:
    """Zählt die aufgestellten Helden an den grün überdeckten Bildern in der Liste."""
    return sum(is_placed(screen, place) for place in PORTRAITS)


def fill(bot: Bot) -> int:
    """Füllt freie Plätze mit den besten freien Helden. Gibt zurück, wie viele danach stehen."""
    screen = _formation(bot)
    if (count := placed_heroes(screen)) >= TEAM_SIZE:
        return count
    if not (pictures := portraits.load(bot.data_dir)):
        log.info("Ohne Heldenbilder kann ich das Team nicht auffüllen, bitte helden_scan starten.")
        return count
    ranked = formation.own_heroes(bot)[1]
    best = team.choose(ranked)
    found = portraits.find(screen.image, pictures)
    added = []
    for entry in best + [e for e in ranked if e not in best]:
        if count >= TEAM_SIZE:
            break
        hit = found.get(key(entry[0].name))
        if hit is None or is_placed(_formation(bot), (hit.x, hit.y)):
            continue
        if _place(bot, entry, (hit.x, hit.y), count):
            added.append(entry[0].name)
        count = placed_heroes(_formation(bot))
    if added:
        bot.note(f"Team aufgefüllt mit {', '.join(added)}")
        bot.save_debug("aufgefuellt")
    return count


def _formation(bot: Bot) -> Screen:
    screen = bot.look()
    if screen.popup() or screen.find("Battle", region=BATTLE_AREA) is None:
        raise BotError("Beim Aufstellen kam ein anderer Bildschirm.")
    return screen


def _place(bot: Bot, entry: Entry, place: Point, before_count: int) -> bool:
    """Stellt einen Helden auf. Bei False steht er danach nicht auf dem Feld."""
    name, role = entry[0].name, entry[2].split()[-1] if entry[2] else ""
    first = _formation(bot)
    bot.sleep(0.5)
    still = _moving(first, _formation(bot))  # was sich ohnehin bewegt, zählt später nicht mit
    bot.tap(place)
    screen = _formation(bot)
    if not is_placed(screen, place) or placed_heroes(screen) != before_count + 1:
        log.info("%s ließ sich nicht aufstellen.", name)
        if is_placed(screen, place):
            _take_down(bot, place)
        return False
    if role and role not in BACK_ROLES:
        return True
    if _to_the_back(bot, first, still, place):
        return True
    log.info("%s kam nicht nach hinten, nehme ihn wieder herunter.", name)
    _take_down(bot, place)
    return False


def _take_down(bot: Bot, place: Point) -> None:
    for _ in range(2):  # ein Tipp kann verloren gehen
        if not is_placed(_formation(bot), place):
            return
        bot.tap(place)
    if is_placed(_formation(bot), place):
        raise BotError("Ein Held ließ sich nicht wieder vom Feld nehmen.")


def _to_the_back(bot: Bot, before: Screen, still: np.ndarray, place: Point) -> bool:
    start = new_hero(before, _formation(bot), still)
    if start is None:
        return False
    x, y = start
    for dx, dy in BACKWARDS:
        goal = (x + dx, y + dy)
        if not (60 < goal[0] < 1020 and goal[1] < FIELD[1] - 30):
            continue
        bot.device.swipe(x, y, *goal, 800)
        bot.sleep(1.5)
        screen = _formation(bot)
        if not is_placed(screen, place):
            return False  # beim Ziehen vom Feld gefallen
        now = new_hero(before, screen, still)
        moved = _changed_at(before, screen, still, goal)
        front = _changed_at(before, screen, still, start)
        if now and moved and not front:
            log.info("Nach hinten gezogen: (%d, %d) -> (%d, %d)", x, y, *goal)
            return True
        if moved and front:  # der Platz war belegt und beide haben getauscht
            bot.device.swipe(*goal, x, y, 800)
            bot.sleep(1.5)
            if _changed_at(before, _formation(bot), still, goal):
                raise BotError("Beim Aufstellen sind zwei Helden vertauscht, bitte das Team prüfen.")
    return False


def _moving(before: Screen, after: Screen) -> np.ndarray:
    """Geänderte Bildpunkte auf dem Feld als Maske."""
    top, bottom = FIELD
    diff = cv2.absdiff(before.image[top:bottom], after.image[top:bottom]).max(axis=2)
    mask = (diff > 40).astype(np.uint8)
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))


def _new(before: Screen, after: Screen, still: np.ndarray) -> np.ndarray:
    return _moving(before, after) & ~cv2.dilate(still, np.ones((15, 15), np.uint8)) & 1


def new_hero(before: Screen, after: Screen, still: np.ndarray) -> Point | None:
    """Wo ein neuer Held steht: die Füße der größten Änderung auf dem Feld."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(_new(before, after, still))
    boxes = [box for box in stats[1:count].tolist() if box[4] >= NEW_HERO]
    if not boxes:
        return None
    x, y, w, h, _ = max(boxes, key=lambda box: box[4])
    return x + w // 2, FIELD[0] + y + h - 20


def _changed_at(before: Screen, after: Screen, still: np.ndarray, feet: Point) -> bool:
    x, y = feet[0], feet[1] - FIELD[0]
    # Nur die Beine: Dahinter stehende Helden ragen mit dem Kopf in den Platz davor.
    part = _new(before, after, still)[max(0, y - 45) : y + 15, max(0, x - 35) : x + 35]
    return bool(part.size and part.mean() > 0.4)
