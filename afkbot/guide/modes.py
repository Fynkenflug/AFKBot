"""Wie gut ein Held in einem bestimmten Modus ist. In der Arena sind andere Helden gut als in Stages.

Quelle: joytify.com, "Best Heroes Recommendations for Every Game Mode", 19.08.2026, geprüft am 24.12.2026.
Senea und Aster im Dream Realm: Pocket Tactics vom 02.11.2026, gelesen bei ligmar.io am 02.01.2027.
Die Einstufung steht fest im Code. Neuere Helden behalten ihre Stufe aus der täglichen Rangliste.
"""

from __future__ import annotations

from ..invest import Entry
from . import bosses
from .bosses import DREAM
from .store import key

STAGES, ARENA = "AFK Stages", "Arena"
ORDER = ("S+", "S", "A+", "A", "B", "C", "D")

_LISTS = {
    STAGES: {
        "S+": "Frieren, Mehira, Saida, Hugin, Rolan, Velara, Alna, Gunnar",
        "S": "Faramor, Galahad, Silven, Baelran, Cyran, Eironn, Elijah & Lailah, Himmel, Solise, Thador",
        "A+": "Athalia, Bryon, Shemira, Kulu, Peggy, Ravion, Shadewing, Zandrok, Zanie, Aurora, Contess, "
        "Niru, Callan, Daimon, Phraesto",
        "A": "Arden, Florabelle, Gwyneth, Marcille, Nazrik, Odie, Sylphira, Bonnie, Kordan, Lily May, "
        "Lucy Heartfilia, Nerion, Satrana, Scarlita, Shakir, Talene, Koko, Ludovic, Rowan, "
        "Smokey & Meerky, Brutus, Dunlingr, Laios, Tilaya",
        "C": "Dionel, Korin, Lyca",
    },
    ARENA: {
        "S+": "Frieren, Gwyneth, Orion, Sylphira, Kulu, Contess, Rolan, Alna, Dunlingr, Gunnar",
        "S": "Athalia, Cryonaia, Marcille, Aliceth, Mehira, Saida, Evie, Solise",
        "A+": "Dionel, Perseus, Silven, Baelran, Cyran, Eironn, Nerion, Ravion, Zandrok, Zorya, "
        "Elijah & Lailah, Himmel, Pandora, Callan, Hepler, Thador",
        "A": "Pang, Shemira, Bonnie, Igor, Kordan, Lily May, Satrana, Shadewing, Shakir, Tasi, Ulmus, "
        "Hugin, Koko, Ludovic, Niru, Rowan, Daimon, Gerda, Phraesto, Tilaya",
    },
    DREAM: {
        "S+": "Frieren, Gwyneth, Aliceth, Contess, Elijah & Lailah, Rolan, Gunnar, Senea",
        "S": "Galahad, Reinier, Solise",
        "A+": "Silven, Kruger, Peggy, Talene, Zanie, Aurora, Himmel, Hugin, Pandora",
        "A": "Aster, Florabelle, Nazrik, Shemira, Sylphira, Cassadee, Kordan, Lamentis, Lyca, Parisa, Ravion, Saida, "
        "Shadewing, Damian, Fay, Hewynn, Koko, Mikola, Smokey & Meerky, Sonja, Velara, Phraesto, Thador, Thoran",
    },
}
TIERS = {
    mode: {key(name): tier for tier, names in lists.items() for name in names.split(",")}
    for mode, lists in _LISTS.items()
}
# Für Stages und Arena bleibt es bei den beiden ersten Listen, damit dort dieselben Teams stehen wie bisher.
_KNOWN = {name for mode in (STAGES, ARENA) for name in TIERS[mode]}


def tier_in(mode: str, name: str, general: str) -> str:
    """Stufe eines Helden im Modus. general ist seine Stufe in der täglichen Rangliste."""
    # "Dream Realm: Skyclops" hat dieselbe Liste wie "Dream Realm", der Boss kommt in for_mode dazu.
    tiers = TIERS[mode.partition(":")[0]]
    if tier := tiers.get(key(name)):
        return tier
    if key(name) in _KNOWN and general in ("S", "A"):
        return "B"  # bewertet, aber hier nicht unter den guten
    return general


def for_mode(entries: list[Entry], mode: str) -> list[Entry]:
    return [
        (hero, bosses.adjust(mode, hero.name, tier_in(mode, hero.name, tier), kind), kind)
        for hero, tier, kind in entries
    ]
