"""Truhen auf der Karte einsammeln.

Idee von MarmeladenSoos: Karte öffnen, hineinzoomen, eine Truhe antippen und dann den Schuh. Die Figur
läuft von selbst hin. Gezoomt ist nur ein Teil der Karte zu sehen. Deshalb sucht der Bot von der Figur
aus Runde um Runde weiter außen und fängt nach jeder Truhe am neuen Standort wieder an.
Texte und Positionen stammen aus dem echten Spiel vom 25.12.2026.
"""

from __future__ import annotations

import logging
import re

import cv2
import numpy as np

from ..bot import PRICE, Bot, PopupResult
from ..errors import BotError
from ..vision import Screen, matches
from .story import MOVING, TELEPORT_QUESTION, USE, USE_LABEL, change, usable

log = logging.getLogger("afkbot")

Point = tuple[int, int]
MINIMAP = (905, 170)
# Oben links steht in der Hauptansicht "1st Purchase" auf gleicher Höhe, 680 Punkte entfernt.
MINIMAP_SIDEWAYS = 400
ON_MAP = "Exploration Progress"
TITLE = (0, 0, 0.45, 0.06)
MIDDLE = (540, 900)
POSITION = re.compile(r"^\d{1,4}\s*[;:]\s*\d{1,4}$")  # steht ungezoomt unter der eigenen Figur
# Regler zum Zoomen. Erst weit genug hineingezoomt zeigt die Karte die goldenen Truhen.
SLIDER_X, SLIDER = 1019, (590, 1185)
ZOOM, ZOOM_IN = 891, (1019, 545)
# Hier liegt kein Knopf über der Karte. Links, rechts und unten sind welche.
AREA = (110, 510, 910, 1410)  # links, oben, rechts, unten
VIEW = (60, 440, 980, 1490)  # etwas größer, um das Verschieben zu messen
STEP_X, STEP_Y = 600, 600  # etwas kleiner als AREA, damit am Rand keine Truhe fehlt
RINGS = 4
NEAR = 60  # so genau genügt es beim Verschieben
PATCH = 70  # so viel Karte um eine Truhe herum merkt sich der Bot, um sie wiederzuerkennen
MAX_WALK = 150
MAX_STANDING = 5
MAX_FAILURES = 3


def map_chests(screen: Screen) -> list[Point]:
    """Goldene Truhen auf der Karte. Braune mit Hörnern und Level sind Gegner und zählen nicht."""
    left, top, right, bottom = AREA
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV))
    gold = ((hue >= 15) & (hue <= 26) & (saturation > 130) & (value > 190)).astype(np.uint8)
    gold = cv2.morphologyEx(gold, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    found = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(gold)[2][1:]:
        center = int(x + w // 2), int(y + h // 2)
        inside = left <= center[0] <= right and top <= center[1] <= bottom
        if inside and 34 <= w <= 48 and 24 <= h <= 38 and area > 0.6 * w * h:
            found.append(center)
    return sorted(found, key=lambda p: np.hypot(p[0] - MIDDLE[0], p[1] - MIDDLE[1]))


def shoe(screen: Screen) -> Point | None:
    """Über einer angetippten Truhe stehen zwei weiße Knöpfe: links die Lupe, rechts der Schuh."""
    if screen.find("Chest", contains=True) is None:
        return None
    white = (screen.image.min(axis=2) > 205).astype(np.uint8)
    buttons = [
        (int(x + w // 2), int(y + h // 2))
        for x, y, w, h, _ in cv2.connectedComponentsWithStats(white)[2][1:]
        if 100 <= w <= 128 and 100 <= h <= 128 and y < 1500
    ]
    if len(buttons) != 2 or abs(buttons[0][1] - buttons[1][1]) > 15:
        return None
    return max(buttons)


def zoom_knob(screen: Screen) -> int | None:
    """Höhe des weißen Punkts auf dem Regler. Darunter ist die Linie hell, aber schmal."""
    top, bottom = SLIDER
    strip = screen.image[top:bottom, SLIDER_X - 9 : SLIDER_X + 10].min(axis=2) > 200
    rows = np.flatnonzero(strip.all(axis=1))
    return top + int(rows.mean()) if len(rows) else None


def _gray(screen: Screen) -> np.ndarray:
    return cv2.cvtColor(screen.image, cv2.COLOR_BGR2GRAY)


def moved(before: Screen, after: Screen, dx: int, dy: int) -> Point:
    """Wie weit die Karte nach einem Wischen um (dx, dy) wirklich verschoben ist."""
    x, y, half = MIDDLE[0] - dx // 2, MIDDLE[1] - dy // 2, 120
    patch = _gray(before)[y - half : y + half, x - half : x + half]
    left, top, right, bottom = VIEW
    if patch.std() > 3:
        found = cv2.matchTemplate(_gray(after)[top:bottom, left:right], patch, cv2.TM_CCOEFF_NORMED)
        _, score, _, best = cv2.minMaxLoc(found)
        if score > 0.7:
            return best[0] + left + half - x, best[1] + top + half - y
    # Auf leerer Fläche ist nichts wiederzuerkennen, dann zählt nur, ob sich etwas geändert hat.
    return (dx, dy) if change(before, after) > 2 else (0, 0)


def spiral(rings: int) -> list[Point]:
    """Felder rund um die Mitte, die nächsten zuerst und reihum, damit die Wege kurz bleiben."""
    x = y = 0
    fields = [(0, 0)]
    for ring in range(1, rings + 1):
        x, y = ring, ring - 1
        fields.append((x, y))
        for sx, sy, count in ((0, -1, 2 * ring - 1), (-1, 0, 2 * ring), (0, 1, 2 * ring), (1, 0, 2 * ring)):
            for _ in range(count):
                x, y = x + sx, y + sy
                fields.append((x, y))
    return fields


def _drag(bot: Bot, start: Point, end: Point) -> None:
    bot.device.swipe(*start, *end, 900)
    bot.sleep(1.2)


class View:
    """Der sichtbare Ausschnitt der Karte. Merkt sich, wie weit er verschoben ist und wo Ränder sind."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.screen = bot.look()
        self.here = [0, 0]
        self.seen: list[Point] = []
        self.low, self.high = [-(10**6)] * 2, [10**6] * 2

    def show(self, goal: Point) -> bool:
        """Verschiebt die Karte zum Ziel, höchstens bis zum Rand. False: Dort war er schon."""
        for _ in range(3 * RINGS):
            # Ziele jenseits des Rands rücken an den Rand, sonst bliebe dort ein Streifen ungesehen.
            x, y = (min(max(goal[i], self.low[i]), self.high[i]) for i in (0, 1))
            if any(abs(x - a) < NEAR and abs(y - b) < NEAR for a, b in self.seen):
                return False
            way = x - self.here[0], y - self.here[1]
            if max(map(abs, way)) < NEAR:
                break
            step = [int(np.clip(w, -s, s)) for w, s in zip(way, (STEP_X, STEP_Y), strict=True)]
            shift = self._pan(*step)
            for i in (0, 1):
                self.here[i] += shift[i]
                if abs(step[i]) >= NEAR and abs(shift[i]) < abs(step[i]) - NEAR:
                    # Weiter geht es in diese Richtung nicht.
                    (self.high if step[i] > 0 else self.low)[i] = self.here[i]
        self.seen.append((self.here[0], self.here[1]))
        return True

    def _pan(self, dx: int, dy: int) -> Point:
        """Zeigt den Ausschnitt um (dx, dy) weiter. Dafür wandert die Karte in die Gegenrichtung."""
        x, y = MIDDLE
        _drag(self.bot, (x + dx // 2, y + dy // 2), (x - dx // 2, y - dy // 2))
        before, self.screen = self.screen, self.bot.look()
        if self.screen.find(ON_MAP, contains=True) is None:
            self.bot.save_debug("truhen_karte", self.screen)
            raise BotError("Beim Suchen ist die Karte zugegangen")
        shift = moved(before, self.screen, -dx, -dy)
        return -shift[0], -shift[1]


class Hunt:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.end = bot.clock() + bot.config["truhen"]["max_minuten"] * 60
        self.tried: list[np.ndarray] = []
        self.opened = self.failures = 0

    def run(self) -> str:
        limit = self.bot.config["truhen"]["anzahl"]
        while self.bot.clock() < self.end:
            self._open_map()
            chest = self._search()
            if chest is None:
                return (
                    "Zeit ist um"
                    if self.bot.clock() >= self.end
                    else "Keine weitere Truhe in der Nähe gefunden"
                )
            if self._fetch(chest):
                self.opened += 1
                self.failures = 0
                if limit and self.opened >= limit:
                    return "Eingestellte Anzahl erreicht"
            else:
                self.failures += 1
                self.bot.save_debug("truhe_nicht_erreicht")
                if self.failures >= MAX_FAILURES:
                    return f"{MAX_FAILURES} Truhen hintereinander nicht erreicht"
        return "Zeit ist um"

    # ---- Karte ----

    def _open_map(self) -> None:
        bot = self.bot
        bot.goto_overview()
        bot.tap_point(MINIMAP, "Battle Modes", wait=2.5, sideways=MINIMAP_SIDEWAYS)
        if bot.wait_for(ON_MAP, contains=True, timeout=10) is None:
            bot.save_debug("truhen_karte")
            raise BotError("Die Karte hat sich nicht geöffnet")
        self._center_player()
        self._zoom()

    def _center_player(self) -> None:
        """Gezoomt wird zur Mitte hin, also kommt vorher die eigene Figur dorthin."""
        me = next((ln for ln in self.bot.look().lines if POSITION.match(ln.text.strip())), None)
        if me is None or not (60 < me.x < 980 and 440 < me.y < 1500):
            return
        _drag(self.bot, (me.x, me.y - 40), MIDDLE)

    def _zoom(self) -> None:
        bot = self.bot
        for attempt in range(10):
            knob = zoom_knob(bot.look())
            if knob is None:
                break
            if abs(knob - ZOOM) <= 40:
                return
            if attempt < 2 or knob < ZOOM:
                _drag(self.bot, (SLIDER_X, knob), (SLIDER_X, ZOOM))
            else:
                bot.tap_point(ZOOM_IN, ON_MAP)
        bot.save_debug("truhen_zoom")
        raise BotError("Die Karte lässt sich nicht zoomen")

    def _search(self) -> Point | None:
        """Sucht Ausschnitt für Ausschnitt, bis eine neue Truhe zu sehen ist."""
        view = View(self.bot)
        for x, y in spiral(RINGS):
            if not view.show((x * STEP_X, y * STEP_Y)):
                continue
            for chest in map_chests(view.screen):
                if not self._known(view.screen, chest):
                    return chest
            if self.bot.clock() >= self.end:
                break
        self.bot.save_debug("truhen_ende", view.screen)
        return None

    def _known(self, screen: Screen, chest: Point) -> bool:
        """Erkennt eine schon versuchte Truhe an der Karte drum herum, denn alle Truhen sehen gleich aus."""
        x, y = chest
        size = PATCH + 8
        around = _gray(screen)[y - size : y + size, x - size : x + size]
        mask = np.ones((2 * PATCH, 2 * PATCH), np.uint8)
        mask[PATCH - 28 : PATCH + 28, PATCH - 32 : PATCH + 32] = 0
        for patch in self.tried:
            score = cv2.matchTemplate(around, patch, cv2.TM_CCOEFF_NORMED, mask=mask)
            if np.nan_to_num(score, nan=0.0, posinf=0.0, neginf=0.0).max() > 0.8:
                return True
        return False

    # ---- Hinlaufen und öffnen ----

    def _fetch(self, chest: Point) -> bool:
        bot = self.bot
        x, y = chest
        # Jede Truhe nur einmal, auch wenn sie danach noch auf der Karte steht.
        self.tried.append(_gray(bot.look())[y - PATCH : y + PATCH, x - PATCH : x + PATCH])
        if not bot.tap_point(chest, ON_MAP):
            return False
        button = bot.wait_until(shoe, timeout=4)
        if button is None or not bot.tap_point(button, "Chest", wait=3):
            log.info("Bei dieser Truhe gibt es keinen Schuh.")
            return False
        log.info("Laufe zur Truhe.")
        return self._arrive() and self._open()

    def _arrive(self) -> bool:
        """Wartet, bis die Figur steht und der Knopf zum Öffnen da ist."""
        bot = self.bot
        end = bot.clock() + MAX_WALK
        standing, last = 0, bot.look()
        while bot.clock() < end:
            bot.sleep(1)
            now = bot.look()
            if popup := now.popup():
                free = not popup.icon and not PRICE.search(popup.text)
                if free and matches(popup.text, TELEPORT_QUESTION + "?"):
                    log.info("Teleportiere zum nächsten Wegstein.")
                    bot.tap(popup.confirm, wait=8)
                elif bot.handle_popup(now) is PopupResult.COSTS:
                    return False
                standing = 0
            elif not now.is_overview():
                standing = standing + 1 if now.find(ON_MAP, contains=True) else 0
            elif change(last, now) > MOVING:
                standing = 0
            elif usable(now):
                # Am Knopf einer Figur oder eines Gegners steht ein Text, an der Truhe nicht.
                if not now.find_all("", region=USE_LABEL, contains=True):
                    return True
                standing += 1
            else:
                standing += 1
            if standing >= MAX_STANDING:
                return False
            last = now
        return False

    def _open(self) -> bool:
        bot = self.bot
        if not bot.tap_point(USE, "Battle Modes", wait=3):
            return False
        after = bot.look()
        if self.opened == 0:
            bot.save_debug("truhe_offen", after)
        reward = after.find("Tap to", contains=True) is not None
        bot.goto_overview()
        if reward or not usable(bot.look()):
            log.info("Truhe geöffnet")
            return True
        return False


def run(bot: Bot) -> None:
    hunt = Hunt(bot)
    try:
        reason = hunt.run()
    finally:
        bot.note(f"{hunt.opened} Truhen geöffnet, {len(hunt.tried) - hunt.opened} nicht")
    bot.goto_overview()
    bot.note(reason)
