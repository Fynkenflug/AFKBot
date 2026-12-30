"""Wer auf die Wunschliste gehört (Plan 25).

Unter "All-Hero" kommen je Fraktion nur die zwei S-Level- und zwei A-Level-Helden, die auf der Liste stehen (Text im
Spiel, 30.12.2026).

Grundlage: prydwen.gg/afk-journey/guides/wishlist-tips, Stand 09.09.2026. Die Reihenfolge je Fraktion ist die von dort.
Die ersten beiden bleiben bis Supreme+, dann rückt der nächste nach. Einige Helden sind schon mit einer einzigen Kopie
sehr nützlich, die kommen einmal ganz nach vorn. Helden, die dort fehlen, sind nach afk.global/afk-journey/tier-list
vom 27.12.2026 eingeordnet: Senea und Tephesia vorn, alle anderen hinten. S- und A-Level: gacha.gg.
Celestial, Hypogean und Dimensional lassen sich dort nicht wünschen.
"""

from __future__ import annotations

from ..invest import ASCENSIONS, PARAGON_NEEDS, Hero
from .store import key

PER_LEVEL = 2
ONE_COPY = ("Rowan", "Thoran", "Zandrok", "Ludovic", "Callan", "Tilaya")
FACTIONS = {
    "Lightbearer": {
        "S": "Gwyneth,Cyran,Rowan,Peggy,Cassadee,Orion,Sonja,Vala,Perseus,Thane,Temesia",
        "A": "Silven,Hugin,Evie,Zanie,Fay,Sinbad,Korin,Marilee,Lucca,Lucius,Estrilda,Walker,Valen",
    },
    "Mauler": {
        "S": "Galahad,Smokey & Meerky,Shakir,Zandrok,Nazrik,Brutus,Mikola,Hepler,Alsa,Rhys",
        "A": "Kordan,Kruger,Koko,Satrana,Odie,Antandra,Kazim,Seth,Gerda,Soren",
    },
    "Wilder": {
        "S": "Solise,Velara,Eironn,Florabelle,Ravion,Lily May,Bryon,Tasi,Pang,Hewynn,Lorsan,Pippa",
        "A": "Faramor,Thador,Ulmus,Tilaya,Lyca,Lenya,Damian,Arden,Parisa,Kafra",
    },
    "Graveborn": {
        "S": "Senea,Shemira,Tephesia,Daimon,Ludovic,Thoran,Igor,Eryndor,Cecia,Carolina,Nara",
        "A": "Shadewing,Callan,Bonnie,Isabella,Valka,Niru,Nerion,Viperian,Silvina,Karma",
    },
}


def choose(
    wishes: list[str], heroes: list[Hero], ranking: dict[str, str] | None = None
) -> dict[str, dict[str, list[str]]]:
    """Je Fraktion und Level die Helden, wichtigster zuerst. Die ersten zwei sind die Wahl, der Rest ist Ersatz.

    Ersatz braucht es, weil ganz neue Helden erst später auf die Liste dürfen. wishes: eigene Zielhelden aus der
    Konfiguration, sie gehen immer vor. ranking: Stufe je Held aus der täglichen Rangliste.
    """
    own = {key(h.name): h for h in heroes}
    tiers = {key(name): tier for name, tier in (ranking or {}).items()}
    wanted = {key(name): i for i, name in enumerate(wishes)}
    paragon = sum(_reached(h, "Supreme+") for h in heroes) >= PARAGON_NEEDS[0][1]

    def rank(name: str) -> int | None:
        k = key(name)
        return need(name, own.get(k), tiers.get(k) if ranking else "A", k in wanted, paragon)

    return {
        faction: {
            level: sorted(
                (n for n in names.split(",") if rank(n) is not None),
                key=lambda n: (rank(n), wanted.get(key(n), len(wishes))),
            )
            for level, names in levels.items()
        }
        for faction, levels in FACTIONS.items()
    }


def need(name: str, hero: Hero | None, tier: str | None, wished: bool, paragon: bool) -> int | None:
    """Wie dringend ein Held Kopien braucht, 0 zuerst. None: Er ist fertig und macht Platz.

    tier ist None, wenn er heute nicht unter den besten 100 steht. Dann ist die Anleitung für ihn wohl überholt.
    """
    if hero is not None and _reached(hero, "Supreme+"):
        # Paragon lohnt sich nur für S und A und erst, wenn es sonst nichts mehr zu holen gibt.
        return 4 if paragon and tier in ("S", "A") and hero.ascension != ASCENSIONS[-1] else None
    if wished:
        return 0
    if hero is None and name in ONE_COPY:
        return 1
    return 2 if tier else 3


def _reached(hero: Hero, wanted: str) -> bool:
    return hero.ascension is not None and ASCENSIONS.index(hero.ascension) >= ASCENSIONS.index(wanted)


def lines(wishes: list[str], heroes: list[Hero], ranking: dict[str, str] | None = None) -> list[str]:
    """Der Abschnitt für guide.txt."""
    text = ["", "Vorschlag für die Wunschliste (Noble Tavern, All-Hero):"]
    for faction, levels in choose(wishes, heroes, ranking).items():
        parts = [
            f"{level}-Level {', '.join(names[:PER_LEVEL])} (Ersatz: {', '.join(names[PER_LEVEL : PER_LEVEL + 2])})"
            for level, names in levels.items()
        ]
        text.append(f"  {faction}: {'; '.join(parts)}")
    return text
