"""Truhen auf der Karte einsammeln.

Idee von MarmeladenSoos: Karte öffnen, hineinzoomen, eine Truhe antippen und dann den Schuh. Die Figur
läuft von selbst hin. Gezoomt ist nur ein Teil der Karte zu sehen. Deshalb sucht der Bot von der Figur
aus Runde um Runde weiter außen und fängt nach jeder Truhe am neuen Standort wieder an.
Sind keine goldenen Truhen mehr da, kommen die braunen mit Hörnern und Level dran. Davor steht ein Boss.
Texte und Positionen stammen aus dem echten Spiel vom 25. und 27.12.2026.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date

import cv2
import numpy as np

from ..bot import PRICE, Bot, PopupResult
from ..errors import BotError
from ..vision import Line, Popup, Screen, matches, normalize
from . import lineup, speed, stages
from .story import (
    BATTLE_AREA,
    JOYSTICK,
    MAX_FIGHT,
    MOVING,
    PLAYER,
    TELEPORT_QUESTION,
    USE,
    USE_LABEL,
    Stuck,
    change,
    fight_over,
    need_full_team,
    usable,
)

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
# Weiter draußen passt mehr Karte ins Bild, die Truhen werden dabei aber kleiner: Der Deckel war am
# 25.12.2026 bei 876 37 Punkte breit, bei 890 noch 35, und map_chests braucht 30. Der Regler bleibt
# meist etwa 15 Punkte über dem Ziel stehen.
ZOOM, ZOOM_IN = 915, (1019, 545)
# Hier liegt kein Knopf über der Karte. Links, rechts und unten sind welche.
AREA = (110, 510, 910, 1410)  # links, oben, rechts, unten
VIEW = (60, 440, 980, 1490)  # etwas größer, um das Verschieben zu messen
STEP_X, STEP_Y = 600, 600  # etwas kleiner als AREA, damit am Rand keine Truhe fehlt
RINGS = 6  # so viele Felder weit sucht er rund um die Figur
REGION_RINGS = 4  # und in den anderen Gebieten
FAR = 1161  # ganz herausgezoomt, hier stehen schon alle Boss-Truhen mit ihrem Level
BOSS_RINGS = 4
UNKNOWN = -1  # Boss-Truhe, deren Level nicht zu lesen ist
REGIONS_Y, REGION_NAMES_Y = 1590, 1659  # Bilder der Gebiete unten auf der Karte, darunter ihre Namen
NEAR = 60  # so genau genügt es beim Verschieben
PATCH = 70  # so viel Karte um eine Truhe herum merkt sich der Bot, um sie wiederzuerkennen
MAX_WALK = 150
MAX_STANDING = 4
MAX_TRIES = 1  # so oft versucht er dieselbe Truhe, der zweite Versuch scheiterte immer (29.12.2026)
MAX_CHEST = 120  # so viele Sekunden für den Weg zu einer Truhe, nach jedem Sieg kommt Zeit dazu
AFTER_FIGHT = 60
MAX_FAILURES = 8
MAX_ERRORS = 3  # so oft hintereinander darf etwas ganz schiefgehen
MAX_PICTURES = 8  # je Art, sonst füllt ein langer Lauf die Festplatte
# Auf der kleinen Karte oben rechts steht die Figur in der Mitte. Truhen sind dort gut 18 Punkte breit.
MINI_ME, MINI_RADIUS = (915, 170), 120
MAX_PUSHES = 8
AROUND = ((1, 0), (0, 1), (-1, 0), (-1, 0), (0, -1), (0, -1), (1, 0), (1, 0))  # einmal im Kreis
# Näher als so liegt die Truhe unter dem Pfeil der Figur. Was weiter weg ist, gehört zu einer anderen.
MINI_NEAR = 55
MINI_CLOSE = 12  # noch näher steht er schon davor
MAX_SIEGE = 360  # so lange besiegt er höchstens die Gegner rund um eine Boss-Truhe
CHEST_BELOW = 130  # so weit unter der Zahl "0/2" steht die Truhe
MAX_FIGHTS = 5  # Kämpfe für eine Truhe
MAX_WAITING = 10  # so oft hintereinander ein unbekannter Bildschirm im Kampf
BUTTON_GAP = 142  # Abstand zwischen Lupe und Schuh


def on_map(screen: Screen) -> bool:
    """Am Bild erkannt, denn der Text oben links liegt oft über Ortsnamen und ist dann nicht lesbar."""
    x, y = ARROW
    arrow = screen.image[y - 60 : y + 60, x - 74 : x + 76].min(axis=2) > 205
    return bool(arrow.mean() > 0.8) and zoom_knob(screen) is not None


def map_open(screen: Screen) -> bool:
    """Wie on_map, aber mit Text. Ein aufgeklapptes Fenster verdeckt manchmal den Regler (25.12.2026)."""
    return on_map(screen) or (not screen.is_overview() and screen.find(*ERAS, contains=True) is not None)


def _is_chosen(screen: Screen, line: Line) -> bool:
    """In der Liste auf der Karte ist die ausgewählte Zeile weiß hinterlegt."""
    area = screen.image[max(line.y - 24, 0) : line.y + 24, max(line.x - 90, 0) : line.x + 90]
    return float(np.median(area.min(axis=2))) > 190


def other_chosen(screen: Screen, name: str = "Chest") -> Line | None:
    """Liegt etwas anderes auf der Truhe, zeigt die Karte eine Liste, und oft ist das andere ausgewählt.

    name ist "Chest", bei Boss-Truhen "Treasure" (darunter stehen ihre Gegner als "Item") oder "Waystone".
    Gibt dann diese Zeile zurück, die erst angetippt werden muss. Steht die Truhe allein, gibt es
    keine weiße Zeile und nichts zu tun.
    """
    chest = screen.find(name, contains=True)
    if chest is None:
        return None
    near = [ln for ln in screen.lines if abs(ln.x - chest.x) < 120 and abs(ln.y - chest.y) < 330]
    chosen = [ln for ln in near if _is_chosen(screen, ln)]
    return chest if chosen and not any(name in ln.text for ln in chosen) else None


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


def map_bosses(screen: Screen) -> list[Point]:
    """Braune Truhen mit weißen Hörnern, darunter steht das Level des Bosses."""
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV))
    lid = ((hue >= 7) & (hue <= 14) & (saturation > 140) & (value > 100) & (value < 150)).astype(np.uint8)
    lid = cv2.morphologyEx(lid, cv2.MORPH_OPEN, np.ones((5, 9), np.uint8))
    lid = cv2.morphologyEx(lid, cv2.MORPH_CLOSE, np.ones((3, 13), np.uint8))
    left, top, right, bottom = AREA
    found = []
    for x, y, w, h in (row[:4] for row in cv2.connectedComponentsWithStats(lid)[2][1:]):
        center = int(x + w // 2), int(y + 20)
        horns = screen.image[y + 6 : y + 36, center[0] - 18 : center[0] + 22].min(axis=2) > 200
        inside = left <= center[0] <= right and top <= center[1] <= bottom
        if inside and 34 <= w <= 58 and 8 <= h <= 26 and 0.12 < horns.mean() < 0.6:
            found.append(center)
    return found


def waystones(screen: Screen) -> list[Point]:
    """Lila Kristalle auf der Karte. Graue sind noch nicht freigeschaltet."""
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV))
    purple = (hue >= 120) & (hue <= 140) & (saturation > 70) & (saturation < 190) & (value > 150)
    purple = cv2.morphologyEx(purple.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    left, top, right, bottom = AREA
    found = []
    for x, y, w, h, size in cv2.connectedComponentsWithStats(purple)[2][1:]:
        center = int(x + w // 2), int(y + h // 2)
        inside = left <= center[0] <= right and top <= center[1] <= bottom
        if inside and 20 <= w <= 42 and 38 <= h <= 72 and size > 0.5 * w * h:
            found.append(center)
    return found


def guards_left(screen: Screen) -> tuple[int, Point] | None:
    """Über einer Boss-Truhe steht "0/2": so viele Gegner sind besiegt und so viele müssen es sein.

    Gibt zurück, wie viele noch fehlen und wo die Truhe steht.
    """
    for line in screen.lines:
        count = re.match(r"(\d)\s*/\s*(\d)$", line.text.strip())
        if count and line.x < 1000 and line.y < 1400:
            return max(int(count[2]) - int(count[1]), 0), (line.x, line.y + CHEST_BELOW)
    return None


def _on_minimap(screen: Screen, hues: Point, values: Point, least: int) -> Point | None:
    """Richtung zum nächsten Zeichen dieser Farbe auf der kleinen Karte."""
    x, y = MINI_ME
    part = screen.image[y - MINI_RADIUS : y + MINI_RADIUS, x - MINI_RADIUS : x + MINI_RADIUS]
    hue, saturation, value = cv2.split(cv2.cvtColor(part, cv2.COLOR_BGR2HSV))
    mask = (hue >= hues[0]) & (hue <= hues[1]) & (saturation > 140)
    mask = (mask & (value > values[0]) & (value <= values[1])).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    ways = [
        (int(bx + w // 2 - MINI_RADIUS), int(by + h // 2 - MINI_RADIUS))
        for bx, by, w, h, size in cv2.connectedComponentsWithStats(mask)[2][1:]
        if size >= least and w >= 8
    ]
    ways = [way for way in ways if np.hypot(*way) < MINI_RADIUS - 10]
    return min(ways, key=lambda way: np.hypot(*way), default=None)


def minimap_guard(screen: Screen) -> Point | None:
    """Orange Hörner mit Kettenglied: ein Gegner, der zu einer Boss-Truhe gehört."""
    return _on_minimap(screen, (8, 14), (200, 255), 24)


def minimap_boss(screen: Screen) -> Point | None:
    return _on_minimap(screen, (7, 14), (100, 150), 40)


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


def shoe(screen: Screen, named: bool = True) -> Point | None:
    """Über einer angetippten Truhe stehen zwei weiße Knöpfe: links die Lupe, rechts der Schuh.

    Gesucht wird ihr weißer Rand. Große Gebietsnamen auf der Karte stören dabei nicht.
    named: Darunter muss "Chest" stehen. Bei Boss-Truhen ist der Text noch nicht bekannt.
    """
    if named and screen.find("Chest", contains=True) is None:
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
    # Der Punkt ist 25 Punkte hoch. Auf dem Kampffeld liegt dort der größere Knopf "Formations".
    if not 12 <= len(rows) <= 36 or rows[-1] - rows[0] > 40:
        return None
    return top + int(rows.mean())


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


def enemy_button(screen: Screen) -> bool:
    """Vor einem Gegner steht auf dem Knopf ein oranges Schwert ("One-Shot") oder darunter "Battle"."""
    if not screen.is_overview() or not usable(screen):
        return False
    if screen.find("Battle", region=USE_LABEL):
        return True
    x, y = USE
    patch = cv2.cvtColor(screen.image[y - 45 : y + 46, x - 45 : x + 46], cv2.COLOR_BGR2HSV)
    orange = (patch[:, :, 0] > 5) & (patch[:, :, 0] < 22) & (patch[:, :, 1] > 130) & (patch[:, :, 2] > 170)
    return bool(orange.mean() > 0.1)


def formation_shown(screen: Screen) -> bool:
    """Das Kampffeld mit der Aufstellung und dem Knopf "Battle"."""
    if screen.is_overview() or screen.find("Auto Battle"):
        return False
    button = screen.find("Battle", region=BATTLE_AREA)
    return button is not None and len(screen.find_all("Lvl", contains=True)) >= 3


def battlefield(screen: Screen) -> str:
    """Oben steht zum Beispiel "Dark Forest (387, 244)". Leer, wenn es nicht lesbar ist."""
    for line in screen.lines:
        if line.y < 110 and (m := re.search(r"([A-Za-z][A-Za-z' ]+)\((\d+)\D+(\d+)", line.text)):
            return f"{m[1].strip()} ({m[2]}, {m[3]})"
    return ""


def in_combat(screen: Screen) -> bool:
    if screen.is_overview():
        return False
    return formation_shown(screen) or stages.in_battle(screen) or stages.is_defeat(screen)


def enemy_way(screen: Screen, level: int = 0) -> Point | None:
    """Richtung zum nächsten Gegner. Über seinem Kopf steht "Lvl. 20".

    level: Nur Gegner dieser Stufe, dafür im ganzen Bild. So stark sind die Gegner einer Boss-Truhe.
    """
    if level > 0:
        ways = [
            (ln.x - PLAYER[0], ln.y + 70 - PLAYER[1])
            for ln in screen.lines
            if (m := re.match(r"L[vV][lI1]\W*(\d+)$", ln.text.strip()))
            and int(m[1]) == level
            and 60 < ln.x < 1000
            and 180 < ln.y < 1450
        ]
        return min(ways, key=lambda w: np.hypot(*w), default=None)
    ways = [
        (ln.x - PLAYER[0], ln.y + 70 - PLAYER[1])
        for ln in screen.lines
        if re.match(r"L[vV][lI1]\W*\d", ln.text.strip()) and 100 < ln.x < 960 and 480 < ln.y < 1300
    ]
    ways = [w for w in ways if np.hypot(*w) < 450]
    return min(ways, key=lambda w: np.hypot(*w), default=None)


def can_open(screen: Screen) -> bool:
    """Am Knopf einer Figur oder eines Gegners steht meist ein Text, an der Truhe nicht."""
    label = screen.find_all("", region=USE_LABEL, contains=True)
    return screen.is_overview() and usable(screen) and chest_icon(screen) and not label


def _zoomed(screen: Screen, level: int = ZOOM) -> bool:
    knob = zoom_knob(screen)
    return knob is not None and abs(knob - level) <= 25


def _gray(screen: Screen) -> np.ndarray:
    return cv2.cvtColor(screen.image, cv2.COLOR_BGR2GRAY)


def is_blank(screen: Screen) -> bool:
    """Neben der Karte ist alles schwarz. Dort gibt es nichts, woran sich der Bot orientieren kann."""
    left, top, right, bottom = AREA
    return float(_gray(screen)[top:bottom, left:right].std()) < 8


def moved(before: Screen, after: Screen, dx: int, dy: int) -> Point:
    """Wie weit die Karte nach einem Wischen um (dx, dy) wirklich verschoben ist.

    Dafür sucht der Bot ein Stück Karte wieder, möglichst eines mit vielen Einzelheiten. Der schwarze
    Hintergrund mit den Sternen bewegt sich nicht mit und taugt dafür nicht.
    """
    half = 100
    left, top, right, bottom = VIEW
    old, new = _gray(before), _gray(after)
    pieces = []
    for sideways in (-200, -100, 0, 100, 200):
        for down in (-250, -120, 0, 120, 250):
            x, y = MIDDLE[0] - dx // 2 + sideways, MIDDLE[1] - dy // 2 + down
            if all(
                left + half <= px <= right - half and top + half <= py <= bottom - half
                for px, py in ((x, y), (x + dx, y + dy))
            ):
                pieces.append((float(old[y - half : y + half, x - half : x + half].std()), x, y))
    for detail, x, y in sorted(pieces, reverse=True)[:3]:
        if detail < 8:
            break
        patch = old[y - half : y + half, x - half : x + half]
        found = cv2.matchTemplate(new[top:bottom, left:right], patch, cv2.TM_CCOEFF_NORMED)
        _, score, _, best = cv2.minMaxLoc(found)
        if score > 0.7:
            return best[0] + left + half - x, best[1] + top + half - y
    return (dx, dy) if change(before, after) > 2 else (0, 0)


def _drag(bot: Bot, start: Point, end: Point) -> None:
    bot.device.swipe(*start, *end, 700)
    bot.sleep(0.7)


class View:
    """Der sichtbare Ausschnitt der Karte und welche Felder drum herum schon angesehen sind.

    Der Bot geht immer nur ein Feld weiter und nur über Felder, die er kennt. Ist das nächste Feld
    schwarz, kehrt er sofort um. Am 25.12.2026 verlor er dort die Orientierung und hörte auf zu suchen.
    """

    def __init__(self, bot: Bot, rings: int) -> None:
        self.bot, self.rings = bot, rings
        self.screen = bot.glance()
        self.here = [0, 0]
        self.cell: Point = (0, 0)
        self.known, self.closed = {self.cell}, set()  # begehbare Felder und Felder am Rand

    def screens(self) -> Iterator[Screen]:
        """Zeigt nacheinander alle erreichbaren Ausschnitte, von der Mitte aus."""
        yield self.screen
        while path := self._path():
            for cell in path[:-1]:
                self._goto(cell)
                self.cell = cell
            if self._explore(path[-1]):
                yield self.screen

    def _path(self) -> list[Point]:
        """Weg über bekannte Felder zum nächsten unbekannten. Bei gleichem Weg zählt die Nähe zur Mitte."""
        ways: list[list[Point]] = [[]]
        visited = {self.cell}
        while ways:
            goals, longer = [], []
            for way in ways:
                x, y = way[-1] if way else self.cell
                for cell in ((x, y - 1), (x + 1, y), (x, y + 1), (x - 1, y)):
                    if cell in visited or cell in self.closed or max(map(abs, cell)) > self.rings:
                        continue
                    visited.add(cell)
                    (longer if cell in self.known else goals).append([*way, cell])
            if goals:
                return min(goals, key=lambda way: np.hypot(*way[-1]))
            ways = longer
        return []

    def _explore(self, cell: Point) -> bool:
        """Zeigt ein neues Feld. False: Dort ist nichts mehr."""
        before, start = self.screen, list(self.here)
        self._goto(cell)
        if is_blank(self.screen):
            self.closed.add(cell)
            back = start[0] - self.here[0], start[1] - self.here[1]
            self._pan(*back)
            # Zurück auf der Karte lässt sich nachmessen, ob er wieder genau dort steht.
            off = moved(before, self.screen, 0, 0)
            self.here = [start[0] - off[0], start[1] - off[1]]
            return False
        goal = self._place(cell)
        if max(abs(goal[i] - self.here[i]) for i in (0, 1)) > 2 * NEAR:
            self.closed.add(cell)  # Rand der Karte, der Streifen davor ist aber zu sehen
        else:
            self.known.add(cell)
            self.cell = cell
        return True

    @staticmethod
    def _place(cell: Point) -> Point:
        return cell[0] * STEP_X, cell[1] * STEP_Y

    def _goto(self, cell: Point) -> None:
        goal = self._place(cell)
        for _ in range(3):
            way = [goal[i] - self.here[i] for i in (0, 1)]
            if max(map(abs, way)) < NEAR:
                return
            step = [int(np.clip(w, -s, s)) for w, s in zip(way, (STEP_X, STEP_Y), strict=True)]
            shift = self._pan(*step)
            for i in (0, 1):
                self.here[i] += shift[i]
            if max(map(abs, shift)) < NEAR or is_blank(self.screen):
                return
            if max(abs(goal[i] - self.here[i]) for i in (0, 1)) < 100:
                return  # Die Ausschnitte überlappen sich um 200, genauer kostet nur Zeit.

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


@dataclass
class Tried:
    """Eine Truhe, zu der der Bot schon gelaufen ist."""

    around: np.ndarray  # die Karte drum herum
    places: list[tuple[str, Point]] = field(default_factory=list)  # von wo aus sie wo zu sehen war
    tries: int = 0
    fights: int = 0
    opened: bool = False
    traveled: bool = False  # war dafür schon am nächsten Wegstein


@dataclass
class Memory:
    """Was der Bot heute schon über die Karte weiß. Gilt bis zum nächsten Tag oder bis zum Neustart.

    In spielen sucht er in Stücken von 30 Minuten. Am 27.12.2026 lief er dabei jedes Mal wieder zu
    denselben Truhen, an denen er vorher gescheitert war.
    """

    day: date | None = None
    tried: list[Tried] = field(default_factory=list)
    gold_done: bool = False  # keine goldene Truhe mehr zu finden
    lost_fields: set[str] = field(default_factory=set)  # Kampffelder, auf denen er verloren hat
    lost_level: int = 9999  # so stark war der schwächste Boss, der ihn besiegt hat


memory = Memory()


def _memory() -> Memory:
    global memory
    if memory.day != date.today():
        memory = Memory(date.today())
    return memory


class Hunt:
    def __init__(self, bot: Bot) -> None:
        self.bot, self.memory = bot, _memory()
        minutes = bot.config["truhen"]["max_minuten"]
        self.end = bot.clock() + minutes * 60 if minutes else float("inf")
        self.until = float("inf")  # bis dahin muss er bei der Truhe sein
        self.pictures: Counter[str] = Counter()
        self.errors = 0
        self.tried: list[Tried] = []  # in diesem Lauf versucht
        self.patience = bot.config["truhen"]["geduld_minuten"] * 60
        self.success = bot.clock()  # wann zuletzt etwas geklappt hat
        self.boss_level = 0  # Level der Boss-Truhe, zu der er gerade läuft
        self.bosses = 0
        self.me = ""  # eigene Position, wie sie auf der Karte steht
        self.opened = self.failures = self.fights = 0
        self.lost = self._again = False
        self._side = 1
        self.costs = False  # unterwegs kam eine Rückfrage, die etwas kostet
        self.too_far = False  # der Schuh tut nichts
        self.field = ""  # Name und Ort des Kampffelds
        self.checked = ""  # Kampffeld, auf dem er das Team schon geprüft hat

    def run(self) -> str:
        while self.bot.clock() < self.end:
            if self.patience and self.bot.clock() - self.success > self.patience:
                if self._bosses_next():
                    continue
                return f"Seit {self.patience / 60:.0f} Minuten hat nichts mehr geklappt"
            try:
                reason = self._next()
                self.errors = 0
            except BotError as error:
                self.errors += 1
                if self.errors >= MAX_ERRORS:
                    raise
                log.warning("%s. Ich versuche es noch einmal.", error)
                self._picture("truhen_fehler")
                self.leave_map()
                continue
            if reason:
                return reason
        return "Zeit ist um"

    def _next(self) -> str:
        """Eine Truhe suchen und holen. Kommt ein Text zurück, ist die Suche damit zu Ende."""
        limit = self.bot.config["truhen"]["anzahl"]
        self.boss_level = 0
        chest = self._gold() or self._boss()
        if chest is None:
            return "" if self.bot.clock() >= self.end else "Keine weitere Truhe gefunden"
        fights = self.fights
        opened = self._fetch(*chest)
        if opened or self.fights > fights:
            self.success = self.bot.clock()
        if opened:
            self.opened += 1
            self.bosses += self.boss_level != 0
            self.failures = 0
            return "Eingestellte Anzahl erreicht" if self.opened == limit else ""
        if self.fights > fights and self._again:
            self.failures = 0
            log.info("Der Weg ist jetzt frei, laufe noch einmal zur Truhe.")
            return ""
        if self.too_far:
            return ""  # kostet kaum Zeit und sagt nichts über die nächste Truhe
        self.failures += 1
        self._picture("truhe_nicht_erreicht")
        if self.failures < MAX_FAILURES or self._bosses_next():
            return ""
        return f"{MAX_FAILURES} Truhen hintereinander nicht erreicht"

    def _bosses_next(self) -> bool:
        """Bei den goldenen Truhen klappt nichts mehr. True: Dann kommen jetzt die mit Boss dran."""
        if self.memory.gold_done:
            return False
        log.info("Bei den goldenen Truhen geht nichts mehr, jetzt kommen die Truhen mit Boss dran.")
        self.memory.gold_done = True
        self.success, self.failures = self.bot.clock(), 0
        return True

    def _gold(self) -> tuple[Point, Tried] | None:
        if self.memory.gold_done:
            return None
        self._open_map(ZOOM)
        chest = self._search(RINGS) or self._other_regions()
        if chest is None and self.bot.clock() < self.end:
            log.info("Keine goldene Truhe mehr, jetzt kommen die Truhen mit Boss dran.")
            self.memory.gold_done = True
        return chest

    def _boss(self) -> tuple[Point, Tried] | None:
        """Die nächste Truhe mit Boss. Stärkere als der, gegen den er verloren hat, lässt er aus."""
        if self.bot.clock() >= self.end:
            return None
        self._open_map(FAR)
        return self._search(BOSS_RINGS, bosses=True)

    def _targets(self, screen: Screen, bosses: bool) -> list[tuple[Point, int]]:
        """Alle Truhen im Bild mit dem Level ihres Bosses, die schwächsten zuerst."""
        if not bosses:
            return [(chest, 0) for chest in map_chests(screen)]
        found = [(chest, self._level(screen, chest)) for chest in map_bosses(screen)]
        found = [target for target in found if target[1] < self.memory.lost_level]
        return sorted(found, key=lambda target: (target[1] == UNKNOWN, target[1]))

    def _level(self, screen: Screen, chest: Point) -> int:
        """Liest "Lvl. 64" unter der Truhe. Manchmal liegt ein anderes Zeichen darüber."""
        x, y = chest
        top, left = max(y - 60, 0), max(x - 130, 0)
        for line in self.bot.reader(screen.image[top : y + 70, left : x + 130]):
            near = abs(line.x + left - x) < 40 and 10 < line.y + top - y < 50
            if near and (level := re.match(r"L\D{0,4}(\d{1,3})$", line.text.strip())):
                return int(level[1])
        return UNKNOWN

    def _picture(self, name: str, screen: Screen | None = None) -> None:
        self.pictures[name] += 1
        if self.pictures[name] <= MAX_PICTURES:
            self.bot.save_debug(name, screen)

    # ---- Karte ----

    def leave_map(self) -> None:
        """Schließt die Karte mit dem Pfeil.

        Ist noch eine Truhe ausgewählt, kam der Bot mit "Zurück" nicht heraus (25.12.2026).
        """
        for _ in range(6):
            if not on_map(self.bot.glance()) and not map_open(self.bot.look()):
                return
            self.bot.tap(ARROW, wait=1.2)

    def _wait_for_map(self) -> bool:
        for _ in range(20):
            if on_map(self.bot.glance()):
                self.bot.sleep(0.8)  # die Karte baut sich noch auf
                return True
            self.bot.sleep(0.5)
        return False

    def _open_map(self, level: int) -> None:
        bot = self.bot
        self.leave_map()
        bot.goto_overview()
        bot.tap_point(MINIMAP, "Battle Modes", wait=1, sideways=MINIMAP_SIDEWAYS)
        if not self._wait_for_map():
            bot.save_debug("truhen_karte")
            raise BotError("Die Karte hat sich nicht geöffnet")
        # Das Spiel merkt sich den Zoom und zeigt dann gleich die Umgebung der Figur.
        if not _zoomed(bot.glance(), level):
            self._center_player()
            self._zoom(level)

    def _center_player(self) -> None:
        """Gezoomt wird zur Mitte hin, also kommt vorher die eigene Figur dorthin."""
        me = next((ln for ln in self.bot.look().lines if POSITION.match(ln.text.strip())), None)
        if me and 60 < me.x < 980 and 440 < me.y < 1500:
            _drag(self.bot, (me.x, me.y - 40), MIDDLE)

    def _zoom(self, level: int) -> None:
        bot = self.bot
        for attempt in range(10):
            screen = bot.glance()
            knob = zoom_knob(screen)
            if knob is None:
                break
            if _zoomed(screen, level):
                return
            if attempt < 2 or knob < level or level == FAR:
                _drag(bot, (SLIDER_X, knob), (SLIDER_X, level))
            else:
                bot.tap_point(ZOOM_IN, *ERAS)
        bot.save_debug("truhen_zoom")
        raise BotError("Die Karte lässt sich nicht zoomen")

    def _search(self, rings: int, region: str = "", bosses: bool = False) -> tuple[Point, Tried] | None:
        """Sucht Ausschnitt für Ausschnitt, bis eine Truhe zu sehen ist, die noch nicht erledigt ist."""
        view = View(self.bot, rings)
        self.me = region or self._position(view.screen)
        count = 0
        for screen in view.screens():
            count += 1
            for chest, level in self._targets(screen, bosses):
                place = self.me, (chest[0] + view.here[0], chest[1] + view.here[1])
                entry = self._known(screen, chest, place)
                if entry.tries < MAX_TRIES and not (bosses and entry.opened):
                    self.boss_level = level
                    return chest, entry
            if self.bot.clock() >= self.end:
                return None
        log.info("%d Ausschnitte der Karte angesehen, keine neue Truhe.", count)
        self._picture("truhen_ende", view.screen)
        return None

    def _regions(self) -> list[tuple[str, int, int]]:
        """Gebiete unten auf der Karte als (Name, Mitte des Bilds, erkundete Prozent).

        Prozentzahl und Name liest die Texterkennung mal zusammen und mal einzeln.
        """
        lines = [ln for ln in self.bot.look().lines if abs(ln.y - REGION_NAMES_Y) < 25]
        found = []
        for line in sorted(lines, key=lambda ln: ln.x):
            share = re.match(r"(\d{1,3})\s*%\s*(.*)", line.text)
            if share and share[2]:
                found.append((share[2], line.x, int(share[1])))
            elif share:
                name = min((ln for ln in lines if 0 < ln.x - line.x < 200), key=lambda ln: ln.x, default=None)
                if name and "%" not in name.text:
                    found.append((name.text, name.x - 44, int(share[1])))
        return found

    def _other_regions(self) -> tuple[Point, Tried] | None:
        """Rund um die Figur ist nichts mehr. Unten auf der Karte stehen die anderen Gebiete."""
        bot = self.bot
        title = bot.look().find_all("", region=TITLE, contains=True)
        here = normalize(max(title, key=lambda ln: len(ln.text)).text) if title else ""
        done = {here[:6]} if here else set()  # das eigene Gebiet hat er gerade ganz angesehen
        while bot.clock() < self.end:
            # Die Leiste verschiebt sich beim Antippen, deshalb liest er sie jedes Mal neu.
            open_ = [r for r in self._regions() if 0 < r[2] < 100 and normalize(r[0])[:6] not in done]
            if not open_:
                return None
            name, x, share = open_[0]
            done.add(normalize(name)[:6])
            log.info("Suche im Gebiet %s (%d %%).", name, share)
            if not bot.tap_point((x, REGIONS_Y), *ERAS, wait=2.5) or not on_map(bot.glance()):
                raise BotError("Das Gebiet ließ sich auf der Karte nicht öffnen")
            if not _zoomed(bot.glance()):
                self._zoom(ZOOM)
            if chest := self._search(REGION_RINGS, region=name):
                return chest
        return None

    def _position(self, screen: Screen) -> str:
        """Unter der eigenen Figur steht zum Beispiel "390;142". Dafür genügt ein kleiner Ausschnitt."""
        x, y = MIDDLE
        lines = self.bot.reader(screen.image[y - 60 : y + 120, x - 200 : x + 200])
        found = [ln.text for ln in lines if POSITION.match(ln.text.strip())]
        return re.sub(r"\D+", ";", found[0].strip()) if found else ""

    def _known(self, screen: Screen, chest: Point, place: tuple[str, Point]) -> Tried:
        """Erkennt eine schon versuchte Truhe wieder, denn alle Truhen sehen gleich aus.

        Entweder steht die Figur noch am selben Platz und die Truhe auch, oder die Karte drum herum
        stimmt überein. Auf die Karte allein ist kein Verlass, weil sich dort Figuren bewegen.
        """
        x, y = chest
        size = PATCH + 8
        around = _gray(screen)[y - size : y + size, x - size : x + size]
        mask = np.ones((2 * PATCH, 2 * PATCH), np.uint8)
        mask[PATCH - 28 : PATCH + 28, PATCH - 32 : PATCH + 32] = 0
        for entry in self.memory.tried:
            if place[0] and any(
                me == place[0] and np.hypot(*np.subtract(at, place[1])) < 15 for me, at in entry.places
            ):
                return entry
            score = cv2.matchTemplate(around, entry.around, cv2.TM_CCOEFF_NORMED, mask=mask)
            if np.nan_to_num(score, nan=0.0, posinf=0.0, neginf=0.0).max() > 0.8:
                entry.places.append(place)
                return entry
        return Tried(around[8:-8, 8:-8].copy(), [place])

    # ---- Hinlaufen und öffnen ----

    def _fetch(self, chest: Point, entry: Tried) -> bool:
        bot = self.bot
        for known in (self.memory.tried, self.tried):
            if not any(entry is old for old in known):
                known.append(entry)
        entry.tries += 1
        self.lost = self._again = self.costs = self.too_far = False
        screen, button = self._choose(chest)
        if button is None or bot.price_near(screen, button):
            log.info("Bei der Truhe %s gibt es keinen Schuh.", chest)
            self._picture("truhe_ohne_schuh", screen)
            entry.tries = MAX_TRIES
            return False
        if self.boss_level:
            log.info("Laufe zur Truhe %s mit Boss, Level %s.", chest, max(self.boss_level, 0) or "unbekannt")
        else:
            log.info("Laufe zur Truhe %s.", chest)
        if not self._set_off(button):
            log.info("Der Schuh bringt mich nicht hin, vermutlich liegt die Truhe in einem anderen Gebiet.")
            self._picture("truhe_zu_weit")
            self.too_far = True
            if not entry.traveled and self._travel(chest):
                entry.traveled = True
                entry.tries -= 1  # die Truhe kommt von dort aus noch einmal dran
            else:
                entry.tries = MAX_TRIES
            return False
        fights = self.fights
        self.until = bot.clock() + MAX_CHEST
        if self._reach() and self._open():
            entry.opened = True
            return True
        # Ein gewonnener Kampf zählt nicht als Fehlversuch. Danach kommt dieselbe Truhe noch einmal dran.
        entry.fights += self.fights - fights
        self._again = self.fights > fights and not self.lost and entry.fights < MAX_FIGHTS
        if self._again:
            entry.tries -= 1
        elif self.lost:
            entry.tries = MAX_TRIES
        return False

    def _choose(self, chest: Point) -> tuple[Screen, Point | None]:
        """Tippt die Truhe auf der Karte an und sucht den Schuh dazu."""
        bot = self.bot
        bot.tap(chest, wait=1)
        for _ in range(3):
            screen = bot.look()
            button = None
            if line := other_chosen(screen, "Treasure" if self.boss_level else "Chest"):
                bot.tap(line, wait=0.7)  # sonst liefe die Figur zum Angelplatz statt zur Truhe
            elif button := shoe(screen, named=not self.boss_level):
                return screen, button
            else:
                bot.sleep(0.5)
        return screen, None

    def _travel(self, chest: Point) -> bool:
        """Teleportiert zum lila Kristall, der auf der Karte am nächsten bei der Truhe liegt."""
        bot = self.bot
        stones = sorted(waystones(bot.glance()), key=lambda s: np.hypot(s[0] - chest[0], s[1] - chest[1]))
        for stone in stones[:2]:
            for _ in range(3):
                bot.tap(stone, wait=1)
                screen = bot.look()
                if line := other_chosen(screen, "Waystone"):
                    bot.tap(line, wait=0.7)
                    screen = bot.look()
                # Der Knopf zum Teleportieren steht dort, wo bei Truhen der Schuh ist.
                button = shoe(screen, named=False)
                if button and screen.find("Waystone", contains=True) and not bot.price_near(screen, button):
                    log.info("Teleportiere zum Wegstein %s.", stone)
                    bot.tap(button, wait=3)
                    return self._landed()
        self._picture("wegstein_fehlt")
        return False

    def _landed(self) -> bool:
        bot = self.bot
        for _ in range(15):
            screen = bot.look()
            if popup := screen.popup():
                if not self._answer(screen, popup):
                    return False
            elif screen.is_overview():
                bot.sleep(2)
                return True
            bot.sleep(1)
        self._picture("wegstein_ohne_wirkung")
        return False

    def _reach(self) -> bool:
        """Geht nach dem Schuh das letzte Stück. True: Der Knopf zum Öffnen ist da."""
        arrived = self._arrive()
        if self.costs:
            return False
        if self.boss_level:
            return self._siege()
        return arrived or self._approach()

    def _siege(self) -> bool:
        """Besiegt alle Gegner rund um eine Boss-Truhe und geht dann zu ihr.

        Von MarmeladenSoos: Über der Truhe steht, wie viele Gegner er besiegen muss, und er muss etwas
        herumlaufen, um sie zu finden. Sie haben das Level der Truhe. Auf der kleinen Karte sind sie
        orange Hörner.
        """
        bot = self.bot
        end, searched, left = bot.clock() + MAX_SIEGE, 0, None
        while bot.clock() < end and not self.lost and not self.costs:
            screen = bot.look()
            left, chest = guards_left(screen) or (None, None)
            if self._interrupted(screen):
                continue
            if enemy_button(screen) or in_combat(screen):
                if not self._fight(screen):
                    return False
                searched = 0
            elif not screen.is_overview():
                return False
            elif can_open(screen) and not left:
                return True
            elif way := self._siege_way(screen, left, chest):
                self._walk(*way)
            elif searched >= 2 or self._look_around():
                break
            else:
                searched += 1
        if not left and can_open(bot.look()):
            return True
        self._picture("boss_truhe_zu")
        return False

    def _interrupted(self, screen: Screen) -> bool:
        """Rückfragen und Lernkarten, die unterwegs aufgehen."""
        if popup := screen.popup():
            self._answer(screen, popup)
            return True
        return self.bot.turn_guide_card(screen)

    def _siege_way(self, screen: Screen, left: int | None, chest: Point | None) -> tuple[Point, float] | None:
        """Wohin als Nächstes: zu einem Gegner, solange welche fehlen, sonst zur Truhe."""
        if left != 0:
            if way := enemy_way(screen, self.boss_level):
                return way, 200 + 2 * float(np.hypot(*way))
            if way := minimap_guard(screen):
                return way, 200 + 30 * float(np.hypot(*way))
        if left == 0 and chest:
            way = chest[0] - PLAYER[0], chest[1] - PLAYER[1]
            return way, 200 + 2 * float(np.hypot(*way))
        near = minimap_chest(screen) or minimap_boss(screen)
        if near and MINI_CLOSE < np.hypot(*near) < MINI_NEAR:
            return near, 30 * float(np.hypot(*near))
        return None

    def _walk(self, way: Point, duration: float) -> None:
        """Geht ein Stück. Kommt die Figur nicht vom Fleck, weicht sie einmal zur Seite aus."""
        before = self.bot.glance()
        self._push(way, duration)
        if change(before, self.bot.glance()) <= MOVING:
            self._side = -self._side
            self._push((-way[1] * self._side, way[0] * self._side), 800)

    def _set_off(self, button: Point) -> bool:
        """Tippt den Schuh an. Läuft die Figur los, geht die Karte zu.

        Am 28.12.2026 blieb sie offen: Die Figur stand in Dark Forest, die Truhe war in Golden Wheatshire.
        """
        for _ in range(2):
            self.bot.tap(button, wait=1)
            for _ in range(5):
                if not on_map(self.bot.glance()):
                    return True
                self.bot.sleep(0.5)
            self._picture("schuh_ohne_wirkung")
        return False

    def _arrive(self) -> bool:
        """Wartet, bis die Figur steht. Sagt, ob der Knopf zum Öffnen da ist.

        Unterwegs reicht das schnelle Bild. Texte liest der Bot erst, wenn sich nichts mehr bewegt.
        """
        bot = self.bot
        end = min(bot.clock() + MAX_WALK, self.until)
        still, rounds, last = 0, 0, bot.glance()
        while bot.clock() < end:
            bot.sleep(0.6)
            now = bot.glance()
            moving = change(last, now) > MOVING
            last = now
            rounds += 1
            still = 0 if moving else still + 1
            # Wasser und Feuer bewegen sich immer. Deshalb zählt der Knopf sofort, und ab und zu
            # liest der Bot die Texte auch dann, wenn das Bild noch nicht ruhig ist.
            if still < 2 and rounds % 8 and not (usable(now) and chest_icon(now)):
                continue
            screen = bot.look()
            if popup := screen.popup():
                if not self._answer(screen, popup):
                    return False
                still = 0
            elif bot.turn_guide_card(screen):
                still = 0
            elif can_open(screen):
                return True
            elif in_combat(screen) or enemy_button(screen) or (still >= 2 and enemy_way(screen)):
                return False  # erst kommt der Gegner dran
            elif still >= MAX_STANDING and (screen.is_overview() or map_open(screen)):
                return False
        return False

    def _answer(self, screen: Screen, popup: Popup) -> bool:
        """Beantwortet eine Rückfrage unterwegs. False: Sie kostet etwas, hier geht es nicht weiter."""
        free = not popup.icon and not PRICE.search(popup.text)
        if free and matches(popup.text, TELEPORT_QUESTION + "?"):
            log.info("Teleportiere zum nächsten Wegstein.")
            self.bot.tap(popup.confirm, wait=8)
            return True
        self.costs = self.bot.handle_popup(screen) is PopupResult.COSTS
        return not self.costs

    def _approach(self) -> bool:
        """Die letzten Schritte: erst die Gegner davor besiegen, dann nach der kleinen Karte zur Truhe."""
        bot = self.bot
        for push in range(MAX_PUSHES):
            if bot.clock() > self.until:
                log.info("Das dauert zu lange, lasse diese Truhe aus.")
                return False
            screen = bot.look()
            if can_open(screen):
                return True
            if enemy_button(screen) or in_combat(screen):
                if not self._fight(screen):
                    return False
                continue  # Die Truhe steht jetzt gleich daneben.
            if not screen.is_overview():
                return False
            if way := enemy_way(screen):
                # Ruht sich die Gruppe aus, kommt der Knopf erst nach einem kleinen Schritt.
                duration = 200 + 5 * float(np.hypot(*way))
            elif (way := minimap_chest(screen)) and np.hypot(*way) < MINI_NEAR:
                duration = 30 * float(np.hypot(*way))
            else:
                return self._look_around()
            if push == 0:
                log.info("Die Truhe ist in der Nähe, gehe selbst hin.")
                self._picture("truhe_in_der_naehe", screen)
            self._push(way, duration)
        return can_open(bot.look())

    def _look_around(self) -> bool:
        """Die Truhe steht oft nur einen Schritt neben der Figur (27.12.2026). Geht einmal im Kreis."""
        bot = self.bot
        for way in AROUND:
            self._push(way, 700)
            if usable(bot.glance()) and ((screen := bot.look()) and (can_open(screen) or in_combat(screen))):
                return can_open(screen)
        return False

    def _push(self, way: Point, duration: float) -> None:
        x, y = JOYSTICK
        far = max(float(np.hypot(*way)), 1.0)
        end = int(x + 130 * way[0] / far), int(y + 130 * way[1] / far)
        self.bot.device.swipe(x, y, *end, int(np.clip(duration, 300, 1200)))
        self.bot.sleep(0.5)

    def _fight(self, screen: Screen) -> bool:
        """Besiegt den Gegner vor der Truhe. Schwache fallen sofort, sonst kommt ein normaler Kampf."""
        bot = self.bot
        log.info("Ein Gegner bewacht die Truhe, kämpfe.")
        if self.fights == 0:
            bot.save_debug("truhe_gegner", screen)
        # Kommt die Figur einem Gegner zu nahe, geht das Kampffeld von selbst auf (25.12.2026).
        tapped = not screen.is_overview() or bot.tap_point(USE, "Battle Modes", wait=3)
        if not tapped and bot.look().is_overview():
            return False
        end, self.waiting = bot.clock() + 2 * MAX_FIGHT, 0
        again = True
        while bot.clock() < end and self.waiting < MAX_WAITING and not self.lost:
            screen = bot.look()
            if popup := screen.popup():
                if not self._answer(screen, popup):
                    return False
            elif screen.is_overview():
                if enemy_button(screen):
                    log.info("Der Gegner steht noch da.")
                    if not again:
                        return False
                    again = False  # beim ersten Mal kam der Tipp vielleicht nicht an
                    bot.tap_point(USE, "Battle Modes", wait=3)
                    continue
                self.fights += 1
                self.until = max(self.until, bot.clock() + AFTER_FIGHT)
                log.info("Gegner besiegt")
                return True
            else:
                self._battle(screen)
        if not self.lost:
            bot.save_debug("truhe_kampf")
        return False

    def _battle(self, screen: Screen) -> None:
        """Ein Schritt im Kampf, von der Aufstellung bis zur Belohnung."""
        bot = self.bot
        if stages.is_defeat(screen):
            log.info("Kampf verloren, lasse diese Truhe aus.")
            self.lost = True
            self.memory.lost_fields.add(self.field)
            if self.boss_level > 0:
                self.memory.lost_level = min(self.memory.lost_level, self.boss_level)
        elif bot.turn_guide_card(screen):
            pass
        elif close := screen.find("Tap to", contains=True):
            bot.tap(close, wait=2)
        elif stages.in_battle(screen):
            speed.speed_up(bot, screen)
            bot.sleep(3)
        elif not self._start_battle(screen):
            self.waiting += 1
            bot.sleep(1)

    def _start_battle(self, screen: Screen) -> bool:
        """Auf dem Bildschirm mit der Aufstellung: bestes Team hinstellen und kämpfen."""
        if not formation_shown(screen):
            return False
        button = screen.find("Battle", region=BATTLE_AREA)
        self.field = battlefield(screen)
        if self.field and self.field in self.memory.lost_fields:
            log.info("Hier habe ich heute schon verloren: %s", self.field)
            self.lost = True
            return True
        try:
            if lineup.few_slots(screen):
                need_full_team(self.bot, screen)
            elif not self.field or self.field != self.checked:  # nicht vor jeder Runde neu
                if not lineup.prepare_anywhere(self.bot, drag=False):
                    raise Stuck("Hier ließ sich kein Held aufstellen")
                self.checked = self.field
        except (Stuck, BotError) as stop:
            log.info("%s", stop)
            self.lost = True
            return True
        self.bot.tap(button, wait=5)
        # In "Solo Crucible" gibt es drei Runden, dazwischen kann die Aufstellung wiederkommen.
        self.bot.wait_until(lambda s: fight_over(s) or formation_shown(s), timeout=MAX_FIGHT)
        return True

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
    reason = "abgebrochen"
    try:
        reason = hunt.run()
    except BotError as error:
        reason = str(error)
        raise
    finally:
        closed = sum(not entry.opened for entry in hunt.tried)
        bot.note(f"{hunt.opened} Truhen geöffnet, {closed} nicht")
        if hunt.bosses:
            bot.note(f"{hunt.bosses} davon mit Boss")
        if hunt.fights:
            bot.note(f"{hunt.fights} Gegner davor besiegt")
        if reason != "abgebrochen" and bot.config["truhen"]["melden"]:
            _tell(bot, f"Truhen: {hunt.opened} geöffnet, {hunt.fights} Kämpfe gewonnen. {reason}.")
    hunt.leave_map()
    bot.goto_overview()
    bot.note(reason)


def _tell(bot: Bot, text: str) -> None:
    from .. import discord  # discord kennt die Aufgaben, deshalb erst hier

    discord.notify(bot.data_dir, text, [])
