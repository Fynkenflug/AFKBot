"""Dream Realm: nutzt nur kostenlose Versuche."""

from __future__ import annotations

import logging
import re

from .. import ranks
from ..bot import Bot, PopupResult
from ..errors import BotError
from ..guide import bosses
from ..vision import BOTTOM, LOWER, Line, Screen
from . import lineup, speed, stages

log = logging.getLogger("afkbot")

MAX_PICTURES = 6  # vom Dream Realm gibt es noch keine Bilder aus dem echten Spiel
MAX_TEAMS = 2  # so oft stellt er in einem Lauf auf, am 02.01.2027 dauerte es vor jedem Kampf zwei Minuten
UNKNOWN_SECONDS = 150  # so lange darf ein Kampf ohne lesbaren Knopf dauern


def no_attempts_left(screen: Screen) -> bool:
    lines = screen.find_all("0/", region=LOWER, contains=True)
    return any(re.search(r"(?:^|[:\s])0/\d", ln.text) for ln in lines)


def boss_on(screen: Screen) -> str:
    """Der Boss auf dem Startbildschirm. Sein Name stand oben links bei (162, 98) und (253, 98)."""
    return bosses.find(ln.text for ln in screen.lines if 60 < ln.y < 140 and ln.x < 520)


def _read_boss(bot: Bot, screen: Screen, battle: Line | None) -> str | None:
    """Liest den Boss auf dem Startbildschirm, sonst None. Vor "unbekannt" sieht er ein zweites Mal hin."""
    if battle is None or stages.ready(screen):
        return None
    boss = boss_on(screen)
    if not boss:
        bot.sleep(1)
        boss = boss_on(bot.look())
    if boss:
        bot.note(f"Boss: {boss}")
    else:
        bot.save_once("dream_realm_boss", screen)
        log.info("Den Boss erkenne ich nicht, nehme das allgemeine Team für den Dream Realm.")
    return boss


def _tap(bot: Bot, screen: Screen, target: Line, picture: bool, skip: bool, boss: str | None = "") -> bool:
    """Tippt auf den Knopf. True: Danach ist kein "Battle" mehr da, es läuft also ein Kampf.

    boss None: Das Team steht schon, er prüft es nicht noch einmal.

    Der erste "Battle" öffnet nur die Aufstellung. Am 26.12.2026 zählte er das schon als Kampf.
    In der Aufstellung steht links daneben "Skip", das zeigt gleich das Ergebnis (MarmeladenSoos, 31.12.2026).
    """
    if ready := stages.ready(screen):
        if boss is not None:  # am 28.12.2026 kämpfte er hier noch mit einem alten Team
            lineup.prepare_anywhere(bot, bosses.mode(boss))
        target = (skip and bot.look().find("Skip", region=BOTTOM)) or target
    if picture:
        bot.save_debug("dream_realm")
    bot.tap(target, wait=3)
    if ready:
        # Lädt der Kampf noch, hielt der Bot das für die nächste Aufstellung und prüfte das Team noch einmal.
        bot.wait_until(lambda s: not stages.ready(s), timeout=12)
    screen = bot.look()
    return screen.popup() is None and screen.find("Battle", "Challenge", region=BOTTOM) is None


def run(bot: Bot) -> None:
    limit = bot.config["dream_realm"]["max_kaempfe"]
    bot.open_battle_mode("Dream Realm")
    fights = 0
    end = bot.clock() + 1200
    last_seen = bot.clock()
    declined = taps = teams = 0
    rank = boss = None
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
            taps += 1
            boss = _read_boss(bot, screen, battle) if boss is None else boss
            # Lehnt der Bot nach "Skip" eine unbekannte Rückfrage ab, nimmt er danach "Battle".
            against = (boss or "") if teams < MAX_TEAMS else None
            teams += stages.ready(screen)
            started = _tap(bot, screen, target, picture=taps <= MAX_PICTURES, skip=not declined, boss=against)
            last_seen = bot.clock()  # erst jetzt, das Aufstellen dauerte schon länger als UNKNOWN_SECONDS
            fights += started and target is battle
        elif bot.clock() - last_seen > UNKNOWN_SECONDS:
            raise BotError("Dream Realm: kein bekannter Knopf mehr zu sehen.")
        else:
            speed.watch(bot, screen, 3)  # Kampf läuft, sonst nichts antippen
    else:
        raise BotError("Dream Realm wurde nach 20 Minuten nicht fertig.")
    bot.note(f"{fights} Kämpfe")
    if rank:
        bot.note(ranks.remember(bot.data_dir, ranks.DREAM_REALM, rank))
