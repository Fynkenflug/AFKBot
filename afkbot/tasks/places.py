"""Wer in einer Aufstellung wo steht.

Das Spiel zeigt das Feld schräg: Die Gegner stehen oben rechts, hinten ist also unten links. Bis zum
28.12.2026 hielt der Bot die unterste Reihe für hinten, damit standen alle Fernkämpfer am rechten Rand.
Beweis im Bild: Thador markiert den Platz hinter sich mit einem lila Kreis, der liegt links unter ihm.

Das eigene Feld aus Sicht der Helden, die Gegner sind oben:

                     TIP
           LEFT               RIGHT
    OUTER_L       CENTER        OUTER_R
          MID_L              MID_R
    EDGE_L       BACK           EDGE_R
          BACK_L            BACK_R
"""

from __future__ import annotations

import numpy as np

from .. import team
from ..guide.store import key
from ..team import Entry

Point = tuple[int, int]

# Gemessen an Bildern aus AFK Stages, Story, Arena und Dream Realm (24. bis 29.12.2026)
TIP = (485, 728)
LEFT, RIGHT = (335, 728), (558, 805)
OUTER_L, CENTER, OUTER_R = (195, 728), (408, 805), (635, 885)
MID_L, MID_R = (258, 805), (480, 885)
EDGE_L, BACK, EDGE_R = (105, 805), (330, 885), (557, 966)
BACK_L, BACK_R = (175, 885), (402, 966)
FIELD = (TIP, LEFT, RIGHT, OUTER_L, CENTER, OUTER_R, MID_L, MID_R, EDGE_L, BACK, EDGE_R, BACK_L, BACK_R)

FRONT_ORDER = (TIP, RIGHT, LEFT, OUTER_R, OUTER_L)
# Von der Mitte aus auf beide Seiten verteilt. Auf BACK_L steht der Magier im Weg, deshalb zuletzt.
BACK_ORDER = (BACK, BACK_R, MID_L, CENTER, MID_R, EDGE_L, EDGE_R, BACK_L)

BACK_ROLES = ("Support", "Mage", "Marksman")
# Ein Platz nach hinten und die anderen Schritte auf unbekannten Feldern, der beste zuerst
STEPS_BACK = ((-150, 160), (0, 160), (-75, 80), (-225, 240), (-150, 0), (75, 80))


def belongs_back(entry: Entry) -> bool:
    return not entry[2] or entry[2].split()[-1] in BACK_ROLES


def depth(point: Point) -> float:
    """Wie weit hinten ein Platz liegt, in Plätzen. Vorn ist klein."""
    return (point[1] - TIP[1]) / 80 * 0.75 - (point[0] - TIP[0]) / 150 * 0.5


def near(point: Point, others: list[Point] | tuple[Point, ...]) -> bool:
    return any(np.hypot(point[0] - x, point[1] - y) < 45 for x, y in others)


def layout(goal: list[Entry]) -> dict[str, Point]:
    """Verteilt das Team auf die Plätze. Schlüssel ist key(Name).

    Tank an die Spitze, Nahkämpfer daneben, Fernkämpfer und Supports dahinter. Zwei Helden stärken den
    Helden genau hinter sich (prydwen.gg, 28.12.2026): Thador gibt Crit und einen Schild, Hugin Angriff
    und Energie. Dort steht deshalb der stärkste Held, der aus der Ferne Schaden macht.
    """
    places: dict[str, Point] = {}

    def put(entry: Entry, *wanted: Point) -> None:
        places[key(entry[0].name)] = next(p for p in (*wanted, *FIELD) if p not in places.values())

    melee = [e for e in goal if not belongs_back(e)]
    melee.sort(key=lambda e: (team.role(e) != "Tank", key(e[0].name) != "thador", -team.value([e])))
    for entry in melee:
        put(entry, *FRONT_ORDER)
    back = [e for e in goal if belongs_back(e)]
    carries = sorted((e for e in back if team.role(e) == "Schaden"), key=lambda e: -team.value([e]))
    hugin = next((e for e in back if key(e[0].name) == "hugin"), None)
    thador = places.get("thador") == TIP
    if thador and carries and (not hugin or len(carries) > 1):
        put(carries.pop(0), CENTER)
        if hugin:
            put(hugin, MID_R)
            put(carries.pop(0), BACK_R)
    elif hugin:
        put(hugin, CENTER)
    for entry in carries:
        put(entry, *BACK_ORDER)
    for entry in back:
        if key(entry[0].name) not in places:
            put(entry, *BACK_ORDER)
    return places


def choices(entry: Entry, target: Point, start: Point) -> list[Point]:
    """Wohin der Bot einen Helden zieht, der auf start gelandet ist: erst target, sonst ein Ersatz."""
    if not near(start, FIELD):
        if not belongs_back(entry):
            return []
        # In "Arena III" fängt das Spiel hinter einer Mauer an, dahinter liegen aber die üblichen Plätze.
        # Schritt für Schritt kam dort niemand nach hinten (29.12.2026).
        steps = [(start[0] + dx, start[1] + dy) for dx, dy in STEPS_BACK]
        return [target, BACK, *steps[:2], BACK_R, *steps[2:]]
    order = BACK_ORDER if belongs_back(entry) else FRONT_ORDER
    return [target, *(p for p in order if p != target)]
