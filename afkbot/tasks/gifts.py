"""Geschenke in der Hauptansicht abholen.

Wo etwas bereitliegt, zeigt das Spiel ein rundes orangefarbenes Schild mit einem Paket. Der Bot öffnet
jedes Symbol damit, tippt drinnen nur auf Knöpfe wie "Claim" und schaut auch in Reitern mit demselben
Schild nach. Schilder mit Ausrufezeichen sind nur Hinweise und zählen nicht. Mit einem Preis in der
Nähe tippt er nichts an.

Manche Belohnungen haben keinen Knopf, sie leuchten nur: gelbe Felder mit "Free", die nächste
Belohnung in "Journey's Gift" und erreichte Belohnungen in einer Punkteleiste. In Angeboten leuchtet
auch das, was Geld kostet. Deshalb zählt dort nur ein leuchtendes Feld, auf dem genau "Free" steht.

Zwei Bildschirme sieht er ganz durch: im Noble Path alle Reiter unten (ihre Zahl und Namen wechseln) und in
den zeitlich begrenzten Angeboten alle Seiten.
"""

from __future__ import annotations

import logging
import re
from collections import Counter

import cv2
import numpy as np

from ..bot import WIDTH, Bot, PopupResult
from ..vision import Line, Screen
from .dailies import claim_visible, reached_rewards
from .portraits import HALL_LABELS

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
# Helles Paket auf den Schildern der unteren Heldenreihe, je Zeile 36 Punkte. Auf orangen Karten verschmilzt dort
# das ganze Schild mit dem Bild. Gemessen am 30.12.2026: Paket ab 0,90, alles andere in der Halle bis 0,52.
HERO_GIFT = """
fffffffff fffffffff fffffffff fffffffff ffff9ffff ff800000f fe0000007 fc0000007 f80302007 f80787807 f00f8f807 f00fff807 f007ff007 e001fc007 e07e03f07 c0ffcff87 00ffdff87 00ffdff87 007fcff07 000000007 003fcfe07 001fdfe07 001fcfc07 001fcfc07 001fcfc07 001fcfc07 001fcfc0f 000fcfc0f 000fcfc1f 000fcff9f 00078ff3f 00000fe3f 00003fc7f 0001fe0ff 0000003ff 0000004ff 0000030ff
"""
HERO_GIFT_WIDTH = 36
HERO_GIFT_MATCH = 0.75

# Reiterleiste ganz unten, etwa "Noble Path", "Winter Journal". Gemessen am 29.12.2026: Namen auf Höhe 1846 bis
# 1853, das Schild sitzt 90 bis 109 rechts von der Mitte des Namens.
STRIP = (1835, 1862)
STRIP_TOP = 1700
STRIP_SWIPES = ((900, 1795, 400, 1795), (400, 1795, 900, 1795))
MAX_STRIP = 15
# Begrenzte Angebote: Pfeile links und rechts zum Blättern
ARROWS = {"links": (52, 960), "rechts": (1028, 960)}
MAX_PAGES = 8
HERO_ROWS = (680, 1450)  # Heldenbilder in der Resonating Hall
MAX_HERO_GIFTS = 12
OFFER_ICON_ABOVE = 55  # so weit über dem Countdown sitzt der Geldsack in der Hauptansicht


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


def _bits(rows: str, width: int) -> np.ndarray:
    return np.array([[int(b) for b in f"{int(r, 16):0{width}b}"] for r in rows.split()], np.uint8)


def _gifts_by_shape(hue: np.ndarray, saturation: np.ndarray, value: np.ndarray) -> list[Point]:
    shape = _bits(GIFT_SHAPE, GIFT_WIDTH)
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


def strip_tabs(screen: Screen) -> list[Line]:
    """Namen in der Reiterleiste unten, von links nach rechts."""
    if screen.is_overview():
        return []
    return sorted(
        (ln for ln in screen.lines if STRIP[0] < ln.y < STRIP[1] and ln.x > 200), key=lambda ln: ln.x
    )


def _tab_with_gift(screen: Screen, done: set[str]) -> Line | None:
    badges = [x for x, y in gift_badges(screen) if y > STRIP_TOP]
    tabs = strip_tabs(screen)
    return next((t for t in tabs if t.text not in done and any(60 < x - t.x < 140 for x in badges)), None)


def _claim_strip(bot: Bot) -> int:
    """Geht die Reiterleiste ganz durch und holt in jedem Reiter mit Geschenk ab.

    Nach jedem Tipp verschiebt sich die Leiste. Deshalb merkt er sich die Namen und nicht die Stellen.
    """
    claimed, done = 0, set()
    for swipe in STRIP_SWIPES:
        names = None
        for _ in range(MAX_STRIP):
            screen = bot.look()
            tabs = [t.text for t in strip_tabs(screen)]
            if not tabs:
                return claimed
            if tab := _tab_with_gift(screen, done):
                done.add(tab.text)
                if bot.tap_point((tab.x, tab.y - 60), wait=2.5, sideways=100):
                    got = _claim_page(bot)
                    log.info("Reiter %s: %d Mal abgeholt", tab.text, got)
                    claimed += got
                continue
            if tabs == names:
                break  # hier geht die Leiste nicht weiter
            names = tabs
            bot.device.swipe(*swipe, 600)
            bot.sleep(1.5)
    return claimed


def is_offer(screen: Screen) -> bool:
    """Fenster mit begrenzten Angeboten, etwa "Special Limited Bundle"."""
    return bool(
        screen.find("Tap to exit", contains=True)
        and screen.find("Concludes in", "Limited Bundle", contains=True)
    )


def glittering_free(bot: Bot, screen: Screen) -> Point | None:
    """Das gelbe Feld mit "Free". Es glitzert, deshalb liest er es im blauen Farbkanal."""
    area = screen.image[780:1520, 150:930]
    hue, saturation, value = cv2.split(cv2.cvtColor(area, cv2.COLOR_BGR2HSV))
    yellow = ((hue >= 14) & (hue <= 32) & (saturation > 90) & (value > 225)).astype(np.uint8)
    yellow = cv2.morphologyEx(yellow, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    for x, y, w, h, size in cv2.connectedComponentsWithStats(yellow)[2][1:]:
        if size < 25000 or h < 150:
            continue
        blue = cv2.resize(area[y : y + h, x : x + w, 0], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        for line in bot.reader(cv2.cvtColor(blue, cv2.COLOR_GRAY2BGR)):
            if line.text.strip() == "Free":
                return int(150 + x + line.x / 2), int(780 + y + line.y / 2)
    return None


def _arrow(screen: Screen, side: str) -> bool:
    x, y = ARROWS[side]
    area = screen.image[y - 45 : y + 45, max(0, x - 27) : x + 27]
    return bool((area.min(axis=2) > 215).sum() > 150)


def _claim_offers(bot: Bot) -> int:
    """Blättert durch alle Seiten der Angebote. Ohne Pfeil tippt er dort nicht, das würde sie schließen."""
    for _ in range(MAX_PAGES):
        if not (is_offer(screen := bot.look()) and _arrow(screen, "links")):
            break
        bot.tap(ARROWS["links"], wait=2)
    claimed = 0
    for _ in range(MAX_PAGES):
        claimed += _take_shining(bot) + _take_glittering(bot)
        if not (is_offer(screen := bot.look()) and _arrow(screen, "rechts")):
            break
        bot.tap(ARROWS["rechts"], wait=2)
    return claimed


def _take_glittering(bot: Bot) -> int:
    taken, last = 0, None
    for _ in range(MAX_FREE):
        screen = bot.look()
        point = glittering_free(bot, screen) if is_offer(screen) else None
        if point is None or (last and _near(point, [last])):
            break
        last = point
        if bot.tap_point(point, wait=2.5, sideways=FREE_SIDEWAYS):
            taken += _close_rewards(bot)
    return taken


def _claim_inside(bot: Bot) -> int:
    """Holt auf dem geöffneten Bildschirm alles ab, was es dort gibt."""
    if is_offer(bot.look()):
        return _claim_offers(bot)
    if _in_hall(bot.look()):
        return _claim_heroes(bot)
    claimed = _claim_page(bot)
    return claimed + _claim_strip(bot) if strip_tabs(bot.look()) else claimed


def _in_hall(screen: Screen) -> bool:
    return all(screen.find(label) for label in HALL_LABELS)


def hero_gifts(screen: Screen) -> list[Point]:
    """Schilder mit Paket an den Heldenbildern der Halle."""
    found = [b for b in gift_badges(screen) if HERO_ROWS[0] < b[1] < HERO_ROWS[1]]
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV))
    pale = ((saturation < 165) & (value > 225) & (hue < 40)).astype(np.uint8)
    shape = _bits(HERO_GIFT, HERO_GIFT_WIDTH)
    height, width = shape.shape
    area = pale[slice(*HERO_ROWS)]
    result = cv2.matchTemplate(area * 255, shape * 255, cv2.TM_CCOEFF_NORMED)
    for _ in range(MAX_HERO_GIFTS):
        _, best, _, (x, y) = cv2.minMaxLoc(result)
        if not HERO_GIFT_MATCH <= best <= 1.01:
            break
        point = (x + width // 2, y + height // 2 + HERO_ROWS[0])
        if not _near(point, found):
            found.append(point)
        result[max(0, y - 20) : y + 20, max(0, x - 20) : x + 20] = 0
    return sorted(found, key=lambda p: (p[1], p[0]))


def _claim_heroes(bot: Bot) -> int:
    """Holt in der Resonating Hall bei allen Helden mit Geschenk ab, ohne dazwischen hinauszugehen.

    Vorher ging er nach jedem Helden zur Hauptansicht zurück. Vier Helden dauerten so über zehn Minuten
    (30.12.2026).
    """
    claimed, tried = 0, []
    for _ in range(MAX_HERO_GIFTS):
        badge = next((b for b in hero_gifts(bot.look()) if not _near(b, tried)), None)
        if badge is None:
            break
        tried.append(badge)
        if not bot.tap_point(_icon(badge), *HALL_LABELS, wait=3):
            break
        if len(tried) == 1:
            bot.save_debug("geschenk_held")  # von dieser Seite gibt es noch kein Bild
        if not _in_hall(bot.look()):
            claimed += _claim_page(bot)
        if not _back_to_hall(bot):
            break
    return claimed


def _back_to_hall(bot: Bot) -> bool:
    for _ in range(4):
        screen = bot.look()
        if _in_hall(screen):
            return True
        if screen.is_overview():
            return False
        if close := screen.find("Tap to close", contains=True):
            bot.tap(close, wait=2)
        elif bot.handle_popup(screen) is PopupResult.NONE:
            bot.back(wait=2)
    return _in_hall(bot.look())


def _claim_page(bot: Bot) -> int:
    """Holt auf dieser Seite ab, danach in jedem Reiter mit Geschenk. Die Leiste unten kommt extra dran."""
    claimed = _take_shining(bot) + claim_visible(bot)
    tried: list[Point] = []
    for _ in range(MAX_TABS):
        screen = bot.look()
        if strip_tabs(screen):
            tried += [b for b in gift_badges(screen) if b[1] > STRIP_TOP]
        badge = _next(screen, tried)
        if badge is None or screen.is_overview() or screen.popup():
            break
        tried.append(badge)
        arrow = screen.find("Tap to exit", contains=True) and badge[0] > 1000
        # In Angeboten sitzt das Schild über dem Pfeil zur nächsten Seite.
        if bot.tap_point((badge[0], badge[1] + 62) if arrow else _icon(badge), wait=2.5):
            claimed += _take_shining(bot) + claim_visible(bot)
    return claimed


def _open_offers(bot: Bot) -> int:
    """Der Geldsack mit Countdown links. Er trägt nicht immer ein Schild, auch wenn drinnen etwas frei ist."""
    bot.goto_overview()
    timers = (ln for ln in bot.look().lines if ln.x < 200 and 400 < ln.y < 700)
    timer = next((ln for ln in timers if re.fullmatch(r"\d{1,3}:\d{2}:\d{2}", ln.text.strip())), None)
    if timer is None:
        return 0
    if not bot.tap_point((timer.x, timer.y - OFFER_ICON_ABOVE), "Battle Modes", wait=4):
        return 0
    bot.save_debug("angebote")
    return _claim_offers(bot) if is_offer(bot.look()) else 0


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
    if offers := _open_offers(bot):
        bot.note(f"{offers} Mal etwas Kostenloses in den begrenzten Angeboten abgeholt")
    bot.goto_overview()
    if visits:
        bot.note(f"{len(visits)} Geschenke gefunden, {claimed} Mal abgeholt")
    else:
        bot.note("Keine Geschenke in der Hauptansicht")
