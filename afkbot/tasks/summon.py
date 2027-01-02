"""Helden beschwören, nur mit vorhandenen Einladungen und nie mit Diamanten.

Vor jedem Tipp prüft der Bot am Bild: Der Reiter "All-Hero" ist gewählt, unter dem Knopf steht
dieselbe Einladung wie oben in der Leiste, und die Zahl darunter ist durch den Vorrat gedeckt.
Ist etwas davon nicht sicher zu erkennen, beschwört er nicht. Jede Rückfrage lehnt er ab.
Alle Positionen stammen aus dem echten Spiel vom 23.12.2026.

Mit bis_wunschliste = true beschwört er, solange an "Wish List" oben rechts ein Schloss hängt, auch wenn der
Probelauf an ist. Das Schloss verschwindet nach 30 Beschwörungen (Hinweis im Spiel, 30.12.2026). Danach gilt
wieder probelauf: An hebt er die restlichen Einladungen auf, bis die Wunschliste eingestellt ist (Plan 25).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import cv2
import numpy as np

from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..vision import LOWER, Line, Screen
from . import wishes

log = logging.getLogger("afkbot")

COUNT_FILE = "beschwoerungen.txt"
MYSTICAL_HOUSE = (310, 1830)
TAB_NAMES = ("Rate Up", "All-Hero", "Epic")  # wo sie liegen, wechselt mit den Events
TAB_LABELS = (0.0, 0.95, 1.0, 1.0)
TAB_ROWS = slice(1650, 1860)

# Ausschnitte als x1, y1, x2, y2
STOCK_ICON = (310, 22, 352, 52)
STOCK_NUMBER = (385, 8, 480, 64)
# Anzahl -> Symbol und Zahl unter dem Knopf
COSTS = {
    1: ((200, 1588, 262, 1640), (245, 1590, 300, 1638)),
    10: ((740, 1588, 802, 1640), (790, 1590, 840, 1638)),
}
SAME_ICON = 0.75  # echte Einladung 0,87 bis 0,94, Diamant und andere Symbole unter 0,4
# Schloss an "Wish List", je Zeile 33 Punkte, oben links bei LOCK_AT
LOCK = """
000000000 000000000 000000000 000000000 0000fe000 0003ff000 0007ff800 000fcfc00 000f83e00 000f83e00 000f03e00 000f03e00 000f03e00 000f83e00 007ffff80 00fffffe0 00fffffe0 00ffcfff0 00ff83ff0 00ff83ff0 00ff83ff0 00ff87ff0 00ffc7ff0 00ffc7ff0 00ffc7ff0 00ff83fe0 007f87f80 001ffff00 000fffc00 0003ff800 0001fe000 00007c000 000030000 000000000 000000000 000000003
"""
LOCK_WIDTH = 33
LOCK_AT = (895, 86)
LOCK_MATCH = 0.8
WISH_LIST = (0.7, 0.08, 1.0, 0.12)
MAX_STEPS = 15
NO_LIMIT = 10_000  # mehr Einladungen liest der Bot ohnehin nicht


def run(bot: Bot) -> None:
    config = bot.config["beschwoeren"]
    tens = config["nur_zehner"]
    limit = config["pro_tag"]  # 0 = kein Tageslimit, es zählt nur der Vorrat
    if tens and 0 < limit < 10:
        raise BotError("Mit nur_zehner = true muss pro_tag unter [beschwoeren] 0 oder mindestens 10 sein.")
    done = _done_today(bot.data_dir) if limit else 0
    left = limit - done if limit else NO_LIMIT
    if left < (10 if tens else 1):
        bot.note(f"Tageslimit fürs Beschwören erreicht ({done} von {limit})")
        return
    _open_tavern(bot)
    try:
        _daily_wish_list(bot)
        if config["bis_wunschliste"] and (
            config["probelauf"] or wish_list_locked(_check(bot, wanted=False)[0])
        ):
            _until_wish_list(bot, done, left)
        elif config["probelauf"]:
            screen, stock = _check(bot)
            amount = _amount(left, stock, tens)
            if amount == 0:
                bot.note(f"Erst {stock} von 10 Einladungen, spare weiter")
                return
            _need_offer(bot, screen, amount)
            total = min(left, stock) // 10 * 10 if tens else min(left, stock)
            bot.note(f"Probelauf: {stock} Einladungen, würde {total} Mal beschwören")
        else:
            _summon(bot, done, left, tens)
    finally:
        bot.goto_overview()


def wish_list_locked(screen: Screen) -> bool:
    """Hängt sicher ein Schloss an "Wish List"? Im Zweifel nein, dann beschwört er nicht."""
    if not screen.find("Wish List", region=WISH_LIST):
        return False
    shape = np.array([[int(b) for b in f"{int(r, 16):0{LOCK_WIDTH}b}"] for r in LOCK.split()], np.uint8) * 255
    (x, y), (height, width) = LOCK_AT, shape.shape
    area = screen.image[y - 4 : y + height + 4, x - 4 : x + width + 4].min(axis=2)
    if area.std() < 1:
        return False
    return float(cv2.matchTemplate(area, shape, cv2.TM_CCOEFF_NORMED).max()) >= LOCK_MATCH


def _until_wish_list(bot: Bot, done: int, left: int) -> None:
    """Nur mit "Recruit 10", denn das bringt sicher einen Helden ab A-Level."""
    screen, stock = _check(bot, wanted=False)
    if wish_list_locked(screen):
        if stock == 0:
            raise NotAvailable("Keine Einladungen vorhanden")
        _summon(bot, done, left, tens=True, go_on=wish_list_locked)
        screen, stock = _check(bot, wanted=False)
        if wish_list_locked(screen) or not bot.config["beschwoeren"]["probelauf"]:
            return  # noch nicht offen, oder er beschwört beim nächsten Mal ganz normal weiter
    if not screen.find("Wish List", region=WISH_LIST):
        bot.save_debug("beschwoeren", screen)
        raise BotError("'Wish List' ist nicht zu lesen, beschwöre nichts. Bild siehe Ordner debug.")
    bot.note(f"Die Wunschliste ist offen, hebe {stock} Einladungen dafür auf")
    _daily_wish_list(bot)


def _daily_wish_list(bot: Bot) -> None:
    """Vor dem Beschwören, sonst gehen die Einladungen an die falschen Helden."""
    if bot.config["beschwoeren"]["wunschliste_einstellen"] and wishes.due(bot.data_dir):
        _set_wish_list(bot)


def set_wish_list(bot: Bot) -> None:
    """Eigene Aufgabe "wunschliste": die Liste jetzt einstellen, ohne zu beschwören."""
    _open_tavern(bot)
    try:
        if not _set_wish_list(bot):
            raise NotAvailable("Die Wunschliste ist noch nicht offen")
    finally:
        bot.goto_overview()


def _set_wish_list(bot: Bot) -> bool:
    """Tauscht Helden auf der Wunschliste aus (wishes.py). False: Sie ist noch gesperrt oder nicht zu lesen."""
    screen, _ = _check(bot, wanted=False)
    hit = screen.find("Wish List", region=WISH_LIST)
    if hit is None or wish_list_locked(screen) or bot.price_near(screen, (hit.x, hit.y)):
        return False
    bot.tap((hit.x, hit.y - 55), wait=3)
    if not bot.wait_for(wishes.TITLE, contains=True, timeout=6):
        return False
    wishes.update(bot)
    return True


def _summon(
    bot: Bot, done: int, left: int, tens: bool, go_on: Callable[[Screen], bool] = lambda _screen: True
) -> None:
    """go_on: schaut vor jeder Beschwörung auf das Fenster. False: Es ist genug."""
    used = 0
    try:
        while left > used:
            screen, stock = _check(bot, wanted=used == 0)
            if not go_on(screen):
                break
            amount = _amount(left - used, stock, tens)
            if amount == 0:
                if not used:
                    bot.note(f"Erst {stock} von 10 Einladungen, spare weiter")
                break
            button = _need_offer(bot, screen, amount)
            # Vor dem Tipp zählen: Bricht danach etwas ab, bleibt ein eingestelltes Tageslimit gültig.
            if left != NO_LIMIT:
                _save_count(bot.data_dir, done + used + amount)
            bot.tap(button, wait=5)
            _leave_result(bot)
            _, rest = _check(bot, wanted=False)
            if rest == stock:
                # Der Zähler bleibt stehen: Vielleicht hat das Spiel nur langsam reagiert.
                raise BotError("Der Tipp auf 'Recruit' hat nichts bewirkt, bitte einmal selbst nachsehen.")
            used += amount
            if rest != stock - amount:
                raise BotError(f"Einladungen vorher {stock}, danach {rest}. Das passt nicht, höre auf.")
            log.info("Beschworen: %d, noch %d Einladungen", used, rest)
    finally:
        if used:
            bot.note(f"{used} Mal mit Einladungen beschworen")


def _open_tavern(bot: Bot) -> None:
    bot.open_from_overview(MYSTICAL_HOUSE, "Mystical House", "Mystical")
    screen = bot.look()
    tavern = screen.find("Noble Tavern", contains=True)
    if tavern is None or bot.price_near(screen, (tavern.x, tavern.y)):
        bot.save_debug("mystical_house", screen)
        raise NotAvailable("'Noble Tavern' nicht gefunden, Bild siehe Ordner debug")
    bot.tap(tavern, wait=4)
    if not bot.wait_until(_in_tavern):
        bot.save_debug("beschwoeren")
        raise BotError("Das Beschwörungsfenster sieht anders aus als erwartet.")
    screen = bot.look()
    if not _all_hero(screen) and (tab := screen.find("All-Hero", region=LOWER, contains=True)):
        bot.tap(tab, wait=3)


def _button(screen: Screen, amount: int) -> Line | None:
    # Genau vergleichen: Die sonst übliche Toleranz hielte "Recruit 1" und "Recruit 10" für gleich.
    for line in screen.lines:
        if 1500 < line.y < 1600 and re.fullmatch(rf"Recruit\s*{amount}", line.text.strip(), re.I):
            return line
    return None


def _in_tavern(screen: Screen) -> bool:
    return bool(_button(screen, 1) and _button(screen, 10) and screen.find("Prize Pool"))


def _all_hero(screen: Screen) -> bool:
    """Um das Bild des gewählten Reiters liegt ein grüner Ring.

    Am 01.01.2027 lag "All-Hero" weiter rechts, weil "Rate Up Choice" dazugekommen war. Deshalb über den Text.
    """
    hit = screen.find("All-Hero", region=TAB_LABELS, contains=True)
    if hit is None:
        return False
    mine = hit.x
    hsv = cv2.cvtColor(screen.image[TAB_ROWS], cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (56, 151, 151), (84, 255, 255)) > 0

    def ring(x: int) -> int:
        return int(green[:, max(0, x - 125) : x + 125].sum())

    others = [
        ring(ln.x)
        for ln in screen.find_all(*TAB_NAMES, region=TAB_LABELS, contains=True)
        if abs(ln.x - mine) > 125
    ]
    return ring(mine) > 1200 and ring(mine) > max(others, default=0)


def _check(bot: Bot, wanted: bool = True) -> tuple[Screen, int]:
    """Prüft Fenster und Reiter und liest den Vorrat an Einladungen."""

    def ready(screen: Screen) -> tuple[Screen, int] | None:
        if screen.find("from your Wish List", contains=True):
            # Die Übersicht ging am 02.01.2027 von selbst auf und verdeckte alles.
            if not bot.close_reward(timeout=1):
                bot.back(wait=2)
            return None
        if not (_in_tavern(screen) and _all_hero(screen)):
            return None
        # Nach dem Beschwören verdeckt kurz ein Hinweis wie "Covenant Letter Enhanced" den Vorrat.
        stock = _number(bot, screen, STOCK_NUMBER)
        return None if stock is None else (screen, stock)

    found = bot.wait_until(ready, timeout=20)
    if found is None:
        bot.save_debug("beschwoeren")
        raise BotError("Einladungen nicht sicher lesbar, beschwöre nichts. Bild siehe Ordner debug.")
    screen, stock = found
    if stock == 0 and wanted:
        raise NotAvailable("Keine Einladungen vorhanden")
    return screen, stock


def _amount(left: int, stock: int, tens: bool) -> int:
    """So viele auf einmal: 10, 1 oder 0, wenn es dafür nicht reicht."""
    possible = min(left, stock)
    if possible >= 10:
        return 10
    return 1 if possible and not tens else 0


def _need_offer(bot: Bot, screen: Screen, amount: int) -> Line:
    """Der Knopf, aber nur wenn er nachweislich genau so viele Einladungen kostet."""
    icon, number = COSTS[amount]
    button = _button(screen, amount)
    letter = _crop(screen, STOCK_ICON)
    safe = (
        button is not None
        and _is_letter(letter)
        and _similar(letter, _crop(screen, icon)) >= SAME_ICON
        and _number(bot, screen, number) == amount
        and not bot.price_near(screen, (button.x, button.y))
    )
    if not safe:
        bot.save_debug("beschwoeren", screen)
        raise BotError("Preis nicht sicher als Einladung erkannt, beschwöre nichts. Bild im Ordner debug.")
    return button


def _crop(screen: Screen, area: tuple[int, int, int, int]) -> np.ndarray:
    x1, y1, x2, y2 = area
    return screen.image[y1:y2, x1:x2]


def _is_letter(icon: np.ndarray) -> bool:
    """Heller Umschlag mit orangem Siegel. Der Diamant ist blau und violett."""
    hue, saturation, _ = cv2.split(cv2.cvtColor(icon, cv2.COLOR_BGR2HSV))
    orange = ((hue >= 5) & (hue <= 25) & (saturation > 120)).mean()
    violet = ((hue >= 100) & (hue <= 165) & (saturation > 30)).mean()
    return bool(orange > 0.05 and violet < 0.05)


def _similar(icon: np.ndarray, area: np.ndarray) -> float:
    """Wie gut das Symbol in den Ausschnitt passt. Unter dem Knopf ist es kleiner als oben."""
    best = 0.0
    for scale in np.arange(0.55, 0.85, 0.03):
        small = cv2.resize(icon, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        best = max(best, float(cv2.matchTemplate(area, small, cv2.TM_CCOEFF_NORMED).max()))
    return best


def _number(bot: Bot, screen: Screen, area: tuple[int, int, int, int]) -> int | None:
    crop = cv2.resize(_crop(screen, area), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    crop = cv2.copyMakeBorder(crop, 60, 60, 120, 120, cv2.BORDER_REPLICATE)
    lines = [ln for ln in bot.reader(crop) if ln.score >= 0.8]
    # Vor der Zahl kann ein Rest des Symbols als Strich gelesen werden.
    found = re.fullmatch(r"[-—–]?\s*(\d{1,4})", lines[0].text.strip()) if len(lines) == 1 else None
    return int(found[1]) if found else None


def _leave_result(bot: Bot) -> None:
    """Geht durch Animation und Ergebnis zurück. "Recruit" tippt der Bot hier nie an."""
    for step in range(MAX_STEPS):
        screen = bot.look()
        if _in_tavern(screen):
            return
        if step < 5:  # die Bilder helfen, falls ein neuer Bildschirm dazwischenkommt
            bot.save_once("beschwoeren_ergebnis", screen)
        if screen.popup():
            if bot.handle_popup(screen) is not PopupResult.CLOSED:
                bot.note("Rückfrage beim Beschwören abgelehnt, Bild siehe Ordner debug")
            continue
        if hit := screen.find("Skip") or screen.find("Tap to", contains=True):
            bot.tap(hit, wait=2)
        else:
            bot.back(wait=2)
    raise BotError("Finde nach dem Beschwören nicht zurück, Bilder siehe Ordner debug.")


def _done_today(folder: Path) -> int:
    try:
        day, count = (folder / COUNT_FILE).read_text(encoding="utf-8").split()
        return int(count) if day == date.today().isoformat() else 0
    except FileNotFoundError:
        return 0
    except ValueError as error:
        raise BotError(
            f"{COUNT_FILE} ist nicht lesbar, beschwöre nichts. Bitte die Datei löschen."
        ) from error


def _save_count(folder: Path, count: int) -> None:
    (folder / COUNT_FILE).write_text(f"{date.today().isoformat()} {count}\n", encoding="utf-8")
