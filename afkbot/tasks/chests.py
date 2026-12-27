"""Truhen auf der Karte einsammeln.

Idee von MarmeladenSoos: Karte öffnen, hineinzoomen, eine Truhe antippen und dann den Schuh. Die Figur
läuft von selbst hin. Gezoomt ist nur ein Teil der Karte zu sehen. Deshalb sucht der Bot von der Figur
aus Runde um Runde weiter außen und fängt nach jeder Truhe am neuen Standort wieder an.
Texte und Positionen stammen aus dem echten Spiel vom 25.12.2026.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..bot import PRICE, Bot, PopupResult
from ..errors import BotError
from ..vision import Line, Popup, Screen, matches
from . import lineup, stages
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
REGIONS = (166, 434, 702)  # Bilder der Gebiete unten auf der Karte
REGIONS_Y = 1590
NEAR = 60  # so genau genügt es beim Verschieben
PATCH = 70  # so viel Karte um eine Truhe herum merkt sich der Bot, um sie wiederzuerkennen
MAX_WALK = 150
MAX_STANDING = 4
MAX_TRIES = 2  # so oft versucht er dieselbe Truhe
MAX_FAILURES = 10
MAX_ERRORS = 3  # so oft hintereinander darf etwas ganz schiefgehen
MAX_PICTURES = 8  # je Art, sonst füllt ein langer Lauf die Festplatte
# Auf der kleinen Karte oben rechts steht die Figur in der Mitte. Truhen sind dort gut 18 Punkte breit.
MINI_ME, MINI_RADIUS = (915, 170), 120
MAX_PUSHES = 8
# Näher als so liegt die Truhe unter dem Pfeil der Figur. Was weiter weg ist, gehört zu einer anderen.
MINI_NEAR = 55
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


def other_chosen(screen: Screen) -> Line | None:
    """Liegt etwas anderes auf der Truhe, zeigt die Karte eine Liste, und oft ist das andere ausgewählt.

    Gibt dann die Zeile "Chest" zurück, die erst angetippt werden muss. Steht die Truhe allein, gibt es
    keine weiße Zeile und nichts zu tun.
    """
    chest = screen.find("Chest", contains=True)
    if chest is None:
        return None
    near = [ln for ln in screen.lines if abs(ln.x - chest.x) < 120 and abs(ln.y - chest.y) < 330]
    chosen = [ln for ln in near if _is_chosen(screen, ln)]
    return chest if chosen and not any("Chest" in ln.text for ln in chosen) else None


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


def in_combat(screen: Screen) -> bool:
    if screen.is_overview():
        return False
    return formation_shown(screen) or stages.in_battle(screen) or stages.is_defeat(screen)


def enemy_way(screen: Screen) -> Point | None:
    """Richtung zum nächsten Gegner. Über seinem Kopf steht "Lvl. 20"."""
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


def _zoomed(screen: Screen) -> bool:
    knob = zoom_knob(screen)
    return knob is not None and abs(knob - ZOOM) <= 25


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


class Hunt:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        minutes = bot.config["truhen"]["max_minuten"]
        self.end = bot.clock() + minutes * 60 if minutes else float("inf")
        self.pictures: Counter[str] = Counter()
        self.errors = 0
        self.tried: list[Tried] = []
        self.me = ""  # eigene Position, wie sie auf der Karte steht
        self.opened = self.failures = self.fights = 0
        self.lost = self._again = False

    def run(self) -> str:
        while self.bot.clock() < self.end:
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
        self._open_map()
        chest = self._search(RINGS) or self._other_regions()
        if chest is None:
            return "" if self.bot.clock() >= self.end else "Keine weitere Truhe gefunden"
        fights = self.fights
        if self._fetch(*chest):
            self.opened += 1
            self.failures = 0
            return "Eingestellte Anzahl erreicht" if self.opened == limit else ""
        if self.fights > fights and self._again:
            self.failures = 0
            log.info("Der Weg ist jetzt frei, laufe noch einmal zur Truhe.")
            return ""
        self.failures += 1
        self._picture("truhe_nicht_erreicht")
        return f"{MAX_FAILURES} Truhen hintereinander nicht erreicht" if self.failures >= MAX_FAILURES else ""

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

    def _search(self, rings: int, region: str = "") -> tuple[Point, Tried] | None:
        """Sucht Ausschnitt für Ausschnitt, bis eine Truhe zu sehen ist, die noch nicht erledigt ist."""
        view = View(self.bot, rings)
        self.me = region or self._position(view.screen)
        count = 0
        for screen in view.screens():
            count += 1
            for chest in map_chests(screen):
                place = self.me, (chest[0] + view.here[0], chest[1] + view.here[1])
                entry = self._known(screen, chest, place)
                if entry.tries < MAX_TRIES:
                    return chest, entry
            if self.bot.clock() >= self.end:
                return None
        log.info("%d Ausschnitte der Karte angesehen, keine neue Truhe.", count)
        self._picture("truhen_ende", view.screen)
        return None

    def _other_regions(self) -> tuple[Point, Tried] | None:
        """Rund um die Figur ist nichts mehr. Unten auf der Karte stehen die anderen Gebiete."""
        bot = self.bot
        for x in REGIONS:
            if bot.clock() >= self.end:
                return None
            names = [ln for ln in bot.look().lines if abs(ln.x - x) < 130 and abs(ln.y - 1659) < 25]
            shares = [int(m[1]) for ln in names if (m := re.match(r"(\d{1,3})\s*%", ln.text))]
            if not shares or not 0 < shares[0] < 100:
                continue  # gesperrt oder schon ganz erkundet
            name = " ".join(ln.text for ln in names)
            log.info("Suche im Gebiet %s.", name)
            if not bot.tap_point((x, REGIONS_Y), *ERAS, wait=2.5) or not on_map(bot.glance()):
                raise BotError("Das Gebiet ließ sich auf der Karte nicht öffnen")
            if not _zoomed(bot.glance()):
                self._zoom()
            if chest := self._search(REGION_RINGS, region=re.sub(r"\d+\s*%", "", name).strip() or str(x)):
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
        for entry in self.tried:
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
        if not any(entry is known for known in self.tried):
            self.tried.append(entry)
        entry.tries += 1
        self.lost = self._again = False
        bot.tap(chest, wait=1)
        for _ in range(3):
            screen = bot.look()
            button = None
            if line := other_chosen(screen):
                bot.tap(line, wait=0.7)  # sonst liefe die Figur zum Angelplatz statt zur Truhe
            elif button := shoe(screen):
                break
            else:
                bot.sleep(0.5)
        if button is None or bot.price_near(screen, button):
            log.info("Bei der Truhe %s gibt es keinen Schuh.", chest)
            entry.tries = MAX_TRIES
            return False
        log.info("Laufe zur Truhe %s.", chest)
        bot.tap(button, wait=1)
        fights = self.fights
        if (self._arrive() or self._approach()) and self._open():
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

    def _arrive(self) -> bool:
        """Wartet, bis die Figur steht. Sagt, ob der Knopf zum Öffnen da ist.

        Unterwegs reicht das schnelle Bild. Texte liest der Bot erst, wenn sich nichts mehr bewegt.
        """
        bot = self.bot
        end = bot.clock() + MAX_WALK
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
        return self.bot.handle_popup(screen) is not PopupResult.COSTS

    def _approach(self) -> bool:
        """Die letzten Schritte: erst die Gegner davor besiegen, dann nach der kleinen Karte zur Truhe."""
        bot = self.bot
        for push in range(MAX_PUSHES):
            screen = bot.look()
            if can_open(screen):
                return True
            if enemy_button(screen) or in_combat(screen):
                return self._fight(screen) and can_open(bot.look())
            if not screen.is_overview():
                return False
            if way := enemy_way(screen):
                # Ruht sich die Gruppe aus, kommt der Knopf erst nach einem kleinen Schritt.
                duration = 200 + 5 * float(np.hypot(*way))
            elif (way := minimap_chest(screen)) and np.hypot(*way) < MINI_NEAR:
                duration = 30 * float(np.hypot(*way))
            else:
                return False
            if push == 0:
                log.info("Die Truhe ist in der Nähe, gehe selbst hin.")
                self._picture("truhe_in_der_naehe", screen)
            self._push(way, duration)
        return can_open(bot.look())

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
        elif close := screen.find("Tap to", contains=True):
            bot.tap(close, wait=2)
        elif stages.in_battle(screen):
            bot.sleep(3)
        elif not self._start_battle(screen):
            self.waiting += 1
            bot.sleep(1)

    def _start_battle(self, screen: Screen) -> bool:
        """Auf dem Bildschirm mit der Aufstellung: bestes Team hinstellen und kämpfen."""
        if not formation_shown(screen):
            return False
        button = screen.find("Battle", region=BATTLE_AREA)
        try:
            # Steht schon ein volles Team, kämpft er sofort. Umstellen dauert hier nur lange.
            if lineup.few_slots(screen) or lineup.placed_heroes(screen) < lineup.TEAM_SIZE:
                need_full_team(self.bot, screen)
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
