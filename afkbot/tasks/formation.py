"""Probelauf: bestes Team bestimmen und in der Aufstellung der AFK Stages suchen.

Der Bot tippt dort keinen Helden an und startet keinen Kampf.
"""

from __future__ import annotations

import logging

from .. import guide, team
from ..bot import Bot
from ..errors import BotError, NotAvailable
from ..guide import teams
from ..guide.modes import ARENA, STAGES, for_mode
from ..guide.report import make_plan
from ..guide.store import key, load_kinds
from ..invest import Entry
from . import portraits

log = logging.getLogger("afkbot")


def preview(bot: Bot) -> None:
    from . import stages  # stages benutzt selbst die Aufstellung

    best = best_team(bot, STAGES)
    best_team(bot, ARENA)
    pictures = portraits.load(bot.data_dir)
    if not pictures:
        raise NotAvailable("Noch keine Heldenbilder gespeichert, bitte einmal helden_scan starten")
    try:
        stages.open_afk_formation(bot)
        screen = bot.look()
        bot.save_debug("team", screen)
        found = portraits.find(screen.image, pictures)
    finally:
        bot.goto_overview()
    for name, hit in found.items():
        log.info("In der Aufstellung: %s bei (%d, %d), %.2f", name, hit.x, hit.y, hit.score)
    lost = [name for name in best if key(name) not in found]
    bot.note(f"{len(best) - len(lost)} von {len(best)} Helden des Teams in der Aufstellung gefunden")
    if lost:
        bot.note(f"Nicht gefunden: {', '.join(lost)}. Schon aufgestellt, weiter unten oder ohne Bild")


def own_heroes(bot: Bot, mode: str = STAGES) -> tuple[str, list[Entry]]:
    """Stand der Rangliste und die Helden aus dem Scan, die darin stehen, bester im Modus zuerst."""
    settings = bot.config["guide"]
    try:
        state = guide.load(
            bot.data_dir, settings["helden"], phase=settings["phase"], wishes=settings["ziele"]
        )
    except (guide.GuideError, ValueError) as error:
        raise BotError(f"Ohne Rangliste kein Team: {error}") from error
    if not state.roster:
        raise NotAvailable("Es gibt noch keinen Helden-Scan")
    owned = {key(h["name"]) for h in state.roster["helden"]}
    entries = [e for e in make_plan(state.guide, state.heroes) if key(e[0].name) in owned]
    return state.guide["stand"], team.ranked(for_mode(entries, mode))


def best_team(bot: Bot, mode: str) -> list[str]:
    date, entries = own_heroes(bot, mode)
    chosen, why = teams.choose(mode, entries, load_kinds(bot.data_dir))
    if not chosen:
        raise NotAvailable("Keiner der eigenen Helden steht in der Rangliste")
    parts = [f"{hero.name} ({tier}, {kind.split()[-1] if kind else '?'})" for hero, tier, kind in chosen]
    bot.note(f"Probelauf, bestes Team für {mode}: {', '.join(parts)}")
    bot.note(f"Quelle: {why} (Rangliste vom {date})")
    if missing := team.missing_roles(chosen):
        bot.note(f"Im Team fehlt: {', '.join(missing)}")
    return [hero.name for hero, _, _ in chosen]
