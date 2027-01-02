"""Helden stärker machen: gemeinsam leveln und bessere Ausrüstung anlegen.

Alle Helden teilen sich das Level des schwächsten der fünf Haupthelden
("Hands of Resonance"). Fortgeschrittene Konten haben dafür "Level Up All".
Bei neuen levelt der Bot die fünf einzeln und gleichmäßig, die übrigen ziehen mit. Aufstiege und exklusive Ausrüstung bleiben
Handarbeit, weil die Materialien dafür selten sind.
"""

from __future__ import annotations

import logging
import re

import cv2
import numpy as np

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..guide import store
from ..vision import LOWER, Line, Screen
from . import hands

log = logging.getLogger("afkbot")

HALL = (620, 1830)
HALL_LABELS = ("Artifacts", "Equipment")
FIRST_HERO = (130, 1050)  # bei fortgeschrittenen Konten
LEVEL_REGION = (0.2, 0.65, 0.8, 1.0)
HERO_LEVEL = re.compile(r"L[vy]i?[l1I]?\W*(\d{1,3})")  # auch "Lvil. 120" (31.12.2026)
HERO_GAP = 204  # Abstand der fünf Haupthelden
# "Level Up" auf der Heldenseite. Links daneben liegt "Ascend", das bleibt Handarbeit.
# Ab Level 60 kommt davor manchmal eine Seite "Upgrade", dort steht der Knopf weiter links.
HERO_BUTTON = (0.5, 0.9, 0.95, 0.945)
# Großes Level rechts auf der Heldenseite, zum Beispiel "Level140"
PAGE_LEVEL = re.compile(r"(?:Level)?\W*(\d{1,3})")
PAGE_LEVEL_X, PAGE_LEVEL_Y = 600, (1380, 1530)
LEVEL_GAP = "within 10 levels"  # statt des Knopfs: Die Haupthelden dürfen höchstens 10 Level auseinander sein
# Kosten unter dem Knopf, zum Beispiel "983K/2480": vorhanden, dann nötig
COST = re.compile(r"(\d+(?:[.,]\d+)?)([KMB]?)/(\d+(?:[.,]\d+)?)([KMB]?)")
# Bereich mit den sechs Klassensymbolen: links, oben, rechts, unten
CLASS_AREA = (216, 520, 900, 1536)  # alle sechs Klassen, Support und Rogue stehen ganz oben
CHEST_AREA = (320, 1660, 960, 1760)  # Ausrüstungskisten unten in der Leiste
MAX_CHESTS = 8
MAX_UNLOCKS = 20


def open_hall(bot: Bot) -> None:
    bot.open_from_overview(HALL, "Resonating Hall", label="Resonating")
    if not bot.wait_until(lambda s: s.find(*HALL_LABELS)):
        raise BotError("Die Resonating Hall hat sich nicht geöffnet.")


def locked_heroes(screen: Screen) -> list[Line]:
    """Neue Helden stehen unter "Resonance Heroes" und tragen "Unlock" statt eines Levels."""
    title = screen.find("Resonance Heroes", contains=True)
    if title is None:
        return []
    found = [ln for ln in screen.find_all("Unlock") if ln.y > title.y + 100]
    return sorted(found, key=lambda ln: (ln.y, ln.x))


def unlock_heroes(bot: Bot) -> int:
    """Schaltet neue Helden frei (Plan 32). Die Halle muss offen sein.

    Ein Tipp auf den Helden genügt. Danach kommen "Treasure Obtained" mit "Tap to close" und das große
    Heldenbild mit "Tap to continue" (Bilder vom 30.12.2026). Kommt etwas anderes, hört er auf.
    """
    done = 0
    for _ in range(MAX_UNLOCKS):
        before = locked_heroes(bot.look())
        if not before or not bot.tap_point((before[0].x, before[0].y - 70), "Resonance Heroes", wait=3):
            break
        if not _close_new_hero(bot):
            bot.save_debug("held_freischalten")
            bot.note("Ein neuer Held ließ sich nicht freischalten, Bild siehe Ordner debug")
            if bot.handle_popup() is PopupResult.NONE and not bot.look().find(*HALL_LABELS):
                bot.back(wait=2)
            if not bot.look().find(*HALL_LABELS):
                open_hall(bot)
            break
        done += 1
    if done:
        store.forget_scan(bot.data_dir)  # der alte helden_scan kennt sie nicht
        bot.note(f"{done} neue Helden freigeschaltet")
    else:
        _look_for_unknown(bot)
    return done


def _look_for_unknown(bot: Bot) -> None:
    """Zeigt die Halle mehr Helden als der letzte Scan kennt, ist er veraltet. Am 30.12.2026 stand nur Valen darin."""
    screen = bot.look()
    title = screen.find("Hands of Resonance", contains=True)
    if title is None:
        return
    levels = sum(len(HERO_LEVEL.findall(ln.text)) for ln in screen.lines if title.y + 100 < ln.y < 1560)
    if new := store.unknown_heroes(bot.data_dir, levels - 2):  # ohne Chippy und Hammie
        bot.note(f"{new} neue Helden entdeckt, der helden_scan ist veraltet")


def _close_new_hero(bot: Bot) -> bool:
    """Schließt die Bilder nach dem Freischalten. True: Es kam mindestens eins, und die Halle ist wieder da."""
    shown = 0
    for _ in range(8):
        screen = bot.look()
        if hit := screen.find("Tap to close", "Tap to continue", contains=True):
            shown += 1
            bot.tap(hit, wait=2.5)
        elif screen.popup():
            return False
        elif screen.find(*HALL_LABELS):
            # Direkt nach dem Tipp kann die Halle noch kurz zu sehen sein.
            if shown or bot.wait_for("Tap to", contains=True, timeout=4) is None:
                return shown > 0
        else:
            bot.sleep(1.5)  # Zwischenbild, der Hinweis zum Weitertippen fehlt noch
    return False


def first_hero(screen: Screen) -> tuple[int, int]:
    """Mitte des ersten Heldenbildes. Das Level steht am unteren Rand des Bildes.

    Neue Konten haben oben die Reihe "Hands of Resonance" und darunter die übrigen
    Helden, der feste Punkt läge dort genau zwischen beiden Reihen.
    """
    title = screen.find("Hands of Resonance", contains=True)
    if title is None:
        return FIRST_HERO
    levels = [ln for ln in screen.lines if ln.y > title.y and re.search(r"L[vy][l1I]?\W*\d", ln.text)]
    if not levels:
        return FIRST_HERO
    top = min(ln.y for ln in levels)
    first = min((ln for ln in levels if ln.y < top + 40), key=lambda ln: ln.x)
    return first.x, first.y - 90


def _level_button(screen: Screen) -> Line | None:
    return screen.find("Level Up All", region=LEVEL_REGION)


def _prepare(bot: Bot) -> None:
    open_hall(bot)
    unlock_heroes(bot)
    if main_heroes(bot.look()):
        # Zuerst die richtigen fünf, sonst gehen die Rohstoffe an die falschen (Fynkenflug, 30.12.2026).
        hands.swap(bot)


def level_up(bot: Bot) -> None:
    _prepare(bot)
    if bot.wait_until(_level_button, timeout=6) is None:
        if main_heroes(bot.look()):
            _level_main_heroes(bot)
            return
        log.info("'Level Up All' ist gerade nicht verfügbar.")
        bot.save_debug("kein_level_knopf")
        return
    limit = bot.config["helden"]["max_levelschritte"]
    steps = unchanged = 0
    screen = bot.look()
    while steps < limit and unchanged < 2:
        button = _level_button(screen)
        if button is None:
            break
        before = {line.key for line in screen.lines}
        bot.tap(button, wait=2)
        screen = bot.look()
        result = bot.handle_popup(screen)
        if result in (PopupResult.COSTS, PopupResult.DECLINED):
            break
        if result is PopupResult.CONFIRMED:
            screen = bot.look()
        elif close := screen.find("Tap to close", contains=True):
            bot.tap(close)
            screen = bot.look()
        # Bleibt alles gleich, reichen die Rohstoffe nicht mehr.
        if {line.key for line in screen.lines} == before:
            unchanged += 1
        else:
            unchanged = 0
            steps += 1
    if steps < limit and main_heroes(bot.look()):
        # Für alle zugleich reicht es nicht mehr, dann einzeln weiter (Plan 31).
        _level_main_heroes(bot, steps)
        return
    bot.note(f"{steps} Levelschritte")


def main_heroes(screen: Screen) -> list[tuple[int, int, int]]:
    """Die fünf Haupthelden neuer Konten als (Level, x, y), der schwächste zuerst."""
    title = screen.find("Hands of Resonance", contains=True)
    if title is None:
        return []
    row = []
    for line in screen.lines:
        if title.y + 150 < line.y < title.y + 330:
            # Zwei Level in einer Zeile ("Lvl. 140Lvl.140"): Die Mitte läge genau zwischen den Helden, dort
            # tippte der Bot am 02.01.2027 den ganzen Tag ins Leere.
            levels = HERO_LEVEL.findall(line.text)
            first = line.x - (len(levels) - 1) * HERO_GAP // 2
            row += [(int(level), first + i * HERO_GAP, line.y - 90) for i, level in enumerate(levels)]
    return sorted(row)


def _read_main_heroes(bot: Bot) -> list[tuple[int, int, int]]:
    """Liest noch einmal nach, wenn ein Level nicht passen kann: Aus 106 wurde am 28.12.2026 eine 1."""
    heroes = main_heroes(bot.look())
    for _ in range(2):
        if not heroes or 2 * heroes[0][0] >= heroes[-1][0]:
            break
        bot.sleep(1)
        heroes = main_heroes(bot.look()) or heroes
    # Aus 140 blieb am 01.01.2027 eine 1, und der Bot öffnete den stärksten Helden noch einmal.
    highest = heroes[-1][0] if heroes else 0
    return [h for h in heroes if highest < 40 or 2 * h[0] >= highest]


def next_to_level(heroes: list[tuple[int, int, int]], blocked: set[int]) -> tuple[int, int, int] | None:
    """Welcher Hauptheld als Nächstes dran ist, als (Zielstufe, x, y).

    Der niedrigste zuerst. Jeder Schritt über einen Zehner (80 auf 81, 90 auf 91) kostet seltene Hero
    Essence. Reicht sie dafür nicht, steigen die anderen, aber nur bis zum nächsten Zehner. So bleibt
    die Essence für den niedrigsten gespart (Wunsch von MarmeladenSoos, 26.12.2026).

    Er geht in einem Besuch bis zum stärksten Helden oder bis zum nächsten Zehner. Vorher waren es nur
    fünf Level, dann ging er hinaus und gleich wieder in denselben Helden (28.12.2026).
    """
    usable = [h for h in heroes if h[0] not in blocked and not (blocked and h[0] % 10 == 0)]
    if not usable:
        return None
    level, x, y = usable[0]
    highest = usable[-1][0]
    ten = (level // 10 + 1) * 10
    target = ten if blocked or highest == level else highest
    return target, x, y


def _level_main_heroes(bot: Bot, steps: int = 0) -> None:
    """Zieht die fünf Haupthelden gleichmäßig hoch, bis die Rohstoffe nicht mehr reichen.

    Geht es beim schwächsten nicht weiter, levelt er alle, für die es noch reicht, den niedrigsten zuerst. steps: So viele
    Schritte gab es schon mit "Level Up All".
    """
    left = bot.config["helden"]["max_levelschritte"]
    last = 0
    blocked: set[int] = set()  # Level, für die gerade etwas fehlt. Die Kosten hängen nur am Level.
    try:
        while left > steps:
            heroes = _read_main_heroes(bot)
            if not heroes:
                raise BotError("Die Haupthelden in der Resonating Hall sind nicht lesbar.")
            # Bei gleichem Level kommt erst ein anderer dran, nicht wieder der von eben.
            order = sorted(heroes, key=lambda h: (h[0], h[1] == last))
            chosen = next_to_level(order, blocked)
            if chosen is None:
                log.info("Für keinen Haupthelden reichen die Rohstoffe.")
                break
            target, x, y = chosen
            last = x
            level = next(h[0] for h in heroes if h[1:] == (x, y))
            wanted = min(target - level, left - steps)
            bot.tap_point((x, y), "Hands of Resonance", wait=3)
            done = _level_hero(bot, wanted, level + wanted)
            if not _back_to_hall(bot):
                raise BotError("Finde nach dem Leveln nicht zur Resonating Hall zurück.")
            # Am 24.12.2026 öffnete der Bot denselben Helden 126 Mal, ohne dass ein Level dazukam.
            if [h[0] for h in main_heroes(bot.look())] == [h[0] for h in heroes]:
                log.info("Level %d geht gerade nicht weiter, versuche einen anderen Helden.", level)
                blocked.add(level)
                continue
            steps += done
            log.info("Held von Level %d um %d Level verbessert", level, done)
            if done < wanted:
                blocked.add(level + done)
    finally:
        bot.note(f"{steps} Levelschritte")


def _back_to_hall(bot: Bot) -> bool:
    """Auf Level 60 blieb nach einmal "Zurück" die Heldenseite offen (24.12.2026)."""
    if main_heroes(bot.look()):
        return True  # die Heldenseite ging gar nicht auf, "Zurück" führte aus der Halle hinaus
    for _ in range(3):
        _close_new_skill(bot, timeout=1)
        bot.back(wait=2)
        if bot.wait_until(main_heroes, timeout=6):
            return True
        if bot.look().find("Level Up", region=HERO_BUTTON, contains=True) is None:
            return False  # nicht mehr auf der Heldenseite, dann lieber nicht weiter zurück
    return False


def _close_new_skill(bot: Bot, timeout: float = 5) -> bool:
    """Bei manchen Leveln zeigt das Spiel erst eine neue Fähigkeit, mit "Tap to close" (25.12.2026)."""
    if not bot.wait_until(lambda s: s.find("Tap to close", contains=True) is not None, timeout=timeout):
        return False
    if close := bot.look().find("Tap to close", contains=True):
        bot.tap(close, wait=2)
    return True


def _is_upgrade_page(screen: Screen) -> bool:
    return screen.find("This level-up will", contains=True) is not None


def _affordable(bot: Bot, screen: Screen, button: Line) -> bool:
    """Der Knopf ist nur grün, wenn die Rohstoffe reichen, sonst grau."""
    area = screen.image[button.y - 35 : button.y + 30, button.x - 190 : button.x + 190]
    green = cv2.inRange(cv2.cvtColor(area, cv2.COLOR_BGR2HSV), (40, 70, 90), (80, 255, 255))
    if (green > 0).mean() < 0.4:
        return False
    # Links daneben steht "0/1", das gehört zu "Ascend".
    below = [ln for ln in screen.lines if 20 < ln.y - button.y < 90 and abs(ln.x - button.x) < 260]
    if any(ln.text.count("/") > 1 for ln in below):
        # Zwei Kosten dicht nebeneinander, vielleicht ohne Lücke gelesen. Der Ausschnitt allein wird genauer.
        x1, y1 = max(0, button.x - 260), button.y + 20
        below = bot.reader(screen.image[y1 : button.y + 90, x1 : button.x + 260])
    costs = [m for ln in below for m in COST.finditer(ln.text)]
    return all(_number(m[1], m[2]) >= _number(m[3], m[4]) for m in costs)


def _number(digits: str, unit: str) -> float:
    return float(digits.replace(",", ".")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[unit]


def page_level(screen: Screen) -> int | None:
    """Das Level auf der Heldenseite."""
    top, bottom = PAGE_LEVEL_Y
    for line in screen.lines:
        found = PAGE_LEVEL.fullmatch(line.text.strip())
        if found and line.x > PAGE_LEVEL_X and top < line.y < bottom:
            return int(found[1])
    return None


def _missing(bot: Bot, wanted: int, target: int) -> int:
    """Wie viele Level fehlen noch? Unlesbares und Unmögliches zählt nicht."""
    level = page_level(bot.look())
    return target - level if level is not None and target - wanted <= level < target else 0


def _level_hero(bot: Bot, wanted: int, target: int) -> int:
    """Tippt auf der Heldenseite auf "Level Up", bis target erreicht ist. Gibt zurück, wie oft es gewirkt hat.

    Am Ende vergleicht er mit dem Level auf der Seite: Am 01.01.2027 hatte er sich verzählt, ging bei 139
    hinaus und für das letzte Level noch einmal hinein.

    Tut sich nichts, sieht er noch zweimal hin: Am 31.12.2026 hörte er nach einem Level auf, vermutlich weil
    nach Level 120 erst eine Animation lief.
    """
    done = idle = 0
    while done < wanted:
        step = _level_step(bot)
        if step is None:
            return done
        done += step == "level"
        idle = idle + 1 if step == "nichts" else 0
        if idle > 2:
            return _halted(bot, bot.look(), done)
        if done >= wanted:
            done = wanted - _missing(bot, wanted, target)
    return done


def _level_step(bot: Bot) -> str | None:
    """Ein Tipp auf "Level Up": "level", "seite" (erst etwas anderes war zu sehen), "nichts" oder None = Schluss."""
    screen = bot.look()
    button = screen.find("Level Up", region=HERO_BUTTON)
    if button is None:
        if screen.find(LEVEL_GAP, contains=True):
            log.info("Erst müssen die anderen Haupthelden nachziehen.")
            return None
        if main_heroes(screen):
            log.info("Die Heldenseite hat sich nicht geöffnet.")
            return None
        return "seite" if _close_new_skill(bot) else "nichts"
    if not _affordable(bot, screen, button):
        log.info("'Level Up' ist grau, die Rohstoffe reichen nicht.")
        return None
    upgrade_page = _is_upgrade_page(screen)
    before = {line.key for line in screen.lines}
    bot.tap(button, wait=1)
    screen = bot.look()
    if screen.popup():
        if bot.handle_popup(screen) is not PopupResult.CLOSED:
            bot.save_debug("leveln")
            return None
        screen = bot.look()
    elif close := screen.find("Tap to", contains=True):
        bot.tap(close)
        screen = bot.look()
    if {line.key for line in screen.lines} == before:
        bot.sleep(2)
        if {line.key for line in bot.look().lines} == before:
            return "nichts"
    # Erst die Seite geöffnet, dort muss der Bot noch bestätigen.
    return "seite" if not upgrade_page and _is_upgrade_page(screen) else "level"


def _halted(bot: Bot, screen: Screen, done: int) -> int:
    """Der Knopf war grün oder fehlte, trotzdem ging nichts mehr. Das Bild soll zeigen, warum."""
    log.info("'Level Up' bewirkt nichts mehr.")
    bot.save_debug("leveln_halt", screen)
    return done


def new_item_marks(
    image: np.ndarray, area_of: tuple[int, int, int, int] = CLASS_AREA
) -> list[tuple[int, int]]:
    """Orange Ausrufezeichen an Klassen, für die es bessere Ausrüstung gibt, oder an Kisten."""
    x1, y1, x2, y2 = area_of
    area = image[y1:y2, x1:x2]
    hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (4, 150, 200), (30, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    marks = []
    for x, y, w, h, size in stats[1:count].tolist():
        if not (14 <= w <= 45 and 24 <= h <= 55 and h > w and size > 0.6 * w * h):
            continue
        # Das Ausrufezeichen selbst ist cremefarben, also deutlich heller als das Orange.
        white = (area[y : y + h, x : x + w].min(axis=2) > 145).mean()
        if 0.03 < white < 0.5:
            marks.append((x1 + x + w // 2, y1 + y + h // 2))
    return sorted(marks, key=lambda p: (p[1], p[0]))


def equip(bot: Bot) -> None:
    open_hall(bot)
    bot.tap(bot.need("Equipment"), wait=4)
    bot.save_once("ausruestung_offen")
    chests = _open_chests(bot)

    equipped = 0
    skipped: set[tuple[int, int]] = set()
    for _ in range(12):
        marks = new_item_marks(bot.look().image)
        mark = next((m for m in marks if (m[0] // 40, m[1] // 40) not in skipped), None)
        if mark is None:
            break
        if _equip_class(bot, mark):
            equipped += 1
        # Jede Klasse nur einmal, auch wenn die Markierung stehen bleibt.
        skipped.add((mark[0] // 40, mark[1] // 40))
    if chests:
        bot.note(f"{chests} Mal Ausrüstungskisten geöffnet")
    bot.note(f"Ausrüstung bei {equipped} Klassen verbessert")


def _open_chests(bot: Bot) -> int:
    """Öffnet Ausrüstungskisten: im Fenster mit "Open All" und einzeln unten in der Leiste.

    In der Leiste haben Kisten, die sich öffnen lassen, ein Ausrufezeichen. Die übersah der Bot bis zum
    27.12.2026. Kisten mit einem Schloss sind noch zu.
    """
    opened = 0
    for _ in range(MAX_CHESTS):
        screen = bot.look()
        if button := screen.find("Open All"):
            bot.tap(button, wait=3)
        elif marks := new_item_marks(screen.image, CHEST_AREA):
            x, y = marks[0]
            if not bot.tap_point((x - 50, y + 75), "Chests", wait=2.5):
                break
            bot.save_debug("ausruestung_kiste")  # davon gibt es noch kein Bild
            bot.tap_text("Open All", "Open", timeout=2, wait=3)
        else:
            break
        opened += 1
        for _ in range(3):  # Belohnung und Vergleich mit der alten Ausrüstung
            if not bot.close_reward(timeout=3):
                break
        if marks_left(bot, screen):
            break
    return opened


def marks_left(bot: Bot, before: Screen) -> bool:
    """Hat sich an den Kisten nichts geändert, hört er auf, statt immer dieselbe anzutippen."""
    old = new_item_marks(before.image, CHEST_AREA)
    if not old:
        return False
    after = bot.look()
    x1, y1, x2, y2 = CHEST_AREA
    same = cv2.absdiff(before.image[y1 : y2 + 110, x1:x2], after.image[y1 : y2 + 110, x1:x2]).mean() < 3
    return bool(same and new_item_marks(after.image, CHEST_AREA) == old)


def _equip_class(bot: Bot, mark: tuple[int, int]) -> bool:
    x, y = mark
    # Die Markierung sitzt oben an einer Ecke des Klassensymbols.
    for dx in (-35, 35):
        if not bot.tap_point((x + dx, y + 45), wait=2):
            break
        if bot.tap_text("Quick Equip", region=LOWER, timeout=4, wait=2.5):
            bot.handle_popup()
            bot.back(wait=3)
            return True
    log.warning("Ausrüstung bei einer Markierung nicht gefunden.")
    bot.save_once("ausruestung")
    return False
