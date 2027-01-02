"""Bosse im Dream Realm: wer gegen welchen gut ist.

Die Empfehlungen zeigt das Spiel selbst beim Boss an, zusammengetragen auf gacha.gg und afk.global, nachgelesen am
02.01.2027. Kam ein Boss in mehreren Seasons vor, stehen hier alle Empfohlenen. Fertige Teams stehen in teams.py.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

from .store import key

DREAM = "Dream Realm"
SIMILAR = 0.85  # "Skyclopso" statt "Skyclops" kam am 30.12.2026 vor


@dataclass(frozen=True)
class Boss:
    good: frozenset[str]  # Schlüssel der empfohlenen Helden
    avoid: frozenset[str] = frozenset()
    ranged_only: bool = False


def _keys(names: str) -> frozenset[str]:
    return frozenset(key(name) for name in names.split(",") if name.strip())


def _boss(good: str, avoid: str = "", ranged_only: bool = False) -> Boss:
    return Boss(_keys(good), _keys(avoid), ranged_only)


BOSSES = {
    "Skyclops": _boss("Cecia, Mirael, Brutus, Smokey & Meerky, Hewynn"),
    "King Croaker": _boss(
        "Thoran, Talene, Saida, Senea, Zanie, Galahad, Aster, Frieren, Athalia, Aurora, Aliceth, Shemira, Reinier, "
        "Florabelle, Odie, Walker, Baelran"
    ),
    "Necrodrakon": _boss(
        "Marilee, Korin, Temesia, Seth, Vala, Shakir, Rhys, Smokey & Meerky, Reinier, Kruger, Harak, Ravion, Kulu, "
        "Sinbad, Lily May, Aurora"
    ),
    "Snow Stomper": _boss(
        "Gwyneth, Zanie, Nazrik, Senea, Indris, Reinier, Kruger, Gunnar, Contess, Florabelle, Marilee, Odie, Dionel, "
        "Parisa, Walker, Thoran, Granny Dahnie"
    ),
    "Midnight Harvester": _boss("Elijah & Lailah, Galahad, Sylphira, Frieren, Rolan, Solise, Aster"),
    "Doomscourge": _boss("Florabelle, Aurora, Zanie, Lamentis, Hodgkin, Aster, Laios"),
    "Talking Root": _boss("Baelran, Zandrok, Kordan, Perseus, Orion, Valka, Sylphira, Baden, Athalia"),
    # Er nimmt dem ganzen Team 360 Angriffstempo, Helden mit normalen Angriffen taugen dann nichts.
    "Mirage Frostspike": _boss(
        "Frieren, Aster, Galahad, Rowan, Ludovic, Mikola, Faramor, Shemira, Pang", "Senea"
    ),
    # Wer direkt neben ihm steht, macht 99 % weniger Schaden.
    "Novik": _boss("Gwyneth, Senea, Frieren, Galahad, Aster", ranged_only=True),
    "Marshtoad": _boss("Gwyneth, Galahad, Solise, Gunnar, Senea, Aster, Shemira"),
    "Lone Gaze": _boss("Temesia, Scarlita, Seth, Shakir, Berial, Brutus, Koko, Lucius, Hewynn, Antandra"),
    "Alpha Bear": _boss("Koko, Lucius, Korin, Thoran, Kruger, Lumont, Dionel, Bryon, Florabelle"),
    "Crystal Beetle": _boss("Phraesto, Talene, Alsa, Lily May, Shemira, Koko, Korin, Lucius, Scarlita"),
    "Orson": _boss("Alsa, Reinier, Marilee, Walker, Phraesto, Mikola, Shakir, Korin, Granny Dahnie"),
    "Thalassa": _boss(
        "Marilee, Odie, Lily May, Talene, Shemira, Aliceth, Zanie, Kulu, Smokey & Meerky, Hewynn, Elijah & Lailah, "
        "Ludovic, Hugin"
    ),
    "Illucia the Unveiler": _boss("Kruger, Sinbad, Harak, Sonja, Temesia, Shakir, Gwyneth, Indris, Aliceth"),
    "Crazed Shellbrute": _boss("Lily May, Bryon, Valka, Alsa, Cassadee, Kruger, Mikola, Hugin"),
    "Plague Creeper": _boss("Talene, Scarlita, Eironn, Dionel, Atalanta, Shemira, Bonnie, Kulu"),
    "Nocturne Judicator": _boss(
        "Elijah & Lailah, Shakir, Smokey & Meerky, Lyca, Velara, Galahad, Kordan, Reinier, Phraesto, Kruger"
    ),
    "Sigmund": _boss("Indris, Kruger, Shemira, Reinier, Thoran"),
    "Magmazard": _boss("Daimon, Velara, Baelran, Faramor, Elijah & Lailah, Solise, Kordan"),
    "Blightshroom": _boss("Indris, Aurora, Valka, Ludovic, Daimon, Phraesto"),
    "Sarethiel": _boss("Thoran, Talene, Saida, Cryonaia, Shemira"),
    "Gloommaw": _boss("Daimon, Velara, Solise, Pang, Elijah & Lailah, Baelran, Gunnar, Kordan"),
    "Lady Starfallen": _boss("Elijah & Lailah, Smokey & Meerky, Isabella, Evie, Solise"),
}


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def find(texts: Iterable[str]) -> str:
    """Der Boss, dessen Name in den Texten steht. Leer, wenn keiner sicher passt."""
    found = [
        (SequenceMatcher(None, _letters(text), _letters(name)).ratio(), name)
        for text in texts
        for name in BOSSES
    ]
    score, name = max(found, default=(0.0, ""))
    return name if score >= SIMILAR else ""


def mode(boss: str) -> str:
    """Name des Modus, etwa "Dream Realm: Skyclops"."""
    return f"{DREAM}: {boss}" if boss else DREAM


def adjust(mode: str, name: str, tier: str, kind: str) -> str:
    """Stufe gegen diesen Boss. Empfohlene zählen mindestens als S, unpassende höchstens als D."""
    boss = BOSSES.get(mode.partition(": ")[2])
    if boss is None:
        return tier
    near = boss.ranged_only and kind.endswith(("Warrior", "Rogue"))
    if key(name) in boss.avoid or near:
        return "D"
    if key(name) in boss.good:
        return "S+" if tier in ("S+", "S") else "S"
    return tier
