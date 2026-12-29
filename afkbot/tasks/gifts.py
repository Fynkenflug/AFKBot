"""Geschenke in der Hauptansicht abholen.

Wo etwas bereitliegt, zeigt das Spiel ein rundes orangefarbenes Schild mit einem Paket. Der Bot öffnet
jedes Symbol damit, tippt drinnen nur auf Knöpfe wie "Claim" und schaut auch in Reitern mit demselben
Schild nach. Schilder mit Ausrufezeichen sind nur Hinweise und zählen nicht. Mit einem Preis in der
Nähe tippt er nichts an.

Manche Belohnungen haben keinen Knopf, sie leuchten nur: gelbe Felder mit "Free", die nächste
Belohnung in "Journey's Gift" und erreichte Belohnungen in einer Punkteleiste. In Angeboten leuchtet
auch das, was Geld kostet. Deshalb zählt dort nur ein leuchtendes Feld, auf dem genau "Free" steht.
"""

from __future__ import annotations

import logging
import re
from collections import Counter

import cv2
import numpy as np

from ..bot import WIDTH, Bot, PopupResult
from ..vision import Screen
from .dailies import claim_visible, reached_rewards

log = logging.getLogger("afkbot")

# Das Schild sitzt oben rechts auf dem Symbol.
ICON_FROM_BADGE = (-37, 30)
# Truhe und Sanduhr hinter "AFK Progress" holt die Aufgabe "belohnungen".
AFK_CORNER = (220, 1740)
MAX_ICONS = 8
MAX_TABS = 6
MAX_FREE = 10
MAX_VISITS = 4  # so oft öffnet er dasselbe Symbol, solange er dort etwas bekommt
Point = tuple[int, int]

# Orange Fläche eines Schilds mit Paket, je Zeile 42 Punkte. Damit findet der Bot es auch auf orangem Grund,
# wo es mit dem Bild dahinter verschmilzt. Gemessen am 29.12.2026: Pakete ab 0,69, Ausrufezeichen bis 0,58.
GIFT_SHAPE = """
00000000000 00000000000 00000000000 0000fffffc0 0001ffffff0 0007ffffff0 001fffffff8 003fffffff8 007fffffff8 007fe7f3ff8 00ffc3e1ff8 01ff81c0ff8 01ff00007f8 03ff8000ff8 03ffe003ff8 03fffc1fff8 03f000800f8 07f00080078 07e00080078 07f00080078 07f000800f8 07f800800f8 07fc00803f8 07fe00803f8 07fe00803f8 07fe00803f8 07fe00803f8 07fe00803f8 03fe00807f8 03fe00807f8 03ff00807f8 03ff00807f0 01ff00807f0 01ff0080370 00ff0080060 00ff81c0060 007fffc00c0 007fff001c0 003ff000780 001fe001f00 0007e00fc00 0001ffff000 00003ffe000 00000fc0000 00000000000 00000000000
"""
GIFT_WIDTH = 42
GIFT_MATCH = 0.64
FREE_SIDEWAYS = 300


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
    found += [p for p in _gifts_by_shape(hue, saturation, value) if not _near(p, found)]
    return sorted(found, key=lambda p: (p[1], p[0]))


def _gifts_by_shape(hue: np.ndarray, saturation: np.ndarray, value: np.ndarray) -> list[Point]:
    shape = np.array([[int(b) for b in f"{int(r, 16):0{GIFT_WIDTH}b}"] for r in GIFT_SHAPE.split()], np.uint8)
    orange = ((hue >= 4) & (hue <= 20) & (saturation > 170) & (value > 200)).astype(np.uint8)
    result = cv2.matchTemplate(orange * 255, shape * 255, cv2.TM_CCOEFF_NORMED)
    height, width = shape.shape
    found = []
    while len(found) < 20:
        _, best, _, (x, y) = cv2.minMaxLoc(result)
        if not GIFT_MATCH <= best <= 1.01:
            break
        found.append((x + width // 2, y + height // 2))
        result[max(0, y - 25) : y + 25, max(0, x - 25) : x + 25] = 0
    return found


def _near(point: Point, others: list[Point]) -> bool:
    return any(abs(point[0] - x) < 40 and abs(point[1] - y) < 40 for x, y in others)


def _next(screen: Screen, tried: list[Point]) -> Point | None:
    return next((p for p in gift_badges(screen) if not _near(p, tried)), None)


def _icon(badge: Point) -> Point:
    if badge[0] < 60:  # ganz am linken Rand sitzt das Schild links auf dem Symbol
        return badge[0] + 39, badge[1] + 45
    return badge[0] + ICON_FROM_BADGE[0], badge[1] + ICON_FROM_BADGE[1]


def free_offers(screen: Screen) -> list[Point]:
    """Leuchtende Felder mit "Free". Gesperrte sind weiß, abgeholte grau.

    Auf dem "Free Newbie Bundle" ist das Feld selbst weiß, dafür trägt die Karte ein Schild mit Paket.
    """
    found = []
    badges = gift_badges(screen)
    for line in screen.find_all("Free"):
        if line.text.strip() != "Free" or line.x < 150 or line.y < 200:
            continue
        glow = screen.image[line.y - 110 : line.y - 55, line.x - 140 : line.x - 90]
        hue, saturation, value = np.median(cv2.cvtColor(glow, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0)
        marked = any(90 < x - line.x < 210 and 170 < line.y - y < 270 for x, y in badges)
        if marked or (16 <= hue <= 32 and saturation > 120 and value > 225):
            found.append((line.x, line.y))
    return found


def event_points(screen: Screen) -> list[Point]:
    """Erreichte Belohnungen in der Punkteleiste von "Dreamdelve", die noch nicht abgeholt sind."""
    if not screen.find("Dreamdelve", region=(0, 0, 0.6, 0.06), contains=True):
        return []
    numbers = [(int(ln.text), ln) for ln in screen.lines if re.fullmatch(r"\d{1,4}", ln.text)]
    own = next(((n, ln.y) for n, ln in numbers if ln.x < 140 and 560 < ln.y < 700), None)
    if own is None:
        return []
    found = []
    for need, line in numbers:
        if need > own[0] or line.x < 140 or abs(line.y - own[1]) > 20:
            continue
        card = cv2.cvtColor(
            screen.image[line.y - 138 : line.y - 53, line.x - 30 : line.x + 30], cv2.COLOR_BGR2HSV
        )
        if not 60 < np.median(card[:, :, 0]) < 90:  # grün mit Haken: schon abgeholt
            found.append((line.x, line.y - 95))
    return found


def next_day(screen: Screen) -> list[Point]:
    """Das oberste Feld mit "Day" in "Journey's Gift". Abgeholte Tage zeigen nur einen Haken."""
    if not screen.find("Journey's Gift", region=(0, 0, 1, 0.08), contains=True):
        return []
    days = [ln.y for ln in screen.lines if ln.x < 180 and re.match(r"Day\b", ln.text)]
    return [(230, min(days) + 45)] if days else []


def login_heroes(screen: Screen) -> list[Point]:
    """Helden mit "Obtainable" in "Get Free Heroes". Einen Knopf gibt es dort nicht."""
    if not screen.find("Get Free Heroes", region=(0, 0, 1, 0.15), contains=True):
        return []
    return [(ln.x, ln.y + 110) for ln in screen.find_all("Obtainable")]


def _shining(screen: Screen) -> list[Point]:
    daily = reached_rewards(screen) if screen.find("Daily Quests", region=(0, 0, 1, 0.1)) else []
    return [*free_offers(screen), *event_points(screen), *next_day(screen), *login_heroes(screen), *daily]


def _take_shining(bot: Bot) -> int:
    """Tippt an, was leuchtet, und schließt das Belohnungsfenster. Jede Stelle nur einmal."""
    taken, tried = _close_rewards(bot), []
    for _ in range(MAX_FREE):
        screen = bot.look()
        point = next((p for p in _shining(screen) if p not in tried), None)
        if point is None or screen.popup():
            break
        tried.append(point)
        hero = point in login_heroes(screen)
        # Links im Laden heißt ein Reiter "Purchase". Bei "Free" zählt deshalb nur ein Preis auf derselben Karte.
        sideways = FREE_SIDEWAYS if point in free_offers(screen) else WIDTH
        if bot.tap_point(point, wait=2.5, sideways=sideways):
            got = _close_rewards(bot)
            if hero:
                got = max(got, _close_new_hero(bot))
            taken += got
    return taken


def _close_new_hero(bot: Bot) -> int:
    """Nach dem Abholen stellt das Spiel den Helden vielleicht erst vor. 1, wenn etwas aufging."""
    for count in range(4):
        screen = bot.look()
        if login_heroes(screen) or screen.find("Get Free Heroes", region=(0, 0, 1, 0.15), contains=True):
            return min(count, 1)
        if count == 0:
            bot.save_debug("neuer_held", screen)  # davon gibt es noch kein Bild
        if not bot.tap_text("Tap to", contains=True, timeout=2) and bot.handle_popup() is PopupResult.NONE:
            bot.back(wait=2)
    return 1


def _close_rewards(bot: Bot) -> int:
    """Manche Geschenke gibt es schon beim Öffnen. Das Fenster davor verdeckt sonst alles andere.

    Nach einem kostenlosen Paket im Laden steht dort "Successfully Purchased" (29.12.2026).
    """
    for count in range(3):
        screen = bot.look()
        if not screen.find("Rewards Obtained", "Successfully Purchased", contains=True):
            return count
        close = screen.find("Tap to close", contains=True)
        bot.tap(close or (540, 1812), wait=2)
    return 3


def _claim_inside(bot: Bot) -> int:
    """Holt auf dem geöffneten Bildschirm alles ab, danach in jedem Reiter mit Geschenk."""
    claimed = _take_shining(bot) + claim_visible(bot)
    tried: list[Point] = []
    for _ in range(MAX_TABS):
        screen = bot.look()
        badge = _next(screen, tried)
        if badge is None or screen.is_overview() or screen.popup():
            break
        tried.append(badge)
        arrow = screen.find("Tap to exit", contains=True) and badge[0] > 1000
        # In Angeboten sitzt das Schild über dem Pfeil zur nächsten Seite.
        if bot.tap_point((badge[0], badge[1] + 62) if arrow else _icon(badge), wait=2.5):
            claimed += _take_shining(bot) + claim_visible(bot)
    return claimed


def run(bot: Bot) -> None:
    tried: list[Point] = []
    visits: Counter = Counter()
    claimed = 0
    for _ in range(MAX_ICONS + MAX_VISITS):
        bot.goto_overview()
        badges = [b for b in gift_badges(bot.look()) if b[0] > AFK_CORNER[0] or b[1] < AFK_CORNER[1]]
        badge = next((b for b in badges if not _near(b, tried)), None)
        if badge is None:
            break
        visits[badge] += 1
        if not bot.tap_point(_icon(badge), "Battle Modes", wait=4) or bot.look().is_overview():
            tried.append(badge)
            log.info("Geschenk bei %s ließ sich nicht öffnen.", badge)
            continue
        bot.save_debug("geschenk")  # so lernen wir die Bildschirme dahinter kennen
        got = _claim_inside(bot)
        log.info("Geschenk bei %s: %d Mal abgeholt", badge, got)
        if not got or visits[badge] >= MAX_VISITS:
            tried.append(badge)
        if not got:
            bot.save_debug("geschenk_offen")
        claimed += got
    bot.goto_overview()
    if visits:
        bot.note(f"{len(visits)} Geschenke gefunden, {claimed} Mal abgeholt")
    else:
        bot.note("Keine Geschenke in der Hauptansicht")
