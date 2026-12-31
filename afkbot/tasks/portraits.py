"""Merkt sich, wie die eigenen Helden aussehen, und findet sie in der Aufstellung wieder.

In der Aufstellung stehen keine Namen. Die Bilder sind aber dieselben wie in der Resonating
Hall, nur anders groß (am echten Spiel gemessen am 23.12.2026: Übereinstimmung 0,98, ein fremder
Held 0,57). Sie bleiben im Ordner heldenbilder auf diesem PC und kommen nicht ins Repo.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..bot import Bot
from ..guide.store import key
from ..vision import Line, Screen

log = logging.getLogger("afkbot")

HALL_LABELS = ("Artifacts", "Equipment")

FOLDER = "heldenbilder"
LEVEL = re.compile(r"L[vy]i?[l1I]?\W*\d")
# Ausschnitt in der Größe der Aufstellung, ohne Rand und ohne die Zeile mit dem Level
HALF_WIDTH, HALF_HEIGHT = 48, 42
LEVEL_RIGHT = 10  # so weit rechts von der Bildmitte steht das Level
SAME = 0.92  # derselbe Held in der Halle
FOUND = 0.85  # derselbe Held in der Aufstellung
SCROLLED_TOP = 850  # weiter oben kann ein Bild nach dem Wischen angeschnitten sein
HALL_SWIPE = (218, 1500, 218, 1250, 900)  # zwischen zwei Heldenbildern, gut eine Reihe
MAX_STEPS = 80
MAX_SWIPES = 12  # hintereinander, ohne neuen Helden
LIST_ROWS = slice(1160, 1720)  # Heldenliste der Aufstellung


@dataclass(frozen=True)
class Row:
    """Eine Art Heldenreihe in der Halle."""

    columns: tuple[int, ...]
    above_level: int  # so weit liegt die Bildmitte über der Zeile mit dem Level
    scale: float  # Größe in der Aufstellung geteilt durch Größe in der Halle


HANDS = Row((136, 340, 540, 740, 944), 90, 0.88)
OTHERS = Row((136, 300, 462, 628, 791, 955), 77, 1.04)


@dataclass(frozen=True)
class Hit:
    x: int
    y: int
    score: float


def slots(screen: Screen, scrolled: bool = False) -> list[tuple[tuple[int, int], np.ndarray]]:
    """Mitte und Ausschnitt aller Heldenbilder, die in der Halle zu sehen sind."""
    hands = screen.find("Hands of Resonance", contains=True)
    others = screen.find("Resonance Heroes", contains=True)
    if hands is None and not scrolled:
        return []  # diesen Aufbau der Halle kennen wir noch nicht
    top = hands.y if hands else SCROLLED_TOP
    end = screen.find("Artifacts", "Equipment")
    found = {}
    for line in screen.lines:
        if not top < line.y < (end.y if end else 1640) or not LEVEL.search(line.text):
            continue
        # Ohne beide Überschriften ist die Reihe mit den Haupthelden schon oben hinausgewischt.
        row = OTHERS if (line.y > others.y if others else hands is None) else HANDS
        y = line.y - row.above_level
        w, h = round(HALF_WIDTH / row.scale), round(HALF_HEIGHT / row.scale)
        for x in _columns(line, row):
            crop = cv2.resize(screen.image[y - h : y + h, x - w : x + w], (2 * HALF_WIDTH, 2 * HALF_HEIGHT))
            if crop.std() > 10:  # sonst ist dort kein Bild
                found[(x, y // 30)] = ((x, y), crop)
    return [found[place] for place in sorted(found, key=lambda p: (p[1], p[0]))]


def _columns(line: Line, row: Row) -> list[int]:
    """Spalten der Helden, zu denen die Zeile mit dem Level gehört.

    Die Level einer Reihe liest der Bot oft als eine einzige Zeile, "Lvl. 60+Lvl. 60". Am 30.12.2026 übersah er so
    Rowan und machte schwächere Helden zu Haupthelden.
    """
    if len(LEVEL.findall(line.text)) > 1 and line.left:
        right = 2 * line.x - line.left
        return [x for x in row.columns if line.left - 30 < x + LEVEL_RIGHT < right + 30]
    # Vor dem Level steht manchmal ein Symbol, deshalb auf die gemessene Spalte rücken.
    x = min(row.columns, key=lambda column: abs(column - line.x))
    return [x] if abs(x - line.x) <= 45 else []


def _best(image: np.ndarray, picture: np.ndarray) -> Hit:
    """Beste Stelle für picture in image, als Mitte."""
    best = Hit(0, 0, 0.0)
    for scale in (0.96, 1.0, 1.04):
        part = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        h, w = part.shape[:2]
        if h > image.shape[0] or w > image.shape[1]:
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(image, part, cv2.TM_CCOEFF_NORMED))
        if score > best.score:
            best = Hit(x + w // 2, y + h // 2, float(score))
    return best


def known(crop: np.ndarray, pictures: Iterable[np.ndarray]) -> bool:
    # Den Rand weglassen, damit das Bild etwas verschoben sein darf.
    return any(_best(crop, picture[6:-6, 6:-6]).score >= SAME for picture in pictures)


def name_of(crop: np.ndarray, pictures: dict[str, np.ndarray]) -> str | None:
    """Vergleichsname des Helden auf einem Ausschnitt aus der Halle, None wenn unbekannt."""
    scores = {name: _best(crop, picture[6:-6, 6:-6]).score for name, picture in pictures.items()}
    name = max(scores, key=scores.get, default=None)
    return name if name is not None and scores[name] >= SAME else None


def find_in(image: np.ndarray, rows: slice, picture: np.ndarray) -> Hit | None:
    """Sucht einen Helden in einem Streifen des Bildes, wo er so groß ist wie in der Aufstellung."""
    hit = _best(image[rows], picture[6:-6, 6:-6])
    return Hit(hit.x, hit.y + rows.start, hit.score) if hit.score >= SAME else None


def load(folder: Path) -> dict[str, np.ndarray]:
    """Gespeicherte Bilder nach Vergleichsname, siehe guide.store.key."""
    pictures = {}
    for path in sorted((folder / FOLDER).glob("*.png")):
        # imdecode statt imread: imread kann unter Windows keine Umlaute im Pfad.
        image = cv2.imdecode(np.frombuffer(path.read_bytes() or b"\0", np.uint8), cv2.IMREAD_COLOR)
        if image is not None and image.shape == (2 * HALF_HEIGHT, 2 * HALF_WIDTH, 3):
            pictures[path.stem] = image
    return pictures


def save(folder: Path, name: str, picture: np.ndarray) -> None:
    target = folder / FOLDER
    target.mkdir(exist_ok=True)
    (target / f"{key(name)}.png").write_bytes(cv2.imencode(".png", picture)[1].tobytes())


def learn(bot: Bot, open_hall: Callable[[], None], read_name: Callable[[], str | None]) -> int:
    """Öffnet jedes noch unbekannte Heldenbild der Halle einmal und speichert es unter seinem Namen.

    Nach jedem Helden sieht der Bot neu hin. So ist es egal, ob die Halle danach wieder oben beginnt.
    """
    open_hall()
    learned, scrolled, lost, swipes = 0, False, 0, 0
    seen = list(load(bot.data_dir).values())
    for _ in range(MAX_STEPS):
        screen = bot.look()
        if not screen.find(*HALL_LABELS):
            lost += 1
            if lost > 3:
                break
            open_hall()
            scrolled = False
            continue
        new = next(((place, crop) for place, crop in slots(screen, scrolled) if not known(crop, seen)), None)
        if new is None:
            bot.device.swipe(*HALL_SWIPE)
            bot.sleep(1.5)
            swipes += 1
            if swipes > MAX_SWIPES or not moved(screen, bot.look()):
                break  # unten angekommen
            scrolled = True
            continue
        place, crop = new
        swipes = 0
        seen.append(crop)  # auch ohne lesbaren Namen nicht noch einmal öffnen
        if not open_hero(bot, place):
            continue
        if name := read_name():
            save(bot.data_dir, name, crop)
            learned += 1
        bot.back(wait=2)
    return learned


def open_hero(bot: Bot, place: tuple[int, int]) -> bool:
    """Tippt ein Heldenbild an. False: Die Halle ist noch offen, dann bloß nicht "Zurück" drücken.

    Am 28.12.2026 öffneten sich nach dem Wischen vier Helden nicht. Der Bot ging trotzdem zurück, verließ
    damit die Halle und begann jedes Mal wieder oben. Das kostete je eine halbe Minute.
    """
    for _ in range(2):
        if not bot.tap_point(place, *HALL_LABELS, wait=3):
            return False
        if bot.wait_until(lambda s: not s.find(*HALL_LABELS), timeout=3):
            return True
    log.info("Der Held bei %s öffnet sich nicht, nehme den nächsten.", place)
    bot.save_debug("held_geht_nicht_auf")
    return False


def moved(before: Screen, after: Screen) -> bool:
    area = (slice(750, 1620), slice(40, 1040))
    return float(cv2.absdiff(before.image[area], after.image[area]).mean()) > 4


def find(image: np.ndarray, pictures: dict[str, np.ndarray]) -> dict[str, Hit]:
    """Sucht Helden in der Heldenliste der Aufstellung. Schon gewählte sind grün überdeckt und fehlen."""
    area = image[LIST_ROWS]
    hits = {name: _best(area, picture) for name, picture in pictures.items()}
    found: dict[str, Hit] = {}
    for name, hit in sorted(hits.items(), key=lambda item: -item[1].score):
        place = Hit(hit.x, hit.y + LIST_ROWS.start, hit.score)
        # An einer Stelle steht nur ein Held, der ähnlichste gewinnt.
        taken = any(abs(place.x - o.x) < 60 and abs(place.y - o.y) < 60 for o in found.values())
        if hit.score >= FOUND and not taken:
            found[name] = place
    return found


def find_any(image: np.ndarray, picture: np.ndarray) -> Hit:
    """Sucht einen Helden in der Liste, auch wenn sein Bild grün überdeckt ist.

    Der Haken in der Mitte zählt nicht mit, und jede Farbe wird für sich verglichen: Dann stört das
    Grün darüber kaum. Halbe Größe reicht und geht viel schneller.
    """
    area = cv2.resize(image[LIST_ROWS], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    best = Hit(0, 0, 0.0)
    for scale in (0.48, 0.5, 0.52):
        part = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        h, w = part.shape[:2]
        mask = np.ones((h, w), np.uint8)
        mask[int(h * 0.16) : int(h * 0.84), int(w * 0.2) : int(w * 0.8)] = 0
        scores = [
            np.nan_to_num(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED, mask=mask), posinf=0, neginf=0)
            for a, b in zip(cv2.split(area), cv2.split(part), strict=True)
        ]
        _, score, _, (x, y) = cv2.minMaxLoc(sum(scores) / 3)
        if score > best.score:
            best = Hit(2 * x + w, 2 * y + h + LIST_ROWS.start, float(score))
    return best
