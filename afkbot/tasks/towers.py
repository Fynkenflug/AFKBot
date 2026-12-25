"""Legend Trial: vier Türme, jeder nur für Helden einer Fraktion.

Welche Türme heute offen sind, liest der Bot im Spiel. Eine Niederlage kostet nichts.
Texte und Positionen stammen aus dem echten Spiel vom 26.12.2026.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from ..bot import Bot
from ..errors import BotError
from ..vision import Line, Screen
from . import lineup, stages

log = logging.getLogger("afkbot")

# Den ersten Buchstaben schreibt das Spiel verziert, gelesen wird zum Beispiel "T ower of Natures".
FACTIONS = {"Light": "Lightbearer", "Nature": "Wilder", "Eternity": "Graveborn", "Will": "Mauler"}
LIST = "Select a Tower"
FLOORS = "Stockwerke geschafft"


@dataclass(frozen=True)
class Tower:
    name: str
    floor: str
    button: Line

    @property
    def faction(self) -> str:
        return FACTIONS[self.name]


def open_towers(screen: Screen) -> list[Tower]:
    """Türme mit "Go!". Bei den anderen steht dort, an welchen Tagen sie öffnen."""
    found = []
    for go in screen.find_all("Go!", contains=True):
        # Titel und Stockwerk stehen links daneben, etwas höher als der Knopf.
        beside = [ln for ln in screen.lines if ln.x < 640 and 0 < go.y - ln.y < 190]
        name = next((n for n in FACTIONS for ln in beside if re.search(rf"ower\s*of\s*{n}", ln.text)), None)
        if name and go.x > 800:
            floor = next((m[1] for ln in beside if (m := re.search(r"Floor\D*(\d+)\s*/", ln.text))), "?")
            found.append(Tower(name, floor, go))
    return found


def run(bot: Bot) -> None:
    tried: set[str] = set()
    problems = []
    while len(tried) < len(FACTIONS):
        bot.open_battle_mode("Legend Trial")
        if bot.wait_for(LIST, contains=True, timeout=15) is None:
            raise BotError("Die Liste der Türme hat sich nicht geöffnet")
        towers = [t for t in open_towers(bot.look()) if t.name not in tried]
        if not towers:
            bot.goto_overview()
            break
        tower = towers[0]
        tried.add(tower.name)
        try:
            climb(bot, tower)
        except BotError as error:
            # Ein Turm darf die anderen nicht aufhalten.
            log.warning("Tower of %s: %s", tower.name, error)
            bot.save_debug("turm_fehler")
            problems.append(f"Tower of {tower.name}: {error}")
        bot.goto_overview()
    if not tried:
        bot.save_debug("tuerme")
        raise BotError("Keinen offenen Turm gefunden")
    if problems:
        raise BotError("; ".join(problems))


def climb(bot: Bot, tower: Tower) -> None:
    log.info("Tower of %s, Stockwerk %s", tower.name, tower.floor)
    bot.tap(tower.button, wait=3)
    wins, prepared = 0, False
    try:
        # Nach einem Sieg führt "Next" zum nächsten Kampf. Landet der Bot im Turm, tippt er dort weiter.
        while challenge := bot.wait_for("Challenge", contains=True, timeout=8):
            bot.tap(challenge, wait=3)
            if not prepared:
                if not bot.wait_until(stages.ready, timeout=25):
                    raise BotError("Die Aufstellung kam nicht")
                lineup.prepare_faction(bot, tower.faction)
                prepared = True
            notes = len(bot.notes)
            try:
                more = stages.push(bot, f"Tower of {tower.name}")
            finally:
                del bot.notes[notes:]  # push zählt Stages, hier sind es Stockwerke
            wins += more
            if not more:
                break
        if not prepared:
            log.info("Hier gibt es gerade kein Stockwerk zum Kämpfen.")
            bot.save_debug("turm")
    finally:
        bot.note(f"Tower of {tower.name}: {wins} {FLOORS}, Start bei Stockwerk {tower.floor}")
