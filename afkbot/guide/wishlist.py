"""Wer auf die Wunschliste gehört (Plan 25).

Unter "All-Hero" kommen je Fraktion nur die zwei S-Level- und zwei A-Level-Helden, die auf der Liste stehen (Text im
Spiel, 30.12.2026). Zuerst nimmt der Bot die Zielhelden (goals.py), dann die besten der Fraktion. Wer fertig
aufgestiegen ist, macht Platz für den nächsten.

Reihenfolge der Helden: afk.global/afk-journey/tier-list, Stand 27.12.2026. S- und A-Level: gacha.gg.
Celestial, Hypogean und Dimensional lassen sich dort nicht wünschen.
"""

from __future__ import annotations

from ..invest import ASCENSIONS, Hero
from .goals import DONE
from .store import key

PER_LEVEL = 2
FACTIONS = {
    "Lightbearer": {
        "S": "Rowan,Gwyneth,Peggy,Sonja,Cyran,Vala,Perseus,Orion,Thane,Temesia,Cassadee",
        "A": "Silven,Hugin,Zanie,Evie,Sinbad,Korin,Marilee,Lucca,Lucius,Estrilda,Walker,Valen",
    },
    "Mauler": {
        "S": "Galahad,Smokey & Meerky,Nazrik,Shakir,Zandrok,Mikola,Brutus,Hepler,Alsa,Rhys",
        "A": "Koko,Odie,Kordan,Antandra,Kazim,Satrana,Seth,Gerda,Soren,Kruger",
    },
    "Wilder": {
        "S": "Velara,Solise,Ravion,Eironn,Bryon,Lily May,Hewynn,Lorsan,Florabelle,Pang,Tasi,Pippa",
        "A": "Faramor,Thador,Ulmus,Tilaya,Arden,Lenya,Lyca,Damian,Parisa,Kafra",
    },
    "Graveborn": {
        "S": "Senea,Shemira,Tephesia,Eryndor,Daimon,Ludovic,Thoran,Cecia,Carolina,Nara",
        "A": "Bonnie,Shadewing,Isabella,Niru,Callan,Nerion,Valka,Viperian,Silvina,Karma",
    },
}


def choose(goals: list[str], heroes: list[Hero]) -> dict[str, dict[str, list[str]]]:
    """Je Fraktion und Level die Helden, wichtigster zuerst. Die ersten zwei sind die Wahl, der Rest ist Ersatz.

    Ersatz braucht es, weil ganz neue Helden erst später auf die Liste dürfen.
    """
    done = {key(h.name) for h in heroes if h.ascension and ASCENSIONS.index(h.ascension) >= DONE}
    place = {key(name): i for i, name in enumerate(goals)}
    return {
        faction: {
            level: sorted(
                (n for n in names.split(",") if key(n) not in done),
                key=lambda n: place.get(key(n), len(goals)),
            )
            for level, names in levels.items()
        }
        for faction, levels in FACTIONS.items()
    }


def lines(goals: list[str], heroes: list[Hero]) -> list[str]:
    """Der Abschnitt für guide.txt."""
    text = ["", "Vorschlag für die Wunschliste (Noble Tavern, All-Hero):"]
    for faction, levels in choose(goals, heroes).items():
        parts = [
            f"{level}-Level {', '.join(names[:PER_LEVEL])} (Ersatz: {', '.join(names[PER_LEVEL : PER_LEVEL + 2])})"
            for level, names in levels.items()
        ]
        text.append(f"  {faction}: {'; '.join(parts)}")
    return text
