"""Stellt in einer Aufstellung das beste Team auf (arrange) oder füllt nur freie Plätze (fill).

Antippen setzt einen Helden sofort aufs Feld, aber immer nach vorn. Fernkämpfer und Unterstützer
zieht der Bot danach nach hinten und prüft am Bild, ob es geklappt hat. Sonst nimmt er den Helden
wieder herunter und versucht den nächsten. Das kostet nichts, und den Kampf startet er hier nie.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import cv2
import numpy as np

from .. import team
from ..bot import Bot
from ..errors import BotError
from ..guide.modes import STAGES
from ..guide.store import key
from ..invest import TEAM_SIZE, Entry
from ..vision import Screen
from . import formation, portraits

log = logging.getLogger("afkbot")

# Mitten der Heldenbilder in der Liste. Aufgestellte sind grün überdeckt.
COLUMNS = (115, 285, 455, 626, 796, 966)
FIRST_ROW, ROW_HEIGHT = 1290, 245
PORTRAITS = [(x, y) for y in (FIRST_ROW, FIRST_ROW + ROW_HEIGHT) for x in COLUMNS]
LIST_GAP = 200  # zwischen zwei Heldenbildern, dort wischt der Bot, ohne einen Helden zu ziehen
MAX_PAGES = 12
BACK_ROLES = ("Support", "Mage", "Marksman")
BATTLE_AREA = (0.35, 0.9, 1.0, 0.96)
FIELD = (560, 1060)  # oben und unten, darunter beginnt die Liste
# Schritte vom vorderen Platz nach hinten, gemessen am Feld von AFK Stage 22 (23.12.2026)
BACKWARDS = [(68, 250), (-75, 250), (0, 163), (150, 163), (-150, 163), (75, 82), (-75, 82)]
NEW_HERO = 2500  # so viele geänderte Bildpunkte hat ein neuer Held mindestens
Point = tuple[int, int]


class NotChanged(BotError):
    """Das Team ließ sich nicht bestimmen. Auf dem Feld steht alles noch wie vorher."""


def is_placed(screen: Screen, place: Point) -> bool:
    x, y = place
    patch = cv2.cvtColor(screen.image[y - 90 : y + 90, max(0, x - 65) : x + 65], cv2.COLOR_BGR2HSV)
    green = (patch[:, :, 0] > 45) & (patch[:, :, 0] < 85) & (patch[:, :, 1] > 70)
    return bool(green.mean() > 0.35)  # aufgestellt ab 0,56, sonst höchstens 0,07


def placed_heroes(screen: Screen, row: int = FIRST_ROW) -> int:
    """Zählt die grün überdeckten Bilder in der Liste. row: Mitte irgendeiner sichtbaren Reihe."""
    rows = [y for k in range(-2, 3) if 1250 <= (y := row + k * ROW_HEIGHT) <= 1640]
    return sum(is_placed(screen, (x, y)) for y in rows for x in COLUMNS)


@dataclass(frozen=True)
class Card:
    """Das Bild eines Helden in der Liste. page: so viele Reihen muss man dafür weiterwischen."""

    x: int
    y: int
    placed: bool
    page: int = 0


def cards(screen: Screen, pictures: dict[str, np.ndarray], page: int = 0) -> dict[str, Card]:
    """Alle erkannten Helden der sichtbaren Liste, auch die grün überdeckten."""
    hits = {name: portraits.find_any(screen.image, picture) for name, picture in pictures.items()}
    found: dict[str, Card] = {}
    for name, hit in sorted(hits.items(), key=lambda item: -item[1].score):
        x = min(COLUMNS, key=lambda column: abs(column - hit.x))
        if abs(x - hit.x) > 15 or not 1250 <= hit.y <= 1640:
            continue
        if any(card.x == x and abs(card.y - hit.y) < 100 for card in found.values()):
            continue  # an einer Stelle steht nur ein Held, der ähnlichste gewinnt
        placed = is_placed(screen, (x, hit.y))
        # Gemessen am 24.12.2026: überdeckt ab 0,80, sonst ab 0,87. Fremde Helden bis 0,77.
        if hit.score >= (0.75 if placed else portraits.FOUND):
            found[name] = Card(x, hit.y, placed, page)
    return found


class HeroList:
    """Die Heldenliste unter dem Feld. Sie sortiert sich beim Aufstellen nicht um."""

    def __init__(self, bot: Bot, pictures: dict[str, np.ndarray]) -> None:
        self.bot, self.pictures, self.page = bot, pictures, 0

    def _scroll(self, rows: int) -> None:
        top, bottom = FIRST_ROW, FIRST_ROW + ROW_HEIGHT
        for _ in range(abs(rows)):
            start, end = (bottom, top) if rows > 0 else (top, bottom)
            self.bot.device.swipe(LIST_GAP, start, LIST_GAP, end, 900)
            self.bot.sleep(1)
        self.page += rows

    def survey(self, wanted: set[str]) -> dict[str, Card]:
        """Sieht die Liste durch, bis die gesuchten und alle aufgestellten Helden gefunden sind."""
        found = self._read()
        while self.page < MAX_PAGES:
            if wanted <= set(found) and sum(card.placed for card in found.values()) >= TEAM_SIZE:
                break
            self._scroll(1)
            here = self._read()
            new = {name: card for name, card in here.items() if name not in found}
            if not new:
                break
            found |= new
        self.top()
        return found

    def _read(self) -> dict[str, Card]:
        screen = _formation(self.bot)
        here = cards(screen, self.pictures, self.page)
        row = next((card.y for card in here.values()), FIRST_ROW)
        if sum(card.placed for card in here.values()) != placed_heroes(screen, row):
            raise NotChanged("nicht alle aufgestellten Helden erkannt")
        return here

    def top(self) -> None:
        if self.page:
            self._scroll(-self.page - 1)  # einmal mehr schadet nicht, oben ist Schluss
            self.page = 0

    def show(self, name: str, card: Card) -> Point:
        """Wischt zu einem Helden und gibt zurück, wo sein Bild jetzt ist."""
        if card.page != self.page:
            self._scroll(card.page - self.page)
        now = cards(_formation(self.bot), {name: self.pictures[name]}).get(name)
        if now is None:
            raise BotError(f"{name} ist in der Heldenliste nicht mehr zu finden.")
        return now.x, now.y


def prepare(bot: Bot, mode: str) -> None:
    """Stellt vor einem Kampf das beste Team auf. Geht das nicht, bleibt das bisherige stehen."""
    if not bot.config["team"]["automatisch"]:
        return
    try:
        arrange(bot, mode)
    except NotChanged as error:
        log.info("Team bleibt wie es ist: %s", error)


def arrange(bot: Bot, mode: str = STAGES, faction: str = "") -> int:
    """Tauscht falsche Helden gegen das beste Team für den Modus aus. Gibt zurück, wie viele stehen.

    Steht das richtige Team schon da, tippt der Bot nichts an. Sonst nimmt er alle herunter und stellt
    neu auf: zuerst Fernkämpfer und Supports, die er nach hinten zieht, danach die Nahkämpfer vorn.
    """
    pictures = portraits.load(bot.data_dir)
    if not pictures:
        raise NotChanged("noch keine Heldenbilder, bitte helden_scan starten")
    heroes, goal, before, seen, power = _plan(bot, mode, faction, pictures)
    names = [entry[0].name for entry in goal]
    if set(before) == {key(name) for name in names}:
        log.info("Das beste Team für %s steht schon.", mode)
        return TEAM_SIZE
    log.info("Stelle das Team für %s auf: %s", mode, ", ".join(names))
    bot.save_debug("team_vorher")
    for name in before:
        _take_down(bot, heroes.show(name, seen[name]))
    taken: list[Point] = []
    for entry in sorted(goal, key=lambda e: not _belongs_back(e)):
        name = key(entry[0].name)
        if not _place(bot, entry, heroes.show(name, seen[name]), taken):
            _restore(bot, heroes, before, seen)
            raise BotError(
                f"{entry[0].name} ließ sich nicht richtig aufstellen, bitte das Team einmal selbst prüfen."
            )
    heroes.top()
    bot.save_debug("team_neu")
    bot.note(f"Team für {mode}: {', '.join(names)} (Kampfkraft {power} -> {_power(bot.look())})")
    return TEAM_SIZE


def _plan(bot: Bot, mode: str, faction: str, pictures: dict[str, np.ndarray]):
    """Bestimmt das beste Team und wer gerade steht. Hier tippt der Bot noch keinen Helden an."""
    try:
        ranked = formation.own_heroes(bot, mode)[1]
        ranked = [e for e in ranked if key(e[0].name) in pictures]
        screen = _formation(bot)
        heroes = HeroList(bot, pictures)
        seen = heroes.survey({key(e[0].name) for e in team.choose(ranked, faction)})
    except BotError as error:
        raise NotChanged(str(error)) from error
    goal = team.choose([e for e in ranked if key(e[0].name) in seen], faction)
    if len(goal) < TEAM_SIZE:
        raise NotChanged(f"nur {len(goal)} passende Helden gefunden")
    before = [name for name, card in seen.items() if card.placed]
    return heroes, goal, before, seen, _power(screen)


def _restore(bot: Bot, heroes: HeroList, before: list[str], seen: dict[str, Card]) -> None:
    """Stellt die vorherigen Helden wieder auf, damit kein leeres Feld zurückbleibt."""
    for wanted in (False, True):  # erst Platz machen, dann aufstellen
        for name, card in seen.items():
            if (name in before) is not wanted:
                continue
            place = heroes.show(name, card)
            if is_placed(_formation(bot), place) is not wanted:
                bot.tap(place)
    heroes.top()


def _power(screen: Screen) -> str:
    """Die eigene Kampfkraft oben links, zum Beispiel "15,980"."""
    lines = [ln for ln in screen.lines if ln.y < 110 and ln.x < 330 and re.search(r"\d[\d.,]*K?", ln.text)]
    return lines[0].text if lines else "?"


def _belongs_back(entry: Entry) -> bool:
    return not entry[2] or entry[2].split()[-1] in BACK_ROLES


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
        if _place(bot, entry, (hit.x, hit.y), []):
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


def _place(bot: Bot, entry: Entry, place: Point, taken: list[Point]) -> bool:
    """Stellt einen Helden auf. Bei False steht er danach nicht auf dem Feld.

    taken: Plätze hinten, die schon vergeben sind. Kommt der Held nach hinten, steht seiner dabei.
    """
    name = entry[0].name
    first = _formation(bot)
    count = placed_heroes(first, place[1])
    bot.sleep(0.5)
    still = _moving(first, _formation(bot))  # was sich ohnehin bewegt, zählt später nicht mit
    bot.tap(place)
    screen = _formation(bot)
    if not is_placed(screen, place) or placed_heroes(screen, place[1]) != count + 1:
        log.info("%s ließ sich nicht aufstellen.", name)
        if is_placed(screen, place):
            _take_down(bot, place)
        return False
    if not _belongs_back(entry) or _to_the_back(bot, first, still, place, taken):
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


def _to_the_back(bot: Bot, before: Screen, still: np.ndarray, place: Point, taken: list[Point]) -> bool:
    start = new_hero(before, _formation(bot), still)
    if start is None:
        return False
    x, y = start
    for dx, dy in BACKWARDS:
        goal = (x + dx, y + dy)
        if not (60 < goal[0] < 1020 and goal[1] < FIELD[1] - 30):
            continue
        if any(np.hypot(goal[0] - a, goal[1] - b) < 50 for a, b in taken):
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
            taken.append(goal)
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
