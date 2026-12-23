"""Tägliche Belohnungen."""

from __future__ import annotations

import logging
import re

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import LOWER, Screen
from . import hourglass

log = logging.getLogger("afkbot")

CHEST = (520, 1420)
TITLE = (0.0, 0.0, 1.0, 0.1)

# Nur genau diese Beschriftungen gelten als kostenlos.
CLAIM_LABELS = ("Claim All", "Quick Claim", "Claim", "Collect All", "Collect")


def claim_visible(bot: Bot, limit: int = 8) -> int:
    """Tippt auf sichtbare Abholen-Knöpfe, bis keiner mehr übrig ist. Nie neben einem Preis."""
    claimed = 0
    tried: set[tuple[int, int]] = set()
    for _ in range(limit):
        screen = bot.look()
        hits = [h for label in CLAIM_LABELS for h in screen.find_all(label)]
        hits = [h for h in hits if not bot.price_near(screen, (h.x, h.y))]
        # Ausgegraute Knöpfe bleiben stehen: jede Stelle nur einmal antippen.
        hit = next((h for h in hits if (h.x // 30, h.y // 30) not in tried), None)
        if hit is None:
            break
        tried.add((hit.x // 30, hit.y // 30))
        bot.tap(hit, wait=2)
        claimed += 1
        after = bot.look()
        close = after.find("Tap to close", contains=True)
        if bot.handle_popup(after) is PopupResult.NONE and close:
            bot.tap(close)
    return claimed


def _chest_seconds(screen: Screen) -> int | None:
    """Unter der Truhe steht, wie lange sie schon sammelt. Direkt nach dem Abholen ist das fast null."""
    for line in screen.lines:
        if 1400 < line.y < 1600 and (m := re.fullmatch(r"(\d{1,2}):(\d{2}):(\d{2})", line.text.strip())):
            return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
    return None


def _collect_chest(bot: Bot) -> bool:
    """Holt die Truhe genau einmal ab.

    Ein zweiter Tipp folgt nur, wenn der erste nachweislich nicht ankam: Dann läuft die Zeit
    unter der Truhe einfach weiter.
    """
    for _ in range(2):
        if not bot.tap_point(CHEST, *hourglass.AFK_SCREEN, wait=2):
            raise BotError("Der Bildschirm mit den AFK-Belohnungen sieht anders aus als erwartet.")
        if bot.close_reward(timeout=2):
            return True
        screen = bot.look()
        seconds = _chest_seconds(screen)
        if seconds is None:  # vermutlich liegt noch das Belohnungsfenster davor
            bot.save_debug("truhe", screen)
            return False
        if seconds < 60:
            return True
    bot.save_debug("truhe")
    return False


def afk_rewards(bot: Bot) -> None:
    hourglass.open_afk_screen(bot)
    if _collect_chest(bot):
        bot.note("AFK-Belohnungen abgeholt")
    else:
        bot.note("Unklar, ob die AFK-Belohnungen abgeholt sind, Bild siehe Ordner debug")
        if not hourglass.reserved_for_evening(bot.data_dir):
            hourglass.open_afk_screen(bot)  # schließt, was noch vor der Sanduhr liegt
    if hourglass.reserved_for_evening(bot.data_dir):
        log.info("Die Sanduhr bleibt für das Tagesende.")
    elif used := hourglass.use_free(bot, limit=3):
        bot.note(f"Sanduhr {used} Mal kostenlos benutzt")


def friends(bot: Bot) -> None:
    bot.open_menu("Friends")
    if bot.tap_text("Send & Receive", timeout=6):
        bot.close_reward()
    else:
        log.info("Freundschaftspunkte waren schon abgeholt.")


def mail(bot: Bot) -> None:
    bot.open_menu("Mail")
    if bot.tap_text("Read All", timeout=6):
        bot.close_reward()
    else:
        log.info("Keine neue Post.")


def reached_rewards(screen: Screen) -> list[tuple[int, int]]:
    """Belohnungen der Punkteleiste, für die die Punkte schon reichen.

    Links stehen die eigenen Punkte, unter jeder Belohnung die nötigen.
    """
    numbers = [(int(ln.text), ln) for ln in screen.lines if re.fullmatch(r"\d{1,3}", ln.text)]
    points = next((n for n, ln in numbers if ln.x < 140 and 150 < ln.y < 250), None)
    if points is None:
        return []
    needed = {n: ln.x for n, ln in numbers if n in (20, 40, 60, 80) and ln.x > 140 and 255 < ln.y < 310}
    needed |= {n: ln.x for n, ln in numbers if n == 100 and ln.x > 750 and 330 < ln.y < 390}
    return [(x, 180) for n, x in sorted(needed.items()) if n <= points]


def quests(bot: Bot) -> None:
    bot.open_menu("Quests")
    claim_visible(bot)
    for point in reached_rewards(bot.look()):
        if not bot.tap_point(point, "Daily Quests", wait=2):
            break
        bot.close_reward(timeout=2)
    growth_trials(bot)


def growth_trials(bot: Bot) -> None:
    """Holt fertige Growth Trials ab. "Go" tippt der Bot nicht an."""
    screen = bot.look()
    if not screen.find("Daily Quests", region=TITLE):
        return
    entry = screen.find("Growth Trials", region=LOWER)
    if entry is None:
        log.info("'Growth Trials' nicht gefunden, Bild siehe Ordner debug.")
        bot.save_debug("growth_trials", screen)
        return
    bot.tap(entry, wait=2)
    # Der Name steht auch in der Leiste. Sicher offen ist die Seite erst, wenn der alte Titel weg ist.
    if not bot.wait_until(lambda s: s.lines and not s.find("Daily Quests", region=TITLE), timeout=6):
        log.info("'Growth Trials' ging nicht auf.")
        return
    if claimed := claim_visible(bot):
        bot.note(f"{claimed} Knöpfe bei Growth Trials angetippt")
    else:
        bot.note("Bei Growth Trials war nichts fertig")


def events(bot: Bot) -> None:
    bot.open_menu("Events")
    bot.note(f"{claim_visible(bot)} Event-Knöpfe angetippt")
