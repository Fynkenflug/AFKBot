"""Gildenbelohnungen."""

from __future__ import annotations

import logging

from ..bot import GUILD, Bot
from .dailies import claim_visible

log = logging.getLogger("afkbot")


def rewards(bot: Bot) -> None:
    bot.open_menu("Quests")
    bot.tap((830, 1670), wait=2.5)  # Reiter "Guild Quests"
    claimed = claim_visible(bot)

    bot.goto_overview()
    bot.tap(GUILD, wait=4)
    if bot.wait_until(lambda s: not s.is_overview(), timeout=10):
        claimed += claim_visible(bot)
    log.info("%d Gilden-Knöpfe angetippt.", claimed)
