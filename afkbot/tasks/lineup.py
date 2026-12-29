"""Stellt in einer Aufstellung das beste Team auf (arrange) oder füllt nur freie Plätze (fill).

Antippen setzt einen Helden sofort aufs Feld, aber immer nach vorn. Fernkämpfer und Unterstützer
zieht der Bot danach auf ihren Platz (places.py) und prüft an der Level-Anzeige, ob es geklappt hat. Sonst nimmt er den Helden
wieder herunter und versucht den nächsten. Das kostet nichts, und den Kampf startet er hier nie.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import cv2
import numpy as np

from .. import team
from ..bot import Bot
from ..errors import BotError
from ..guide import teams
from ..guide.modes import STAGES
from ..guide.store import key, load_kinds
from ..invest import TEAM_SIZE, Entry
from ..vision import WIDTH, Screen
from . import formation, places, portraits

log = logging.getLogger("afkbot")

# Mitten der Heldenbilder in der Liste. Aufgestellte sind grün überdeckt.
COLUMNS = (115, 285, 455, 626, 796, 966)
FIRST_ROW, ROW_HEIGHT = 1290, 245
PORTRAITS = [(x, y) for y in (FIRST_ROW, FIRST_ROW + ROW_HEIGHT) for x in COLUMNS]
LIST_GAP = 200  # zwischen zwei Heldenbildern, dort wischt der Bot, ohne einen Helden zu ziehen
MAX_PAGES = 12
MAX_DRAGS = 5  # so viele Plätze probiert er je Held
MAX_CHOICES = 4  # so viele Helden sucht er, wenn nur wenige kämpfen dürfen
BATTLE_AREA = (0.35, 0.9, 1.0, 0.96)
HEX_WIDTH = 150
LEVEL_ABOVE = 185  # so weit steht das Level über der Mitte des Platzes
Point = tuple[int, int]


class Lost(BotError):
    """Der Held steht nach dem Ziehen nicht da, wo er hinsoll."""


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


def slots(screen: Screen) -> tuple[int, int] | None:
    """Manchmal dürfen nur wenige Helden kämpfen, in "Solo Crucible" nur einer.

    Oft stehen über der Heldenliste kleine Männchen in einem hellen Reiter, eins je erlaubtem Helden:
    grün heißt aufgestellt, grau noch frei (Hinweis von MarmeladenSoos, 25.12.2026). Zurück kommt
    (aufgestellt, erlaubt). Ohne Reiter gibt es keine besondere Grenze.
    """
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image[1112:1152], cv2.COLOR_BGR2HSV))
    light = (saturation < 40) & (value > 200)
    edge = light[1:6].all(axis=0)  # oberhalb der Köpfe
    if not edge[540]:
        return None
    left = right = 540
    while left > 0 and edge[left - 1]:
        left -= 1
    while right < WIDTH - 1 and edge[right + 1]:
        right += 1
    figures = (~light[:, left : right + 1]).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(figures)
    green = (hue > 65) & (hue < 95) & (saturation > 90)
    found = [
        bool(green[:, left : right + 1][labels == i].mean() > 0.5)
        for i in range(1, count)
        if 26 <= stats[i][2] <= 36 and stats[i][3] >= 26
    ]
    # Gemessen: ein Männchen 57 Punkte breit, fünf 209. Andere helle Flächen passen dazu nicht.
    fits = abs(right - left - (57 + 38 * (len(found) - 1))) < 15
    return (sum(found), len(found)) if found and fits else None


def few_slots(screen: Screen) -> bool:
    """Dürfen hier weniger als fünf Helden kämpfen?"""
    state = slots(screen)
    return state is not None and state[1] < TEAM_SIZE


def is_locked(screen: Screen, place: Point) -> bool:
    """Im Legend Trial sind Helden anderer Fraktionen dunkel und tragen ein Schloss.

    Gemessen am 26.12.2026: helle Punkte bei gesperrten höchstens 4 %, bei freien ab 28 %, bei
    aufgestellten 12 %.
    """
    x, y = place
    return bool((screen.image[y - 60 : y + 40, x - 55 : x + 55].max(axis=2) > 150).mean() < 0.08)


def is_given(screen: Screen, place: Point) -> bool:
    """Türkises Schild "Ally" oben links am Bild: Diesen Helden gibt das Spiel vor, mit Schloss.

    Die Farbe des ganzen Bildes reicht nicht, rote Haare verfälschen sie. Gemessen am 25.12.2026:
    Schild vorhanden ab 0,90, in allen anderen Aufstellungen 0,00.
    """
    x, y = place
    best = 0.0
    for dy in (-12, -6, 0, 6):  # die Liste ist manchmal leicht verschoben
        patch = screen.image[y - 88 + dy : y - 68 + dy, max(0, x - 70) : x - 15]
        teal = cv2.inRange(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV), (80, 100, 100), (95, 255, 255))
        best = max(best, (teal > 0).mean())
    return bool(best > 0.6)


def given_heroes(screen: Screen) -> int:
    """So viele Helden gibt das Spiel vor. Sie stehen immer lückenlos am Anfang der Liste."""
    count = 0
    for place in PORTRAITS:
        if not is_given(screen, place):
            break
        count += 1
    return count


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
        if is_given(screen, (x, hit.y)):
            continue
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

    def survey(self, wanted: set[str], size: int = TEAM_SIZE) -> dict[str, Card]:
        """Sieht die Liste durch, bis die gesuchten und alle aufgestellten Helden gefunden sind."""
        try:
            found = self._read()
            while self.page < MAX_PAGES:
                if wanted <= set(found) and sum(card.placed for card in found.values()) >= size:
                    break
                self._scroll(1)
                here = self._read()
                new = {name: card for name, card in here.items() if name not in found}
                if not new:
                    break
                found |= new
            return found
        finally:
            self.top()  # auch bei einem Fehler, sonst sucht fill() in der falschen Ansicht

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


def prepare(bot: Bot, mode: str, skip: Iterable[frozenset[str]] = ()) -> frozenset[str]:
    """Stellt vor einem Kampf das beste Team auf. Geht das nicht, bleibt das bisherige stehen.

    skip: Diese Teams haben hier schon verloren. Gibt zurück, wer steht, oder nichts, wenn unbekannt.
    """
    if not bot.config["team"]["automatisch"]:
        return frozenset()
    for drag in (True, False):
        try:
            return _arrange(bot, mode, skip=skip, drag=drag)
        except NotChanged as error:
            log.info("Team bleibt wie es ist: %s", error)
            break
        except BotError as error:
            if not drag:
                raise
            log.info("%s Versuche es ohne Ziehen.", error)
    return frozenset()


def prepare_anywhere(bot: Bot, mode: str = STAGES, drag: bool = True) -> int:
    """Stellt das beste Team auch auf ungewohnten Feldern auf. Gibt zurück, wie viele Helden stehen.

    Bei Truhen und im Dream Realm sind die Plätze anders als in den Stages. Lässt sich dort niemand nach
    hinten ziehen (27.12.2026) oder ist drag aus, bleiben die Helden da, wo das Spiel sie hinstellt.
    Geht auch das nicht, kämpft das bisherige Team, freie Plätze füllt er auf.
    """
    if bot.config["team"]["automatisch"]:
        for way in (True, False) if drag else (False,):
            try:
                _arrange(bot, mode, drag=way)
                return TEAM_SIZE
            except NotChanged as error:
                log.info("Team bleibt wie es ist: %s", error)
                break
            except BotError as error:
                log.info("%s", error)
    return quick_fill(bot)


def prepare_faction(bot: Bot, faction: str) -> None:
    """Stellt für einen Turm die besten Helden der Fraktion auf und füllt mit den übrigen auf."""
    if bot.config["team"]["automatisch"]:
        try:
            arrange(bot, STAGES, faction)
        except BotError as error:
            log.info("Kein Team nach Rangliste: %s", error)
    if (count := fill_unlocked(bot)) == 0:
        raise BotError("Es ließ sich kein Held aufstellen")
    log.info("%d Helden stehen bereit.", count)


def fill_unlocked(bot: Bot) -> int:
    """Füllt freie Plätze mit den ersten Helden der Liste, die hier kämpfen dürfen."""
    screen = _formation(bot)
    for place in PORTRAITS:
        if (count := placed_heroes(screen)) >= TEAM_SIZE:
            return count
        if is_placed(screen, place) or is_locked(screen, place):
            continue
        bot.tap(place)
        screen = _formation(bot)
    return placed_heroes(screen)


def arrange(bot: Bot, mode: str = STAGES, faction: str = "") -> int:
    """Wie _arrange, gibt aber zurück, wie viele Helden stehen."""
    _arrange(bot, mode, faction)
    return TEAM_SIZE


def _arrange(
    bot: Bot, mode: str, faction: str = "", skip: Iterable[frozenset[str]] = (), drag: bool = True
) -> frozenset[str]:
    """Tauscht falsche Helden gegen das beste Team für den Modus aus. Gibt zurück, wer steht.

    Steht das richtige Team schon richtig da, tippt der Bot nichts an. Sonst nimmt er alle herunter und
    stellt neu auf, jeden auf seinen Platz (places.py). Den Helden an der Spitze stellt er zuletzt auf,
    denn dort landet jeder neue Held. Ohne drag zieht er niemanden. Dann kommen die Nahkämpfer zuerst.
    """
    pictures = portraits.load(bot.data_dir)
    if not pictures:
        raise NotChanged("noch keine Heldenbilder, bitte helden_scan starten")
    if _all_given(bot):
        log.info("Das Spiel gibt alle Helden vor, das Team bleibt so.")
        bot.note("Das Spiel hat das Team vorgegeben")
        return frozenset()
    heroes, goal, before, seen, power, why = _plan(bot, mode, faction, pictures, skip)
    names = [entry[0].name for entry in goal]
    wanted = {key(name) for name in names}
    # Bei einer Fraktion mit weniger als fünf Helden in der Rangliste steht noch jemand anders dabei.
    targets = places.layout(goal)
    same = set(before) == wanted and not (drag and _wrong_places(_formation(bot), wanted, targets))
    if same or (faction and wanted <= set(before)):
        log.info("Das beste Team für %s steht schon.", mode)
        return frozenset(wanted)
    log.info("Stelle das Team für %s auf: %s", mode, ", ".join(names))
    bot.save_debug("team_vorher")
    for name in before:
        _take_down(bot, heroes.show(name, seen[name]))
    taken: list[Point] = []
    for entry in sorted(goal, key=lambda e: _turn(e, targets, drag)):
        name = key(entry[0].name)
        if not _place(bot, entry, heroes.show(name, seen[name]), taken, targets[name] if drag else None):
            _restore(bot, heroes, before, seen)
            raise BotError(
                f"{entry[0].name} ließ sich nicht richtig aufstellen, bitte das Team einmal selbst prüfen."
            )
    heroes.top()
    accepted[frozenset(wanted)] = taken
    bot.save_debug("team_neu")
    bot.note(f"Team für {mode}: {', '.join(names)} (Kampfkraft {power} -> {_power(bot.look())})")
    bot.note(f"Quelle: {why}")
    return frozenset(wanted)


# Wo ein Team zuletzt wirklich stand. Ist ein Platz gesperrt, stellt er es sonst jedes Mal neu auf.
accepted: dict[frozenset[str], list[Point]] = {}


def _wrong_places(screen: Screen, wanted: set[str], targets: dict[str, Point]) -> bool:
    """Steht jemand auf einem Platz, den die Aufstellung nicht vorsieht? Wer dort steht, sieht er nicht."""
    if given_heroes(screen):
        return False
    good = [*targets.values(), *accepted.get(frozenset(wanted), [])]
    return any(places.near(h, places.FIELD) and not places.near(h, good) for h in hexes(screen))


def _turn(entry: Entry, targets: dict[str, Point], drag: bool) -> tuple[bool, bool]:
    """Reihenfolge beim Aufstellen."""
    back = places.belongs_back(entry)
    return (targets[key(entry[0].name)] == places.TIP, not back) if drag else (back, False)


def _all_given(bot: Bot) -> bool:
    try:
        return given_heroes(_formation(bot)) >= TEAM_SIZE
    except BotError as error:
        raise NotChanged(str(error)) from error


def is_best(bot: Bot, mode: str = STAGES) -> bool:
    """Sieht nur nach, ob das beste Team schon steht."""
    try:
        _, goal, before, *_ = _plan(bot, mode, "", portraits.load(bot.data_dir))
    except NotChanged:
        return False
    return set(before) == {key(entry[0].name) for entry in goal}


def _plan(
    bot: Bot,
    mode: str,
    faction: str,
    pictures: dict[str, np.ndarray],
    skip: Iterable[frozenset[str]] = (),
):
    """Bestimmt das beste Team und wer gerade steht. Hier tippt der Bot noch keinen Helden an."""

    def choose(entries: list[Entry]) -> tuple[list[Entry], str]:
        if mode == STAGES and not faction and free == TEAM_SIZE:
            return teams.pick(bot.data_dir, entries, kinds, skip)
        return teams.choose(mode, entries, kinds, faction, free)

    try:
        ranked = formation.own_heroes(bot, mode)[1]
        ranked = [e for e in ranked if key(e[0].name) in pictures]
        screen = _formation(bot)
        free = TEAM_SIZE - given_heroes(screen)
        heroes = HeroList(bot, pictures)
        kinds = load_kinds(bot.data_dir)
        first, _ = choose(ranked)
        if skip and not first:
            raise BotError("kein anderes Team mehr übrig")
        seen = heroes.survey({key(e[0].name) for e in first}, free)
    except BotError as error:
        raise NotChanged(str(error)) from error
    goal, why = choose([e for e in ranked if key(e[0].name) in seen])
    log.info("Team für %s nach %s", mode, why)
    if len(goal) < (1 if faction else free):
        raise NotChanged(f"nur {len(goal)} passende Helden gefunden")
    before = [name for name, card in seen.items() if card.placed]
    return heroes, goal, before, seen, _power(screen), why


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


def fill(bot: Bot) -> int:
    """Füllt freie Plätze mit den besten freien Helden. Gibt zurück, wie viele danach stehen."""
    screen = _formation(bot)
    given = given_heroes(screen)
    if (count := given + placed_heroes(screen)) >= TEAM_SIZE:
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
        spot = places.BACK if places.belongs_back(entry) else places.TIP
        if _place(bot, entry, (hit.x, hit.y), [], spot):
            added.append(entry[0].name)
        count = given + placed_heroes(_formation(bot))
    if added:
        bot.note(f"Team aufgefüllt mit {', '.join(added)}")
        bot.save_debug("aufgefuellt")
    return count


def quick_fill(bot: Bot) -> int:
    """Tippt die ersten Helden der Liste an, bis das Team voll ist. Das sind die stärksten.

    Das Spiel sucht die Plätze selbst aus. Das geht schnell und klappt auch auf ungewohnten Feldern wie
    "Crystal Defense", auf denen arrange() am 27.12.2026 vierzehnmal scheiterte.
    """
    screen = _formation(bot)
    given = given_heroes(screen)
    count = given + placed_heroes(screen)
    for place in PORTRAITS:
        if count >= TEAM_SIZE:
            break
        if is_placed(bot.glance(), place):
            continue
        bot.tap(place, wait=0.8)
        count = given + placed_heroes(bot.glance())
    return count


def is_empty(screen: Screen, place: Point) -> bool:
    """Leeres graues Feld hinter dem letzten Helden. Gemessen: Streuung höchstens 9, Helden ab 44."""
    x, y = place
    return float(screen.image[y - 60 : y + 40, x - 55 : x + 55].std()) < 20


def few_heroes(screen: Screen) -> bool:
    """Neues Konto: Alle Helden passen in die beiden sichtbaren Reihen, dahinter sind Felder leer."""
    return not is_empty(screen, PORTRAITS[0]) and is_empty(screen, PORTRAITS[-2])


def hero_level(bot: Bot, screen: Screen, place: Point) -> int:
    """Level unten rechts im Bild, 0 = nicht lesbar. Groß gelesen, sonst fehlt manchmal die Zahl."""
    x, y = place
    crop = screen.image[y + 55 : y + 105, x - 10 : x + 75]
    crop = cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    lines = bot.reader(cv2.copyMakeBorder(crop, 40, 40, 40, 40, cv2.BORDER_REPLICATE))
    text = " ".join(ln.text for ln in sorted(lines, key=lambda ln: ln.x))
    found = re.search(r"L[a-z1I]{1,3}\W*(\d{1,3})\s*$", text)
    return int(found[1]) if found else 0


def fill_by_level(bot: Bot) -> int:
    """Füllt freie Plätze mit den Helden mit dem höchsten Level. Gibt zurück, wie viele stehen.

    Am Anfang hat jeder Held sein eigenes Level. Dann hilft ein guter Rang wenig, und ein helden_scan
    ist auch noch nicht nötig (neues Konto von Fynkenflug, 28.12.2026: Level 10, 7, 5 und viermal 1).
    """
    screen = _formation(bot)
    given = given_heroes(screen)
    if (count := given + placed_heroes(screen)) >= TEAM_SIZE:
        return count
    free = [
        p
        for p in PORTRAITS[given:]
        if not (is_empty(screen, p) or is_placed(screen, p) or is_locked(screen, p))
    ]
    levels = {place: hero_level(bot, screen, place) for place in free}
    for place in sorted(free, key=lambda p: -levels[p]):
        if count >= TEAM_SIZE:
            break
        bot.tap(place)
        count = given + placed_heroes(_formation(bot))
    bot.note(f"{count} Helden nach Level aufgestellt")
    return count


def fill_slots(bot: Bot) -> None:
    """Stellt so viele Helden auf, wie die Männchen erlauben, Schadenshelden zuerst."""
    state = slots(_formation(bot))
    if state is None or state[0] >= state[1]:
        return
    log.info("Hier dürfen nur %d Helden kämpfen.", state[1])
    for name, place in _slot_choices(bot):
        screen = _formation(bot)
        if is_placed(screen, place):
            continue
        bot.tap(place)
        now = slots(_formation(bot))
        if now is None or now[0] > state[0]:
            log.info("Aufgestellt: %s", name)
            state = now or (state[1], state[1])
        if state[0] >= state[1]:
            return
    raise BotError(f"Nur {state[0]} von {state[1]} Helden ließen sich aufstellen.")


def _slot_choices(bot: Bot) -> Iterator[tuple[str, Point]]:
    """Die besten eigenen Helden. Ohne Rangliste oder Bilder die ersten der Liste, das sind die stärksten."""
    try:
        ranked = formation.own_heroes(bot)[1]
        # Allein nützt ein Tank oder Unterstützer wenig.
        ranked = sorted(ranked, key=lambda e: bool(e[2]) and e[2].split()[-1] in team.ROLES)
        heroes = HeroList(bot, portraits.load(bot.data_dir))
        names = {key(e[0].name): e[0].name for e in ranked[:MAX_CHOICES]}
        seen = heroes.survey(set(names), 0)
        for name in names:
            if name in seen:
                yield names[name], heroes.show(name, seen[name])
        heroes.top()
    except (BotError, NotChanged) as error:
        log.info("Kein Held nach Rangliste möglich: %s", error)
    for number, place in enumerate(PORTRAITS, 1):
        yield f"Held {number} der Liste", place


def _formation(bot: Bot) -> Screen:
    screen = bot.look()
    if screen.popup() or screen.find("Battle", region=BATTLE_AREA) is None:
        raise BotError("Beim Aufstellen kam ein anderer Bildschirm.")
    return screen


def _place(bot: Bot, entry: Entry, place: Point, taken: list[Point], target: Point | None) -> bool:
    """Stellt einen Helden auf. Bei False steht er danach nicht auf dem Feld.

    target: sein Platz auf dem Feld, None = er bleibt da, wo das Spiel ihn hinstellt.

    taken: Plätze der Helden, die der Bot schon aufgestellt hat. Der neue kommt dazu.
    """
    name = entry[0].name
    first = _formation(bot)
    count = placed_heroes(first, place[1])
    occupied = [*hexes(first), *taken]
    bot.tap(place)
    screen = _formation(bot)
    if not is_placed(screen, place) or placed_heroes(screen, place[1]) != count + 1:
        log.info("%s ließ sich nicht aufstellen.", name)
        if is_placed(screen, place):
            _take_down(bot, place)
        return False
    if target is None:
        return True
    start = _new_hex(bot, occupied)
    try:
        if start is None:
            raise Lost("auf dem Feld nicht zu finden")
        taken.append(_drag(bot, entry, start, target, occupied, place))
        return True
    except Lost as error:
        if not places.belongs_back(entry) and is_placed(_formation(bot), place):
            return True  # vorn ist er überall richtig
        bot.save_debug("nicht_hinten")
        log.info("%s: %s, nehme ihn wieder herunter.", name, error)
    _take_down(bot, place)
    return False


def _take_down(bot: Bot, place: Point) -> None:
    for _ in range(2):  # ein Tipp kann verloren gehen
        if not is_placed(_formation(bot), place):
            return
        bot.tap(place)
    if is_placed(_formation(bot), place):
        raise BotError("Ein Held ließ sich nicht wieder vom Feld nehmen.")


def hexes(screen: Screen) -> list[Point]:
    """Die besetzten Plätze auf dem Feld, auch die der Gegner.

    Über jedem Helden steht sein Level, immer gleich weit über der Mitte seines Platzes. Gemessen an
    sechs echten Bildern. Links kann die Texterkennung ein Symbol mitlesen, deshalb zählt der rechte
    Rand. Stehen zwei Helden nebeneinander, liest sie beide Level manchmal als eine Zeile.
    """
    found = []
    for line in screen.lines:
        levels = len(re.findall(r"L[vy][l1I]?\W*\d", line.text))
        if 150 < line.y < 900:
            right = 2 * line.x - line.left
            found += [(right - 53 - HEX_WIDTH * k, line.y + LEVEL_ABOVE) for k in range(levels)]
    return found


def _new_hex(bot: Bot, occupied: list[Point]) -> Point | None:
    """Der Platz, der gerade dazugekommen ist. Eine Anzeige kann kurz verdeckt sein."""
    for _ in range(4):
        new = [place for place in hexes(_formation(bot)) if not places.near(place, occupied)]
        if len(new) == 1:
            return new[0]
        bot.sleep(0.7)
    return None


def _drag(bot: Bot, entry: Entry, start: Point, target: Point, others: list[Point], card: Point) -> Point:
    """Zieht einen Helden vom Platz start auf target. Gibt zurück, wo er dann steht.

    Ist der Platz gesperrt, nimmt der Bot den nächsten passenden. Ein Nahkämpfer darf vorn bleiben.
    """
    if places.near(start, [target]):
        return start
    first = start
    for goal in places.choices(entry, target, start)[:MAX_DRAGS]:
        if places.near(goal, others) or not (60 < goal[0] < 1020 and 640 < goal[1] < 1030):
            continue
        if places.near(goal, [start]):
            return start
        bot.device.swipe(*start, *goal, 800)
        bot.sleep(1.5)
        if not is_placed(_formation(bot), card):
            raise Lost("beim Ziehen vom Feld gefallen")
        now = _new_hex(bot, others)
        log.info("Gezogen: %s -> %s, steht jetzt bei %s", start, goal, now)
        if now is None:
            raise Lost("nach dem Ziehen nicht zu finden")
        if places.near(now, [goal]):
            return now
        start = now
    if places.belongs_back(entry) and places.depth(start) < places.depth(first) + 0.4:
        raise Lost("kam nicht nach hinten")
    return start
