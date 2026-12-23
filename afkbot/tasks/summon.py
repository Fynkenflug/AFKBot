"""Helden beschwören, nur mit vorhandenen Einladungen und nie mit Diamanten.

Vor jedem Tipp prüft der Bot am Bild: Der Reiter "All-Hero" ist gewählt, unter dem Knopf steht
dieselbe Einladung wie oben in der Leiste, und die Zahl darunter ist durch den Vorrat gedeckt.
Ist etwas davon nicht sicher zu erkennen, beschwört er nicht. Jede Rückfrage lehnt er ab.
Alle Positionen stammen aus dem echten Spiel vom 23.12.2026.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

import cv2
import numpy as np

from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..vision import LOWER, Line, Screen

log = logging.getLogger("afkbot")

COUNT_FILE = "beschwoerungen.txt"
MYSTICAL_HOUSE = (310, 1830)
TABS = {"Rate Up": 361, "All-Hero": 609, "Epic": 854}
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
        if config["probelauf"]:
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


def _summon(bot: Bot, done: int, left: int, tens: bool) -> None:
    used = 0
    try:
        while left > used:
            screen, stock = _check(bot, wanted=used == 0)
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
    """Um das Bild des gewählten Reiters liegt ein grüner Ring."""
    hsv = cv2.cvtColor(screen.image[TAB_ROWS], cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (56, 151, 151), (84, 255, 255)) > 0
    ring = {name: int(green[:, x - 125 : x + 125].sum()) for name, x in TABS.items()}
    return ring["All-Hero"] > 1200 and ring["All-Hero"] == max(ring.values())


def _check(bot: Bot, wanted: bool = True) -> tuple[Screen, int]:
    """Prüft Fenster und Reiter und liest den Vorrat an Einladungen."""

    def ready(screen: Screen) -> tuple[Screen, int] | None:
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
            bot.save_debug("beschwoeren_ergebnis", screen)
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
