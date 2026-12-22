"""Gildenbelohnungen."""

from __future__ import annotations

from ..bot import GUILD, Bot
from .dailies import claim_visible


def rewards(bot: Bot) -> None:
    bot.open_menu("Quests")
    claimed = 0
    if bot.tap_point((830, 1670), "Quest", "Daily", "Weekly", wait=2.5):  # Reiter "Guild Quests"
        claimed = claim_visible(bot)

    bot.goto_overview()
    bot.tap(GUILD, wait=4)
    if bot.wait_until(lambda s: not s.is_overview(), timeout=10):
        claimed += claim_visible(bot)
    bot.note(f"{claimed} Gilden-Knöpfe angetippt")
