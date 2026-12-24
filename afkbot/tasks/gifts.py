"""Geschenke in der Hauptansicht abholen.

Wo etwas bereitliegt, zeigt das Spiel ein rundes orangefarbenes Schild mit einem Paket. Der Bot öffnet
jedes Symbol damit, tippt drinnen nur auf Knöpfe wie "Claim" und schaut auch in Reitern mit demselben
Schild nach. Schilder mit Ausrufezeichen sind nur Hinweise und zählen nicht. Mit einem Preis in der
Nähe tippt er nichts an.
"""

from __future__ import annotations

import logging

import cv2
import numpy as np

from ..bot import Bot
from ..vision import Screen
from .dailies import claim_visible

log = logging.getLogger("afkbot")

# Das Schild sitzt oben rechts auf dem Symbol.
ICON_FROM_BADGE = (-37, 30)
# Truhe und Sanduhr hinter "AFK Progress" holt die Aufgabe "belohnungen".
AFK_CORNER = (220, 1740)
MAX_ICONS = 8
MAX_TABS = 5
Point = tuple[int, int]


def gift_badges(screen: Screen) -> list[Point]:
    """Mitten aller Schilder mit einem Paket, von oben nach unten."""
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV))
    orange = ((hue >= 4) & (hue <= 20) & (saturation > 170) & (value > 200)).astype(np.uint8)
    orange = cv2.morphologyEx(orange, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    pale = (saturation < 150) & (value > 225)
    found = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(orange)[2][1:]:
        if not (28 <= w <= 60 and 28 <= h <= 60 and area > 0.55 * w * h):
            continue
        # Der Deckel des Pakets ist breit, das Ausrufezeichen dort nur ein schmaler Strich.
        lid = pale[y + int(0.33 * h) : y + int(0.55 * h), x + 3 : x + w - 3]
        if lid.any(axis=0).mean() > 0.5:
            found.append((int(x + w // 2), int(y + h // 2)))
    return sorted(found, key=lambda p: (p[1], p[0]))


def _near(point: Point, others: list[Point]) -> bool:
    return any(abs(point[0] - x) < 40 and abs(point[1] - y) < 40 for x, y in others)


def _next(screen: Screen, tried: list[Point]) -> Point | None:
    return next((p for p in gift_badges(screen) if not _near(p, tried)), None)


def _icon(badge: Point) -> Point:
    if badge[0] < 60:  # ganz am linken Rand sitzt das Schild links auf dem Symbol
        return badge[0] + 39, badge[1] + 45
    return badge[0] + ICON_FROM_BADGE[0], badge[1] + ICON_FROM_BADGE[1]


def _claim_inside(bot: Bot) -> int:
    """Holt auf dem geöffneten Bildschirm alles ab, danach in jedem Reiter mit Geschenk."""
    claimed = claim_visible(bot)
    tried: list[Point] = []
    for _ in range(MAX_TABS):
        screen = bot.look()
        badge = _next(screen, tried)
        if badge is None or screen.is_overview() or screen.popup():
            break
        tried.append(badge)
        if bot.tap_point(_icon(badge), wait=2.5):
            claimed += claim_visible(bot)
    return claimed


def run(bot: Bot) -> None:
    tried: list[Point] = []
    claimed = 0
    for _ in range(MAX_ICONS):
        bot.goto_overview()
        badges = [b for b in gift_badges(bot.look()) if b[0] > AFK_CORNER[0] or b[1] < AFK_CORNER[1]]
        badge = next((b for b in badges if not _near(b, tried)), None)
        if badge is None:
            break
        tried.append(badge)
        if not bot.tap_point(_icon(badge), "Battle Modes", wait=4) or bot.look().is_overview():
            log.info("Geschenk bei %s ließ sich nicht öffnen.", badge)
            continue
        bot.save_debug("geschenk")  # so lernen wir die Bildschirme dahinter kennen
        got = _claim_inside(bot)
        log.info("Geschenk bei %s: %d Knöpfe zum Abholen", badge, got)
        if not got:
            bot.save_debug("geschenk_offen")
        claimed += got
    bot.goto_overview()
    if tried:
        bot.note(f"{len(tried)} Geschenke gefunden, {claimed} Mal abgeholt")
    else:
        bot.note("Keine Geschenke in der Hauptansicht")
