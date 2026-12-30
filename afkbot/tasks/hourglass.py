"""Sanduhr neben der Truhe ("Instant AFK"): sofortige AFK-Belohnungen.

Benutzt werden nur kostenlose Versuche. Bestätigt wird allein die Rückfrage, in
der ausdrücklich "free Instant AFK attempt" steht. Alles andere lehnt der Bot ab.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import cv2
import numpy as np

from ..bot import AFK_PROGRESS, Bot, PopupResult
from ..errors import BotError
from ..vision import LOWER, Line, Screen
from . import stages

log = logging.getLogger("afkbot")

# Liegt diese Datei im Bot-Ordner, gehört die Sanduhr dem Lauf am Tagesende.
EVENING_FILE = "sanduhr-abends.txt"
# Unter der Sanduhr steht nur die Zahl der Versuche, zum Beispiel "x2".
COUNT = re.compile(r"[x×]\s?[1-9]", re.I)
MAX_TRIES = 4
SAVED_BUTTON = (0.7, 0.62, 0.92, 0.69)  # gelbes "Claim" über der Sanduhr, bei (888, 1255)
# Einer dieser Texte steht auf dem Bildschirm mit Truhe und Sanduhr. Bei einem neuen Konto
# sind das nur die beiden Knöpfe am unteren Rand (echtes Spiel, 22.12.2026).
AFK_SCREEN = ("AFK", "Reward", "Claim", "Collect", "Resonating Hall", "Chain Proxy")


def reserved_for_evening(folder: Path) -> bool:
    return (folder / EVENING_FILE).is_file()


def candidates(screen: Screen) -> list[Line]:
    """Mögliche Knöpfe, der wahrscheinlichste zuerst."""
    named = screen.find_all("Instant AFK", region=LOWER, contains=True) + screen.find_all(
        "Free", region=LOWER
    )
    counted = [ln for ln in screen.lines if COUNT.fullmatch(ln.text.strip()) and ln.y > 0.3 * 1920]
    return [*named, *counted]


def use_free(bot: Bot, limit: int) -> int:
    """Nutzt auf dem Bildschirm der AFK-Belohnungen bis zu limit kostenlose Versuche."""
    used = 0
    place: tuple[int, int] | None = None
    while used < limit:
        if place is None:
            place = _find(bot)
            if place is None:
                break
        else:
            bot.tap(place, wait=2)
            if bot.handle_popup() is not PopupResult.CONFIRMED:
                break
        used += 1
        log.info("Kostenlose Sanduhr benutzt: %d", used)
        bot.sleep(1)
        bot.close_reward()
    return used


def _find(bot: Bot) -> tuple[int, int] | None:
    """Probiert die möglichen Stellen, bis die Rückfrage nach dem kostenlosen Versuch kommt."""
    tried: set[tuple[int, int]] = set()
    for _ in range(MAX_TRIES):
        screen = bot.look()
        hit = next(
            (
                c
                for c in candidates(screen)
                if (c.x, c.y) not in tried and not bot.price_near(screen, (c.x, c.y))
            ),
            None,
        )
        if hit is None:
            return None
        tried.add((hit.x, hit.y))
        bot.tap(hit, wait=2)
        answer = bot.handle_popup()
        if answer is PopupResult.CONFIRMED:
            return hit.x, hit.y
        if answer is PopupResult.COSTS:
            return None  # das war die Sanduhr, aber nichts mehr kostenlos
    return None


def claim_saved(bot: Bot) -> bool:
    """Holt aufgehobene Versuche früherer Tage ab, "Saved Attempts" (Plan 37, Bild vom 30.12.2026).

    Neben der Sanduhr steht dafür ein gelbes "Claim". Auf der Seite dahinter gibt es zwei Knöpfe "Claim All":
    der grüne links kostet 50 Diamanten, der orange rechts nichts. Angetippt wird nur der orange, und nur,
    wenn unter ihm keine Zahl steht.
    """
    button = bot.look().find("Claim", region=SAVED_BUTTON)
    if button is None:
        return False
    bot.tap(button, wait=2.5)
    if not bot.wait_for("Saved Attempts", contains=True, timeout=6):
        bot.save_debug("sanduhr_gespeichert")
        bot.goto_overview()
        open_afk_screen(bot)
        return False
    free = free_claim(bot.look())
    if free:
        bot.tap(free, wait=2.5)
        # Am 30.12.2026 kam kein Belohnungsfenster, auf dem Knopf stand danach nur noch "All Claimed".
        done = bot.handle_popup() is PopupResult.NONE and bot.wait_for(
            "All Claimed", "Tap to close", contains=True, timeout=8
        )
        if done:
            bot.close_reward(timeout=0)
            bot.note("Aufgehobene Sanduhren kostenlos abgeholt")
        else:
            bot.save_debug("sanduhr_gespeichert")
            bot.note("Aufgehobene Sanduhren nicht abgeholt, Bild siehe Ordner debug")
    if bot.look().find("Saved Attempts", contains=True):
        bot.back(wait=2)
    return bool(free)


def free_claim(screen: Screen) -> Line | None:
    """Der orange Knopf "Claim All" rechts. None, wenn dort etwas nicht stimmt."""
    hit = next((ln for ln in screen.find_all("Claim All", region=LOWER) if ln.x > 640), None)
    if hit is None:
        return None
    if any(
        re.search(r"\d", ln.text) and abs(ln.y - hit.y) < 90 and ln.x > 600
        for ln in (*screen.lines, *screen.faint)
    ):
        return None
    patch = screen.image[hit.y - 50 : hit.y - 35, hit.x - 120 : hit.x + 120]
    hue, saturation, _ = np.median(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0)
    return hit if 8 <= hue <= 28 and saturation > 120 else None


def open_afk_screen(bot: Bot) -> None:
    """Öffnet den Bildschirm mit Truhe und Sanduhr.

    Läuft Auto Battle im Hintergrund, kann stattdessen der Kampf aufgehen. Dann erst abschalten.
    """
    bot.open_from_overview(AFK_PROGRESS, "AFK Progress")
    if stages.in_battle(bot.look()):
        bot.note("Auto Battle für die AFK-Belohnungen abgeschaltet")
        stages.end_battle(bot)
        bot.open_from_overview(AFK_PROGRESS, "AFK Progress")


def run(bot: Bot) -> None:
    limit = bot.config["sanduhr"]["anzahl"]
    open_afk_screen(bot)
    if not bot.wait_for(*AFK_SCREEN, contains=True, timeout=8):
        raise BotError("Der Bildschirm mit den AFK-Belohnungen sieht anders aus als erwartet.")
    used = use_free(bot, limit)
    if used == 0:
        bot.save_debug("sanduhr")
        bot.note("Keine kostenlose Sanduhr gefunden, Bild siehe Ordner debug")
    else:
        bot.note(f"Sanduhr {used} von {limit} Mal kostenlos benutzt")
