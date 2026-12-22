"""Dream Realm: nutzt nur kostenlose Versuche."""

from __future__ import annotations

import logging
import re

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import BOTTOM, Screen

log = logging.getLogger("afkbot")

ACTION = (550, 1790)  # "Battle" und "Skip" liegen an derselben Stelle


def no_attempts_left(screen: Screen) -> bool:
    return any(re.search(r"(?:^|[:\s])0/\d", ln.text) for ln in screen.find_all("0/", contains=True))


def run(bot: Bot) -> None:
    limit = bot.config["dream_realm"]["max_kaempfe"]
    bot.open_battle_mode("Dream Realm")
    fights = 0
    end = bot.clock() + 600
    while bot.clock() < end:
        screen = bot.look()
        result = bot.handle_popup(screen)
        if result is PopupResult.COSTS:
            break
        if result is not PopupResult.NONE:
            continue
        battle = screen.find("Battle", "Challenge", region=BOTTOM)
        if battle and (fights >= limit or no_attempts_left(screen)):
            break
        if battle:
            fights += 1
            log.info("Dream Realm: Kampf %d", fights)
        other = screen.find("Skip", "Tap to close", "Continue", "Next", region=BOTTOM)
        bot.tap(battle or other or ACTION, wait=3)
    else:
        raise BotError("Dream Realm wurde nach 10 Minuten nicht fertig.")
    log.info("Dream Realm fertig: %d Kämpfe.", fights)
