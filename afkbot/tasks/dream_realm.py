"""Dream Realm: nutzt nur kostenlose Versuche."""

from __future__ import annotations

import logging
import re

from .. import ranks
from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import BOTTOM, LOWER, Line, Screen
from . import lineup, speed, stages

log = logging.getLogger("afkbot")

MAX_PICTURES = 6  # vom Dream Realm gibt es noch keine Bilder aus dem echten Spiel
UNKNOWN_SECONDS = 150  # so lange darf ein Kampf ohne lesbaren Knopf dauern


def no_attempts_left(screen: Screen) -> bool:
    lines = screen.find_all("0/", region=LOWER, contains=True)
    return any(re.search(r"(?:^|[:\s])0/\d", ln.text) for ln in lines)


def _tap(bot: Bot, screen: Screen, target: Line, picture: bool) -> bool:
    """Tippt auf den Knopf. True: Danach ist kein "Battle" mehr da, es läuft also ein Kampf.

    Der erste "Battle" öffnet nur die Aufstellung. Am 26.12.2026 zählte er das schon als Kampf.
    """
    if stages.ready(screen):
        lineup.prepare_anywhere(bot)  # am 28.12.2026 kämpfte er hier noch mit einem alten Team
    if picture:
        bot.save_debug("dream_realm")
    bot.tap(target, wait=3)
    return bot.look().find("Battle", "Challenge", region=BOTTOM) is None


def run(bot: Bot) -> None:
    limit = bot.config["dream_realm"]["max_kaempfe"]
    bot.open_battle_mode("Dream Realm")
    fights = 0
    end = bot.clock() + 1200
    last_seen = bot.clock()
    declined = taps = 0
    rank = None
    while bot.clock() < end:
        screen = bot.look()
        # Das Ergebnis "BATTLE ENDED" sieht mit seinen grünen Belohnungen wie ein Popup aus (27.12.2026).
        ended = screen.find("Tap to close", contains=True)
        result = PopupResult.NONE if ended else bot.handle_popup(screen)
        if result is PopupResult.COSTS:
            break
        if result is PopupResult.DECLINED:
            declined += 1
            if declined >= 3:
                raise BotError("Dream Realm: Ein unbekanntes Popup kommt immer wieder.")
        if result is not PopupResult.NONE:
            continue
        battle = screen.find("Battle", "Challenge", region=BOTTOM)
        rank = ranks.dream_realm_rank(screen) or rank
        if battle and (fights >= limit or no_attempts_left(screen)):
            break
        other = ended or screen.find("Skip", "Continue", "Next", region=BOTTOM)
        if target := battle or other:
            last_seen = bot.clock()
            taps += 1
            fights += _tap(bot, screen, target, picture=taps <= MAX_PICTURES) and target is battle
        elif bot.clock() - last_seen > UNKNOWN_SECONDS:
            raise BotError("Dream Realm: kein bekannter Knopf mehr zu sehen.")
        else:
            speed.speed_up(bot, screen)
            bot.sleep(3)  # Kampf läuft, sonst nichts antippen
    else:
        raise BotError("Dream Realm wurde nach 20 Minuten nicht fertig.")
    bot.note(f"{fights} Kämpfe")
    if rank:
        bot.note(ranks.remember(bot.data_dir, ranks.DREAM_REALM, rank))
