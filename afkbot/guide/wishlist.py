"""Wer auf die Wunschliste gehört (Plan 25).

Unter "All-Hero" kommen je Fraktion nur die zwei S-Level- und zwei A-Level-Helden, die auf der Liste stehen (Text im
Spiel, 30.12.2026). Zuerst nimmt der Bot die Zielhelden (goals.py), dann die besten der Fraktion. Wer nach dem
Guide fertig ist, macht Platz für den nächsten.

Reihenfolge der Helden: afk.global/afk-journey/tier-list, Stand 27.12.2026. S- und A-Level: gacha.gg.
Celestial, Hypogean und Dimensional lassen sich dort nicht wünschen.
"""

from __future__ import annotations

from ..invest import ASCENSIONS, PARAGON_NEEDS, Hero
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


def choose(
    goals: list[str], heroes: list[Hero], ranking: dict[str, str] | None = None
) -> dict[str, dict[str, list[str]]]:
    """Je Fraktion und Level die Helden, wichtigster zuerst. Die ersten zwei sind die Wahl, der Rest ist Ersatz.

    Ersatz braucht es, weil ganz neue Helden erst später auf die Liste dürfen. Wer nach dem Guide genug Kopien hat,
    rutscht nach hinten oder fällt heraus, siehe need. ranking: Stufe je Held aus der täglichen Rangliste.
    """
    own = {key(h.name): h for h in heroes}
    tiers = {key(name): tier for name, tier in (ranking or {}).items()}
    wanted = {key(name): i for i, name in enumerate(goals)}
    paragon = sum(_reached(h, "Supreme+") for h in heroes) >= PARAGON_NEEDS[0][1]

    def rank(name: str) -> int | None:
        k = key(name)
        return need(own.get(k), tiers.get(k, "") if ranking else "A", k in wanted, paragon)

    return {
        faction: {
            level: sorted(
                (n for n in names.split(",") if rank(n) is not None),
                key=lambda n: (rank(n), wanted.get(key(n), len(goals))),
            )
            for level, names in levels.items()
        }
        for faction, levels in FACTIONS.items()
    }


def need(hero: Hero | None, tier: str, goal: bool, paragon: bool) -> int | None:
    """Wie dringend ein Held noch Kopien braucht, 0 zuerst. None: Er ist fertig und macht Platz.

    Die Ziele sind dieselben wie bei den Aufstiegen (invest.targets): Zielhelden und Stufe S und A bis Supreme+, Stufe B
    bis Mythic+. Danach bringen Kopien von B-Helden nur noch wenig, sie kommen erst nach allen anderen guten. Paragon
    lohnt sich nur für S und A und erst, wenn es freigeschaltet ist.
    """
    if hero is not None and _reached(hero, "Supreme+"):
        return 2 if paragon and tier in ("S", "A") and hero.ascension != ASCENSIONS[-1] else None
    if goal or tier in ("S", "A"):
        return 0
    if tier == "B":
        return 1 if hero is not None and _reached(hero, "Mythic+") else 0
    return 3


def _reached(hero: Hero, wanted: str) -> bool:
    return hero.ascension is not None and ASCENSIONS.index(hero.ascension) >= ASCENSIONS.index(wanted)


def lines(goals: list[str], heroes: list[Hero], ranking: dict[str, str] | None = None) -> list[str]:
    """Der Abschnitt für guide.txt."""
    text = ["", "Vorschlag für die Wunschliste (Noble Tavern, All-Hero):"]
    for faction, levels in choose(goals, heroes, ranking).items():
        parts = [
            f"{level}-Level {', '.join(names[:PER_LEVEL])} (Ersatz: {', '.join(names[PER_LEVEL : PER_LEVEL + 2])})"
            for level, names in levels.items()
        ]
        text.append(f"  {faction}: {'; '.join(parts)}")
    return text
