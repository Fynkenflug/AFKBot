"""Fertige Teams aus Guides je Modus. Ihre Helden passen mit ihren Fähigkeiten zusammen.

Die Teams stehen fest im Code, jedes mit Quelle und Datum. Ist ein Team zu alt, benutzt der Bot es
nicht mehr. Fehlt genau ein Held, nimmt er dafür den besten eigenen Helden derselben Klasse.
Passt kein Team, stellt er es wie bisher nach der Rangliste zusammen.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from .. import team
from ..invest import TEAM_SIZE, Entry
from .modes import ARENA, STAGES
from .store import key

MAX_AGE_DAYS = 150  # eine Season dauert etwa vier Monate


@dataclass(frozen=True)
class GuideTeam:
    heroes: tuple[str, ...]
    source: str
    date: date


def _teams(source: str, day: date, *lines: str) -> list[GuideTeam]:
    return [GuideTeam(tuple(name.strip() for name in line.split(",")), source, day) for line in lines]


# Bestes Team zuerst. Alle Angaben am 24.12.2026 nachgelesen.
TEAMS = {
    STAGES: [
        *_teams(
            "enjoygm.com, Season 8",
            date(2026, 11, 23),
            "Gunnar, Rolan, Elijah & Lailah, Senea, Contess",
            "Gunnar, Rolan, Elijah & Lailah, Gwyneth, Contess",
        ),
        *_teams(
            "allclash.com",
            date(2026, 8, 22),
            "Ulmus, Eironn, Bonnie, Daimon, Shemira",
            "Ulmus, Eironn, Smokey & Meerky, Elijah & Lailah, Velara",
            "Elijah & Lailah, Baelran, Velara, Rowan, Hugin",
            "Elijah & Lailah, Phraesto, Odie, Koko, Smokey & Meerky",
        ),
    ],
    # Aufgezeichnete Kämpfe aus der Supreme League, nach Anteil der Siege sortiert
    ARENA: [
        *_teams(
            "afkstargazer.com, 53 von 66 gewonnen",
            date(2026, 11, 16),
            "Rolan, Elijah & Lailah, Lily May, Mehira, Sylphira",
        ),
        *_teams(
            "afkstargazer.com, 32 von 41 gewonnen",
            date(2026, 12, 21),
            "Frieren, Contess, Himmel, Saida, Gunnar",
        ),
        *_teams(
            "afkstargazer.com, 106 von 137 gewonnen",
            date(2026, 11, 16),
            "Rolan, Elijah & Lailah, Aliceth, Athalia, Sylphira",
        ),
    ],
}


def current(mode: str, today: date | None = None) -> list[GuideTeam]:
    today = today or date.today()
    return [t for t in TEAMS.get(mode, []) if (today - t.date).days <= MAX_AGE_DAYS]


def _missing(guide_team: GuideTeam, own: set[str]) -> list[str]:
    return [name for name in guide_team.heroes if key(name) not in own]


def almost_complete(names: Iterable[str]) -> list[str]:
    """Helden, die als einzige zu einem Team fehlen. Der Bot muss dann ihre Klasse kennen."""
    own = {key(name) for name in names}
    lost = [_missing(t, own) for mode in TEAMS for t in current(mode)]
    return list(dict.fromkeys(names[0] for names in lost if len(names) == 1))


def choose(
    mode: str,
    entries: list[Entry],
    kinds: dict[str, str],
    faction: str = "",
    size: int = TEAM_SIZE,
    today: date | None = None,
) -> tuple[list[Entry], str]:
    """Das beste Team aus den eigenen Helden und woher es stammt."""
    own = {key(entry[0].name): entry for entry in entries}
    # In einem Turm ist nur eine Fraktion erlaubt, und manchmal gibt das Spiel Helden vor.
    # Dafür gibt es keine fertigen Teams.
    candidates = (
        [] if faction or size < TEAM_SIZE else [(t, _missing(t, set(own))) for t in current(mode, today)]
    )
    for guide_team, lost in candidates:
        if not lost:
            return [own[key(n)] for n in guide_team.heroes], f"Guide {guide_team.source}"
    roles = {key(name): kind.split()[-1] for name, kind in kinds.items() if kind}
    for guide_team, lost in candidates:
        role = roles.get(key(lost[0])) if len(lost) == 1 else None
        if role is None:
            continue
        there = [own[key(n)] for n in guide_team.heroes if n not in lost]
        spare = next((e for e in team.ranked(entries) if e not in there and e[2].endswith(role)), None)
        if spare:
            why = f"Guide {guide_team.source}, {spare[0].name} statt {lost[0]}"
            return [*there, spare], why
    return team.choose(entries, faction, size), "Rangliste, kein Guide-Team passt zu euren Helden"
