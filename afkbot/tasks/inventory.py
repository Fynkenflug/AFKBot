"""Inventar: alte Ausrüstung einschmelzen und volle Sätze Seelensteine einlösen (Plan 40).

Texte und Plätze stammen aus dem echten Spiel (Bilder vom 30.12.2026). "Quick Recycle" macht aus überzähliger
Ausrüstung Schmiedematerial. Was dort liegt, sucht das Spiel aus. Der Bot bestätigt nur, wenn alles Sichtbare grün
oder blau ist. "Soulstone" ergibt ab 60 Stück einen zufälligen Helden, dabei gibt es nichts auszuwählen.
"""

from __future__ import annotations

import logging
import re

import cv2
import numpy as np

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import LOWER, Line, Screen

log = logging.getLogger("afkbot")

TITLE = (0.0, 0.0, 1.0, 0.15)
NAME = "nventory"  # das große I am Anfang liest der Bot einzeln
RECYCLE_PAGE = "Recycle low-level equipment"
COLUMNS = (172, 319, 466, 613, 761, 909)  # Mitte der Fächer auf der Seite "Recycle"
MATERIAL = (100, 1440, 270, 1520)  # Zahl unter dem ersten Fach bei "Rewards"
STRIP = 1020  # der farbige Streifen unten in der ersten Reihe zeigt die Seltenheit
GREEN_TO_BLUE = (40, 118)
# Orange Punkte an benutzbaren Gegenständen, fünf je Reihe. Der Gegenstand liegt links unter dem Punkt.
DOTS_X, DOTS_Y = (220, 419, 618, 816, 1015), (407, 709, 1011, 1313)
ITEM_FROM_DOT = (-73, 110)
MAX_USES = 5


def run(bot: Bot) -> None:
    bot.open_menu("Inventory")
    if not bot.wait_until(_open):
        raise BotError("Das Inventar hat sich nicht geöffnet")
    # Beim ersten Mal zeigt das Spiel mit einer Hand auf "Quick Recycle", dann geht nur das. Deshalb zuerst.
    if bot.config["inventar"]["einschmelzen"]:
        _recycle(bot)
    if used := _use_soulstones(bot):
        bot.note(f"{used} Mal Seelensteine eingelöst")
    bot.goto_overview()


def _open(screen: Screen) -> bool:
    return screen.find(NAME, region=TITLE, contains=True) is not None


def _back_to_list(bot: Bot) -> bool:
    for _ in range(3):
        if _open(bot.look()) and not bot.look().find("Use", region=LOWER):
            return True
        if not bot.close_reward(timeout=1):
            bot.back()
    return False


# ---- Einschmelzen ----


def only_common(screen: Screen) -> bool:
    """Liegen in der ersten Reihe nur grüne und blaue Teile? Die besten stehen vorn."""
    hsv = cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV)
    found = 0
    for x in COLUMNS:
        hue, saturation, _ = np.median(hsv[STRIP - 2 : STRIP + 3, x - 30 : x + 30].reshape(-1, 3), axis=0)
        if saturation < 40:
            continue  # leeres Fach
        if not GREEN_TO_BLUE[0] <= hue <= GREEN_TO_BLUE[1]:
            return False
        found += 1
    return found > 0


def _recycle(bot: Bot) -> None:
    button = bot.look().find("Quick Recycle", region=LOWER)
    if button is None:
        log.info("Nichts zum Einschmelzen, 'Quick Recycle' steht nicht da.")
        return
    bot.tap(button, wait=2.5)
    if not bot.wait_for(RECYCLE_PAGE, contains=True, timeout=6):
        bot.save_debug("einschmelzen")
        _back_to_list(bot)
        return
    # Die Fächer und die Zahl können etwas später kommen als die Überschrift.
    bot.wait_until(lambda s: _recycle_button(s) and _material(bot, s), timeout=8)
    screen = bot.look()
    button, material = _recycle_button(screen), _material(bot, screen)
    if button is None or material is None:
        log.info("Nichts zum Einschmelzen.")
        bot.save_debug("einschmelzen_nichts", screen)  # MarmeladenSoos hatte am 01.01.2027 noch etwas dort
    elif bot.price_near(screen, (button.x, button.y)) or not only_common(screen):
        bot.save_debug("einschmelzen", screen)
        bot.note("Nicht eingeschmolzen, da liegt etwas Wertvolleres als Blau. Bild siehe Ordner debug")
    else:
        bot.save_once("einschmelzen", screen)
        bot.tap(button, wait=3)
        if bot.handle_popup() in (PopupResult.DECLINED, PopupResult.COSTS):
            bot.note("Rückfrage beim Einschmelzen abgelehnt, Bild siehe Ordner debug")
        else:
            bot.close_reward()
            bot.note(f"Alte Ausrüstung eingeschmolzen, {material} Schmiedematerial")
    if not _back_to_list(bot):
        raise BotError("Vom Einschmelzen ging es nicht zurück ins Inventar")


def _recycle_button(screen: Screen) -> Line | None:
    return screen.find("Recycle", region=(0.3, 0.8, 0.7, 0.88))


def _material(bot: Bot, screen: Screen) -> str | None:
    """Wie viel Schmiedematerial es gäbe. Kleine Zahlen übersieht die Texterkennung auf dem ganzen Bild."""
    for line in screen.lines:
        if 1420 < line.y < 1530 and _is_number(line.text):
            return line.text
    x1, y1, x2, y2 = MATERIAL
    crop = cv2.resize(screen.image[y1:y2, x1:x2], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    return next((ln.text for ln in bot.reader(crop) if ln.score >= 0.8 and _is_number(ln.text)), None)


def _is_number(text: str) -> bool:
    return re.fullmatch(r"[x+]?\d[\d.,]*K?", text.strip()) is not None


# ---- Seelensteine ----


def usable_items(screen: Screen) -> list[tuple[int, int]]:
    """Gegenstände mit einem orangen Punkt rechts oben."""
    hsv = cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV)
    found = []
    for y in DOTS_Y:
        for x in DOTS_X:
            hue, saturation, value = np.median(hsv[y - 4 : y + 5, x - 4 : x + 5].reshape(-1, 3), axis=0)
            if hue <= 26 and saturation > 200 and value > 90:
                found.append((x + ITEM_FROM_DOT[0], y + ITEM_FROM_DOT[1]))
    return found


def enough_soulstones(screen: Screen) -> bool:
    """Reicht der Vorrat für einen Helden, und ist er zufällig? Bei einer Auswahl entscheidet der Mensch."""
    text = " ".join(ln.text for ln in screen.lines)
    needed = re.search(r"use (\d+) Soulstones", text, re.I)
    owned = re.search(r"Owned\s*:?\s*(\d+)", text, re.I)
    return bool(
        needed
        and owned
        and int(owned[1]) >= int(needed[1])
        and re.search(r"\brandom\b", text, re.I)
        and not re.search(r"\b(choose|select|choice)\b", text, re.I)
    )


def _use_soulstones(bot: Bot) -> int:
    used, tried = 0, set()
    while used < MAX_USES:
        item = next((p for p in usable_items(bot.look()) if p not in tried), None)
        if item is None or not bot.tap_point(item, NAME, wait=2.5):
            break
        screen = bot.look()
        button = screen.find("Use", region=LOWER)
        if button and enough_soulstones(screen) and not bot.price_near(screen, (button.x, button.y)):
            bot.tap(button, wait=4)
            bot.save_debug("seelensteine")  # was danach kommt, haben wir noch nicht gesehen
            if bot.handle_popup() in (PopupResult.DECLINED, PopupResult.COSTS):
                bot.note("Rückfrage bei den Seelensteinen abgelehnt, Bild siehe Ordner debug")
                tried.add(item)
            else:
                used += 1
        else:
            log.info("Diesen Gegenstand benutzt der Bot nicht.")
            tried.add(item)
        if not _back_to_list(bot):
            break
    return used
