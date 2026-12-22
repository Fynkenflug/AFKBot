"""Tägliche Belohnungen."""

from __future__ import annotations

import logging

from ..bot import AFK_PROGRESS, Bot, PopupResult
from ..errors import BotError
from ..vision import LOWER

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
    bot.goto_overview()
    bot.tap(AFK_PROGRESS, wait=4)
    if not bot.wait_until(lambda s: not s.is_overview(), timeout=10):
        raise BotError("'AFK Progress' hat sich nicht geöffnet.")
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


def quests(bot: Bot) -> None:
    bot.open_menu("Quests")
    claim_visible(bot)
    # Truhen in der oberen Leiste
    if bot.tap_point((370, 180), "Quest", "Daily", "Weekly", wait=2):
        bot.close_reward()


def events(bot: Bot) -> None:
    bot.open_menu("Events")
    bot.note(f"{claim_visible(bot)} Event-Knöpfe angetippt")
