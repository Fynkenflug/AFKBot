"""Nächsten Aufstieg laut Guide im Spiel ansehen, ohne ihn auszuführen.

Der Knopf "Ascend" auf dem Heldenbildschirm öffnet nur das Aufstiegsfenster.
In diesem Fenster tippt der Bot nichts an, er liest es und geht zurück.
"""

from __future__ import annotations

import logging

from .. import guide
from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..guide import store
from ..invest import Step
from ..vision import Screen
from .heroes import HALL_LABELS, first_hero, open_hall
from .roster import END_MARKERS, MAX_HEROES, MAX_UNKNOWN, NEXT_HERO, match_rank, read_hero

log = logging.getLogger("afkbot")

BUTTON_AREA = (0.05, 0.9, 0.7, 1.0)


def preview(bot: Bot) -> None:
    settings = bot.config["guide"]
    try:
        state = guide.load(bot.data_dir, settings["helden"], phase=settings["phase"])
        names = store.hero_names(bot.data_dir)
    except (guide.GuideError, ValueError) as error:
        raise BotError(f"Ohne aktuellen Guide kein Aufstieg: {error}") from error
    if (step := state.advice.step) is None:
        for doubt in state.advice.doubts:
            bot.note(f"Kein Vorschlag: {doubt}")
        return
    open_hall(bot)
    if not bot.tap_point(first_hero(bot.look()), *HALL_LABELS, wait=4):
        raise BotError("Die Resonating Hall sieht anders aus als erwartet.")
    _find(bot, names, step)
    _look_at_panel(bot, step)


def _find(bot: Bot, names: list[str], step: Step) -> None:
    """Blättert zum Helden und prüft, ob sein Aufstieg noch zum Vorschlag passt."""
    seen: set[str] = set()
    unknown = repeated = 0
    for _ in range(MAX_HEROES):
        hero = read_hero(bot, bot.device.screenshot(), names)
        if hero is None:
            unknown += 1
            if unknown >= MAX_UNKNOWN:
                raise BotError("Drei Helden hintereinander nicht erkannt.")
        elif hero["name"] == step.hero.name:
            if hero["aufstieg"] != step.hero.ascension:
                raise BotError(
                    f"{step.hero.name}: Im Spiel steht {hero['aufstieg'] or 'nichts Lesbares'}, "
                    f"der Vorschlag geht von {step.hero.ascension} aus. Bitte neu scannen."
                )
            return
        else:
            unknown = 0
            repeated = repeated + 1 if hero["name"] in seen else 0
            seen.add(hero["name"])
            if hero["name"] in END_MARKERS or repeated >= 2:
                break
        bot.tap(NEXT_HERO, wait=1.5)
    raise BotError(f"{step.hero.name} wurde im Spiel nicht gefunden.")


def _look_at_panel(bot: Bot, step: Step) -> None:
    button = bot.wait_for("Ascend", region=BUTTON_AREA, timeout=5)
    if button is None:
        bot.save_debug("aufstieg_kein_knopf")
        raise NotAvailable(f"Bei {step.hero.name} gibt es gerade keinen Knopf 'Ascend'")
    bot.tap(button, wait=3)
    screen = bot.look()
    bot.save_debug("aufstieg_vorschau", screen)
    try:
        if bot.handle_popup(screen) is not PopupResult.NONE:
            raise BotError("Statt des Aufstiegsfensters kam ein Popup, Bild siehe Ordner debug.")
        bot.note(
            f"{step.hero.name}: {step.hero.ascension} -> {step.next_tier}, laut Guide {step.cost_text()}"
        )
        fits = step.next_tier in ranks(screen)
        bot.note("Das Fenster passt dazu" if fits else f"Im Fenster steht '{step.next_tier}' nicht lesbar")
        log.info("Texte im Fenster: %s", " | ".join(ln.text for ln in screen.lines))
    finally:
        bot.goto_overview()


def ranks(screen: Screen) -> set[str]:
    return {rank for line in screen.lines if (rank := match_rank(line.text))}
