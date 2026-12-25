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
from ..vision import Popup, Screen, matches
from .story import JOYSTICK, MOVING, TELEPORT_QUESTION, USE, USE_LABEL, change, usable

log = logging.getLogger("afkbot")

Point = tuple[int, int]
MINIMAP = (905, 170)
# Oben links steht in der Hauptansicht "1st Purchase" auf gleicher Höhe, 680 Punkte entfernt.
MINIMAP_SIDEWAYS = 400
ERAS = ("Veil of", "Peaks of", "Memories")  # Knöpfe unten auf der Karte
ARROW = (104, 1794)  # weißer Pfeil unten links, schließt die Karte
TITLE = (0, 0, 0.6, 0.06)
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
MAX_STANDING = 4
MAX_TRIES = 2  # so oft versucht er dieselbe Truhe
MAX_FAILURES = 5
# Auf der kleinen Karte oben rechts steht die Figur in der Mitte. Truhen sind dort gut 18 Punkte breit.
MINI_ME, MINI_RADIUS = (915, 170), 120
MAX_PUSHES = 8
BUTTON_GAP = 142  # Abstand zwischen Lupe und Schuh


def on_map(screen: Screen) -> bool:
    """Am Bild erkannt, denn der Text oben links liegt oft über Ortsnamen und ist dann nicht lesbar."""
    x, y = ARROW
    arrow = screen.image[y - 60 : y + 60, x - 74 : x + 76].min(axis=2) > 205
    return bool(arrow.mean() > 0.8) and zoom_knob(screen) is not None


def _gold(image: np.ndarray, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """Goldene Balken, mindestens so breit und hoch. Die kleinen Funkelsterne fallen dabei weg."""
    hue, saturation, value = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2HSV))
    gold = ((hue >= 15) & (hue <= 26) & (saturation > 130) & (value > 190)).astype(np.uint8)
    bars = cv2.morphologyEx(gold, cv2.MORPH_OPEN, np.ones((height, width), np.uint8))
    return [tuple(int(v) for v in row[:4]) for row in cv2.connectedComponentsWithStats(bars)[2][1:]]


def map_chests(screen: Screen) -> list[Point]:
    """Goldene Truhen auf der Karte, erkannt am Deckel.

    Oft stehen Funkelsterne oder eine zweite Truhe direkt daran. Braune Truhen mit Hörnern und Level
    gehören zu Gegnern und zählen nicht.
    """
    left, top, right, bottom = AREA
    found = []
    for x, y, w, h in _gold(screen.image, 29, 6):
        center = x + w // 2, y + 14
        inside = left <= center[0] <= right and top <= center[1] <= bottom
        # Der untere Rand derselben Truhe ist schmaler als der Deckel und zählt nicht noch einmal.
        same = any(abs(center[0] - fx) < 15 and abs(center[1] - fy) < 35 for fx, fy in found)
        if inside and 30 <= w <= 46 and 9 <= h <= 18 and not same:
            found.append(center)
    return sorted(found, key=lambda p: np.hypot(p[0] - MIDDLE[0], p[1] - MIDDLE[1]))


def minimap_chest(screen: Screen) -> Point | None:
    """Richtung zur nächsten Truhe auf der kleinen Karte, von der Figur aus gesehen."""
    x, y = MINI_ME
    part = screen.image[y - MINI_RADIUS : y + MINI_RADIUS, x - MINI_RADIUS : x + MINI_RADIUS]
    ways = [
        (bx + w // 2 - MINI_RADIUS, by + h // 2 - MINI_RADIUS)
        for bx, by, w, h in _gold(part, 13, 3)
        if w <= 40 and h <= 24
    ]
    # Am Rand liegen das Geschenk und der Knopf für Tag und Nacht.
    ways = [w for w in ways if np.hypot(*w) < MINI_RADIUS - 10]
    return min(ways, key=lambda w: np.hypot(*w), default=None)


def shoe(screen: Screen) -> Point | None:
    """Über einer angetippten Truhe stehen zwei weiße Knöpfe: links die Lupe, rechts der Schuh.

    Gesucht wird ihr weißer Rand. Große Gebietsnamen auf der Karte stören dabei nicht.
    """
    if screen.find("Chest", contains=True) is None:
        return None
    white = (screen.image[:1500].min(axis=2) > 205).astype(np.float32)
    white = cv2.resize(white, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    rows, columns = np.mgrid[-28:29, -28:29]
    ring = ((np.hypot(rows, columns) > 23) & (np.hypot(rows, columns) < 27)).astype(np.float32)
    round_ = cv2.filter2D(white, -1, ring / ring.sum(), borderType=cv2.BORDER_CONSTANT)
    gap = BUTTON_GAP // 2
    both = np.minimum(round_[:, :-gap], round_[:, gap:])
    _, score, _, (x, y) = cv2.minMaxLoc(both)
    return (2 * (x + gap), 2 * y) if score > 0.85 else None


def zoom_knob(screen: Screen) -> int | None:
    """Höhe des weißen Punkts auf dem Regler. Darunter ist die Linie hell, aber schmal."""
    top, bottom = SLIDER
    strip = screen.image[top:bottom, SLIDER_X - 9 : SLIDER_X + 10].min(axis=2) > 200
    rows = np.flatnonzero(strip.all(axis=1))
    return top + int(rows.mean()) if len(rows) else None


def chest_icon(screen: Screen) -> bool:
    """Auf dem Knopf ist eine Truhe: links und rechts gleich, mit heller Fuge zwischen Deckel und Kasten.

    Figuren haben am selben Knopf andere Zeichen, zum Beispiel Karten und eine Flasche.
    """
    x, y = USE
    rows, columns = np.mgrid[-60:61, -60:61]
    dark = screen.image[y - 60 : y + 61, x - 60 : x + 61].max(axis=2) < 170
    dark &= np.hypot(rows, columns) < 58
    either = (dark | dark[:, ::-1]).sum()
    if either < 1500 or (dark & dark[:, ::-1]).sum() < 0.65 * either:
        return False
    per_row = dark.sum(axis=1)
    gap = per_row[58:74].min() <= 2
    return bool(gap and per_row[30:58].max() > 40 and per_row[74:100].max() > 40)


def can_open(screen: Screen) -> bool:
    """Am Knopf einer Figur oder eines Gegners steht meist ein Text, an der Truhe nicht."""
    label = screen.find_all("", region=USE_LABEL, contains=True)
    return screen.is_overview() and usable(screen) and chest_icon(screen) and not label


def _zoomed(screen: Screen) -> bool:
    knob = zoom_knob(screen)
    return knob is not None and abs(knob - ZOOM) <= 40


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
    bot.sleep(0.9)


class View:
    """Der sichtbare Ausschnitt der Karte. Merkt sich, wie weit er verschoben ist und wo Ränder sind."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.screen = bot.glance()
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
        before, self.screen = self.screen, self.bot.glance()
        if not on_map(self.screen):
            self.bot.save_debug("truhen_karte", self.screen)
            raise BotError("Beim Suchen ist die Karte zugegangen")
        shift = moved(before, self.screen, -dx, -dy)
        return -shift[0], -shift[1]


class Hunt:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.end = bot.clock() + bot.config["truhen"]["max_minuten"] * 60
        self.tried: list[list] = []  # Karte um jede versuchte Truhe und die Zahl der Versuche
        self.opened = self.failures = 0

    def run(self) -> str:
        limit = self.bot.config["truhen"]["anzahl"]
        while self.bot.clock() < self.end:
            self._open_map()
            found = self._search()
            if found is None:
                return (
                    "Zeit ist um"
                    if self.bot.clock() >= self.end
                    else "Keine weitere Truhe in der Nähe gefunden"
                )
            if self._fetch(*found):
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

    def leave_map(self) -> None:
        """Schließt die Karte mit dem Pfeil.

        Ist noch eine Truhe ausgewählt, kam der Bot mit "Zurück" nicht heraus (25.12.2026).
        """
        for _ in range(6):
            if not on_map(self.bot.glance()):
                return
            self.bot.tap(ARROW, wait=1.2)

    def _wait_for_map(self) -> bool:
        for _ in range(20):
            if on_map(self.bot.glance()):
                self.bot.sleep(0.8)  # die Karte baut sich noch auf
                return True
            self.bot.sleep(0.5)
        return False

    def _open_map(self) -> None:
        bot = self.bot
        self.leave_map()
        bot.goto_overview()
        bot.tap_point(MINIMAP, "Battle Modes", wait=1, sideways=MINIMAP_SIDEWAYS)
        if not self._wait_for_map():
            bot.save_debug("truhen_karte")
            raise BotError("Die Karte hat sich nicht geöffnet")
        # Das Spiel merkt sich den Zoom und zeigt dann gleich die Umgebung der Figur.
        if not _zoomed(bot.glance()):
            self._center_player()
            self._zoom()

    def _center_player(self) -> None:
        """Gezoomt wird zur Mitte hin, also kommt vorher die eigene Figur dorthin."""
        me = next((ln for ln in self.bot.look().lines if POSITION.match(ln.text.strip())), None)
        if me and 60 < me.x < 980 and 440 < me.y < 1500:
            _drag(self.bot, (me.x, me.y - 40), MIDDLE)

    def _zoom(self) -> None:
        bot = self.bot
        for attempt in range(10):
            screen = bot.glance()
            knob = zoom_knob(screen)
            if knob is None:
                break
            if _zoomed(screen):
                return
            if attempt < 2 or knob < ZOOM:
                _drag(bot, (SLIDER_X, knob), (SLIDER_X, ZOOM))
            else:
                bot.tap_point(ZOOM_IN, *ERAS)
        bot.save_debug("truhen_zoom")
        raise BotError("Die Karte lässt sich nicht zoomen")

    def _search(self) -> tuple[Screen, Point] | None:
        """Sucht Ausschnitt für Ausschnitt, bis eine neue Truhe zu sehen ist."""
        view = View(self.bot)
        for x, y in spiral(RINGS):
            if not view.show((x * STEP_X, y * STEP_Y)):
                continue
            for chest in map_chests(view.screen):
                entry = self._known(view.screen, chest)
                if entry is None or entry[1] < MAX_TRIES:
                    return view.screen, chest
            if self.bot.clock() >= self.end:
                break
        self.bot.save_debug("truhen_ende", view.screen)
        return None

    def _known(self, screen: Screen, chest: Point) -> list | None:
        """Erkennt eine schon versuchte Truhe an der Karte drum herum, denn alle Truhen sehen gleich aus."""
        x, y = chest
        size = PATCH + 8
        around = _gray(screen)[y - size : y + size, x - size : x + size]
        mask = np.ones((2 * PATCH, 2 * PATCH), np.uint8)
        mask[PATCH - 28 : PATCH + 28, PATCH - 32 : PATCH + 32] = 0
        for entry in self.tried:
            score = cv2.matchTemplate(around, entry[0], cv2.TM_CCOEFF_NORMED, mask=mask)
            if np.nan_to_num(score, nan=0.0, posinf=0.0, neginf=0.0).max() > 0.8:
                return entry
        return None

    # ---- Hinlaufen und öffnen ----

    def _fetch(self, view: Screen, chest: Point) -> bool:
        bot = self.bot
        x, y = chest
        entry = self._known(view, chest)
        if entry is None:
            entry = [_gray(view)[y - PATCH : y + PATCH, x - PATCH : x + PATCH], 0]
            self.tried.append(entry)
        entry[1] += 1
        bot.tap(chest, wait=1)
        for _ in range(3):
            screen = bot.look()
            if button := shoe(screen):
                break
            bot.sleep(0.5)
        if button is None or bot.price_near(screen, button):
            log.info("Bei der Truhe %s gibt es keinen Schuh.", chest)
            entry[1] = MAX_TRIES
            return False
        log.info("Laufe zur Truhe %s.", chest)
        bot.tap(button, wait=1)
        return (self._arrive() or self._approach()) and self._open()

    def _arrive(self) -> bool:
        """Wartet, bis die Figur steht. Sagt, ob der Knopf zum Öffnen da ist.

        Unterwegs reicht das schnelle Bild. Texte liest der Bot erst, wenn sich nichts mehr bewegt.
        """
        bot = self.bot
        end = bot.clock() + MAX_WALK
        still, last = 0, bot.glance()
        while bot.clock() < end:
            bot.sleep(0.6)
            now = bot.glance()
            moving = change(last, now) > MOVING
            last = now
            still = 0 if moving else still + 1
            if still < 2:
                continue
            screen = bot.look()
            if popup := screen.popup():
                if not self._answer(screen, popup):
                    return False
                still = 0
            elif can_open(screen):
                return True
            elif still >= MAX_STANDING and (screen.is_overview() or on_map(screen)):
                return False
        return False

    def _answer(self, screen: Screen, popup: Popup) -> bool:
        """Beantwortet eine Rückfrage unterwegs. False: Sie kostet etwas, hier geht es nicht weiter."""
        free = not popup.icon and not PRICE.search(popup.text)
        if free and matches(popup.text, TELEPORT_QUESTION + "?"):
            log.info("Teleportiere zum nächsten Wegstein.")
            self.bot.tap(popup.confirm, wait=8)
            return True
        return self.bot.handle_popup(screen) is not PopupResult.COSTS

    def _approach(self) -> bool:
        """Bleibt die Figur vor der Truhe stehen, geht es mit dem Steuerkreuz nach der kleinen Karte weiter."""
        bot = self.bot
        x, y = JOYSTICK
        for push in range(MAX_PUSHES):
            screen = bot.look()
            if can_open(screen):
                return True
            way = minimap_chest(screen)
            if way is None or not screen.is_overview():
                return False
            if push == 0:
                log.info("Die Truhe ist in der Nähe, gehe selbst hin.")
                bot.save_debug("truhe_in_der_naehe", screen)
            far = max(float(np.hypot(*way)), 1.0)
            duration = int(np.clip(30 * far, 300, 1200))
            bot.device.swipe(x, y, int(x + 130 * way[0] / far), int(y + 130 * way[1] / far), duration)
            bot.sleep(0.5)
        return can_open(bot.look())

    def _open(self) -> bool:
        bot = self.bot
        if not bot.tap_point(USE, "Battle Modes", wait=2):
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
        hunt.leave_map()
        bot.note(f"{hunt.opened} Truhen geöffnet, {max(0, len(hunt.tried) - hunt.opened)} nicht")
    bot.goto_overview()
    bot.note(reason)
