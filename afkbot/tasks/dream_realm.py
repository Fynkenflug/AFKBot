"""Dream Realm: nutzt nur kostenlose Versuche."""

from __future__ import annotations

import logging
import re

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import BOTTOM, LOWER, Screen

log = logging.getLogger("afkbot")

UNKNOWN_SECONDS = 150  # so lange darf ein Kampf ohne lesbaren Knopf dauern


def no_attempts_left(screen: Screen) -> bool:
    lines = screen.find_all("0/", region=LOWER, contains=True)
    return any(re.search(r"(?:^|[:\s])0/\d", ln.text) for ln in lines)


def run(bot: Bot) -> None:
    limit = bot.config["dream_realm"]["max_kaempfe"]
    bot.open_battle_mode("Dream Realm")
    fights = 0
    end = bot.clock() + 600
    last_seen = bot.clock()
    declined = 0
    while bot.clock() < end:
        screen = bot.look()
        result = bot.handle_popup(screen)
        if result is PopupResult.COSTS:
            break
        if result is PopupResult.DECLINED:
            declined += 1
            if declined >= 3:
                raise BotError("Dream Realm: Ein unbekanntes Popup kommt immer wieder.")
        if result is not PopupResult.NONE:
            continue
        battle = screen.find("Battle", "Challenge", region=BOTTOM)
        if battle and (fights >= limit or no_attempts_left(screen)):
            break
        if battle:
            fights += 1
            log.info("Dream Realm: Kampf %d", fights)
        other = screen.find("Skip", "Tap to close", "Continue", "Next", region=BOTTOM)
        if target := battle or other:
            last_seen = bot.clock()
            bot.tap(target, wait=3)
        elif bot.clock() - last_seen > UNKNOWN_SECONDS:
            raise BotError("Dream Realm: kein bekannter Knopf mehr zu sehen.")
        else:
            bot.sleep(3)  # Kampf läuft, nichts antippen
    else:
        raise BotError("Dream Realm wurde nach 10 Minuten nicht fertig.")
    bot.note(f"{fights} Kämpfe")
