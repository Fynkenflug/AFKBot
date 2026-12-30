"""Arena: nutzt nur die täglichen kostenlosen Versuche."""

from __future__ import annotations

import logging
import re

from .. import ranks
from ..bot import Bot, PopupResult
from ..errors import BotError
from ..guide.modes import ARENA
from ..vision import HEIGHT, LOWER, WIDTH, Line, Screen, green_blobs
from . import lineup, speed
from .dream_realm import no_attempts_left

log = logging.getLogger("afkbot")

START = ("Challenge", "Continue")


def start_button(screen: Screen) -> Line | None:
    """Der Knopf auf dem Startbildschirm. In der Auswahl heißt manchmal ein Gegner "Challenger"."""
    if screen.find("Select Opponent", contains=True):
        return None
    return screen.find(*START, region=LOWER)


def power(text: str) -> float | None:
    """Kampfkraft wie "7391", "26K" oder "1.2M"."""
    found = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*([KMB]?)", text.strip())
    if not found:
        return None
    number, unit = found[1], found[2]
    # "7,391" ist eine ganze Zahl, "7,3K" eine mit Komma.
    number = number.replace(",", "." if unit else "")
    return float(number) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[unit]


def weakest_opponent(screen: Screen) -> tuple[int, int] | None:
    """Grüner Knopf des Gegners mit der kleinsten Kampfkraft, der grauen Zahl über dem Knopf.

    Ist keine Zahl lesbar, nimmt er den linken, dort steht meist der schwächste.
    """
    if start_button(screen):
        return None  # noch auf dem Arena-Startbildschirm
    buttons = [(x, y) for x, y, _, _ in green_blobs(screen.image) if y > 0.3 * HEIGHT]
    known = []
    for x, y in buttons:
        above = [ln for ln in screen.lines if abs(ln.x - x) < 130 and 120 < y - ln.y < 200]
        values = [value for ln in above if (value := power(ln.text)) is not None]
        if values:
            known.append((values[0], (x, y)))
    if known:
        value, button = min(known)
        log.info("Greife den schwächsten von %d Gegnern an, Kampfkraft %.0f.", len(buttons), value)
        return button
    return min((b for b in buttons if b[0] < 0.4 * WIDTH), default=None)


def _ready(screen: Screen) -> bool:
    return bool(start_button(screen) or screen.find("Select Opponent", contains=True))


def _open(bot: Bot) -> None:
    bot.open_battle_mode("Arena")
    for _ in range(2):  # wöchentliche Hinweise schließen
        if not bot.wait_for("Weekly Rewards", "Arena Master", contains=True, timeout=4):
            break
        bot.tap_point((380, 1890), "Weekly Rewards", "Arena Master", wait=2.5)

    if bot.wait_until(_ready):
        bot.save_debug("arena_start")  # für den genauen Platz fehlt noch ein Bild


def run(bot: Bot) -> None:
    _open(bot)
    fights, rank = 0, None
    while fights < bot.config["arena"]["max_kaempfe"]:
        if not bot.wait_until(_ready):
            raise BotError("Arena-Startbildschirm nicht gefunden.")
        screen = bot.look()
        if button := start_button(screen):  # sonst ist die Auswahl schon offen
            if no_attempts_left(screen):
                break
            bot.tap(button, wait=2.5)
            answer = bot.handle_popup()
            if answer is PopupResult.COSTS:
                break
            if answer is PopupResult.DECLINED:
                raise BotError("In der Arena kam ein unbekanntes Popup, Bild siehe Ordner debug.")
        opponent = bot.wait_until(weakest_opponent, timeout=10)
        if opponent is None:
            raise BotError("Kein Arena-Gegner erkannt.")
        bot.tap(opponent, wait=2.5)
        rank = _fight(bot) or rank
        fights += 1
        log.info("Arena: Kampf %d beendet.", fights)
    bot.note(f"{fights} Kämpfe")
    if rank:
        bot.note(ranks.remember(bot.data_dir, ranks.ARENA, rank))


def _fight(bot: Bot) -> str | None:
    """Bestreitet einen Kampf und gibt den Rang vom Ergebnis zurück, falls er lesbar ist."""
    bot.need("Battle", region=LOWER)
    bot.save_debug("arena_kampf")
    lineup.prepare(bot, ARENA)
    bot.tap(bot.need("Battle", region=LOWER), wait=3)
    end, rank = bot.clock() + 240, None
    while bot.clock() < end:
        screen = bot.look()
        # Nach dem Ergebnis kommt manchmal noch "Tier Promotion", auch mit "Tap to close" (27.12.2026).
        if done := screen.find("Tap to close", "Next", region=LOWER):
            rank = ranks.arena_rank(screen) or rank
            bot.tap(done, wait=3)
            continue
        if bot.handle_popup(screen) is not PopupResult.NONE:
            continue
        if _ready(screen):
            return rank
        if skip := screen.find("Skip"):
            bot.tap(skip, wait=2)
        else:
            speed.speed_up(bot, screen)
            bot.sleep(2)
    raise BotError("Der Arena-Kampf wurde nicht fertig.")
