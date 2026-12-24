"""Arena: nutzt nur die täglichen kostenlosen Versuche."""

from __future__ import annotations

import logging

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..guide.modes import ARENA
from ..vision import HEIGHT, LOWER, WIDTH, Screen, green_blobs
from . import lineup
from .dream_realm import no_attempts_left

log = logging.getLogger("afkbot")

START = ("Challenge", "Continue")


def weakest_opponent(screen: Screen) -> tuple[int, int] | None:
    """Der schwächste Gegner steht links. Seine grüne Schaltfläche antippen."""
    if screen.find(*START, region=LOWER):
        return None  # noch auf dem Arena-Startbildschirm
    hits = [(x, y) for x, y, _, _ in green_blobs(screen.image) if x < 0.4 * WIDTH and y > 0.3 * HEIGHT]
    return min(hits, default=None)


def run(bot: Bot) -> None:
    bot.open_battle_mode("Arena")
    for _ in range(2):  # wöchentliche Hinweise schließen
        if not bot.wait_for("Weekly Rewards", "Arena Master", contains=True, timeout=4):
            break
        bot.tap_point((380, 1890), "Weekly Rewards", "Arena Master", wait=2.5)

    fights = 0
    while fights < bot.config["arena"]["max_kaempfe"]:
        screen = bot.wait_until(lambda s: s if s.find(*START, region=LOWER) else None)
        if screen is None:
            raise BotError("Arena-Startbildschirm nicht gefunden.")
        if no_attempts_left(screen):
            break
        bot.tap(screen.find(*START, region=LOWER), wait=2.5)
        answer = bot.handle_popup()
        if answer is PopupResult.COSTS:
            break
        if answer is PopupResult.DECLINED:
            raise BotError("In der Arena kam ein unbekanntes Popup, Bild siehe Ordner debug.")
        opponent = bot.wait_until(weakest_opponent, timeout=10)
        if opponent is None:
            raise BotError("Kein Arena-Gegner erkannt.")
        bot.tap(opponent, wait=2.5)
        _fight(bot)
        fights += 1
        log.info("Arena: Kampf %d beendet.", fights)
    bot.note(f"{fights} Kämpfe")


def _fight(bot: Bot) -> None:
    bot.need("Battle", region=LOWER)
    lineup.prepare(bot, ARENA)
    bot.tap(bot.need("Battle", region=LOWER), wait=3)
    end = bot.clock() + 240
    while bot.clock() < end:
        screen = bot.look()
        if bot.handle_popup(screen) is not PopupResult.NONE:
            continue
        if done := screen.find("Tap to close", "Next", region=LOWER):
            bot.tap(done, wait=3)
            return
        if screen.find(*START, region=LOWER):
            return
        if skip := screen.find("Skip"):
            bot.tap(skip, wait=2)
        else:
            bot.sleep(2)
    raise BotError("Der Arena-Kampf wurde nicht fertig.")
