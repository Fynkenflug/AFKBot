"""Tägliche Belohnungen."""

from __future__ import annotations

import logging
import re

from ..bot import AFK_PROGRESS, Bot, PopupResult
from ..errors import BotError
from ..vision import LOWER, Screen

log = logging.getLogger("afkbot")

# Nur genau diese Beschriftungen gelten als kostenlos.
CLAIM_LABELS = ("Claim All", "Quick Claim", "Claim", "Collect All", "Collect")

# Einer dieser Texte steht auf dem Bildschirm "AFK Progress".
AFK_SCREEN = ("AFK", "Reward", "Claim", "Collect")


def claim_visible(bot: Bot, limit: int = 8) -> int:
    """Tippt auf sichtbare Abholen-Knöpfe, bis keiner mehr übrig ist."""
    claimed = 0
    tried: set[tuple[int, int]] = set()
    for _ in range(limit):
        screen = bot.look()
        hits = [h for label in CLAIM_LABELS for h in screen.find_all(label)]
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


def afk_rewards(bot: Bot) -> None:
    bot.open_from_overview(AFK_PROGRESS, "AFK Progress")
    if not bot.tap_point((520, 1420), *AFK_SCREEN, wait=2):
        raise BotError("Der Bildschirm mit den AFK-Belohnungen sieht anders aus als erwartet.")
    for _ in range(3):  # Belohnung bestätigen und ein zweites Mal für die Quest abholen
        if not bot.close_reward(timeout=2) and not bot.tap_point((520, 1420), *AFK_SCREEN, wait=2):
            break
    for _ in range(3):
        if not bot.tap_text("Instant AFK", "Free", region=LOWER, contains=True, timeout=3):
            break
        # Das Popup wird nur bestätigt, wenn dort ausdrücklich "free" steht.
        if bot.handle_popup() is not PopupResult.CONFIRMED:
            break
        log.info("Kostenlose Instant-AFK abgeholt.")
        bot.close_reward()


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


def events(bot: Bot) -> None:
    bot.open_menu("Events")
    bot.note(f"{claim_visible(bot)} Event-Knöpfe angetippt")
