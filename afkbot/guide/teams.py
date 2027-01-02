"""Fertige Teams aus Guides je Modus. Ihre Helden passen mit ihren Fähigkeiten zusammen.

Die Teams stehen fest im Code, jedes mit Quelle und Datum. Ist ein Team zu alt, benutzt der Bot es
nicht mehr. Fehlt genau ein Held, nimmt er dafür den besten eigenen Helden derselben Klasse.
Passt kein Team, stellt er es wie bisher nach der Rangliste zusammen.

Für die AFK Stages gibt es mit options() mehrere Teams, die der Bot je Stage höchstens zwei
ausprobiert. Womit er zuletzt gewonnen hat, steht in teams.json, dazu das Team davor als zweites.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .. import team
from ..invest import TEAM_SIZE, Entry
from . import bosses
from .bosses import DREAM
from .modes import ARENA, STAGES
from .store import key

log = logging.getLogger("afkbot")

BEST_FILE = "teams.json"
MAIN, SECOND = "stages", "stages_zweites"
LAST_WINNER = "dem letzten Sieg"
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
        # "Shemira Wilders", das Team für Konten vor der Season
        *_teams("prydwen.gg und lootbar.com", date(2026, 12, 28), "Thador, Eironn, Ulmus, Rowan, Shemira"),
    ],
    # Aufgezeichnete Kämpfe aus der Supreme League (Season 8, Stand 28.12.2026), nach Anteil der Siege sortiert.
    # Angriff und Verteidigung trennt die Quelle nicht. Wer nur als Ergänzung genannt ist, steht hinten.
    ARENA: [
        *_teams(
            "afkstargazer.com und gachacalculator.com, 83 von 107 gewonnen",
            date(2026, 12, 28),
            "Marene, Rolan, Dunlingr, Aliceth, Elijah & Lailah",
        ),
        *_teams(
            "afkstargazer.com, 115 von 159 gewonnen",
            date(2026, 12, 28),
            "Contess, Gunnar, Aneva, Callan, Tephesia",
        ),
        *_teams(
            "afkstargazer.com, 273 von 397 gewonnen",
            date(2026, 12, 28),
            "Rolan, Elijah & Lailah, Sylphira, Mehira, Lily May",
        ),
        *_teams(
            "afkstargazer.com, 925 von 1396 gewonnen",
            date(2026, 12, 28),
            "Contess, Gunnar, Frieren, Himmel, Saida",
        ),
        *_teams(
            "afkstargazer.com, 835 von 1284 gewonnen",
            date(2026, 12, 28),
            "Orion, Rolan, Perseus, Evie, Zandrok",
        ),
        # Das günstigste Team, fast nur Helden der Stufe A
        *_teams(
            "afkstargazer.com und gachacalculator.com, 468 von 767 gewonnen",
            date(2026, 12, 28),
            "Marene, Kazim, Dunlingr, Satrana, Hepler",
        ),
        *_teams(
            "afkstargazer.com, 550 von 934 gewonnen",
            date(2026, 12, 28),
            "Gwyneth, Gunnar, Dunlingr, Kulu, Contess",
        ),
        *_teams(
            "afkstargazer.com, 493 von 872 gewonnen",
            date(2026, 12, 28),
            "Senea, Alna, Zorya, Evie, Daimon",
        ),
        *_teams(
            "afkstargazer.com, 106 von 137 gewonnen",
            date(2026, 11, 16),
            "Rolan, Elijah & Lailah, Aliceth, Athalia, Sylphira",
        ),
    ],
}

# Dream Realm in Season 8: berechnete Kämpfe mit voll ausgebauten Helden. Nachgelesen am 02.01.2027.
_SIMULATED = {
    "King Croaker": (
        "Athalia, Contess, Frieren, Rolan, Senea",
        "Athalia, Contess, Frieren, Aster, Rolan",
        "Athalia, Elijah & Lailah, Frieren, Rolan, Senea",
    ),
    "Snow Stomper": (
        "Solise, Contess, Rolan, Evie, Senea",
        "Solise, Peggy, Rolan, Evie, Senea",
        "Saida, Contess, Rolan, Evie, Senea",
    ),
    "Midnight Harvester": (
        "Rowan, Frieren, Aster, Rolan, Evie",
        "Frieren, Aster, Smokey & Meerky, Rolan, Damian",
        "Frieren, Aster, Aliceth, Rolan, Damian",
    ),
    "Doomscourge": (
        "Aurora, Peggy, Lamentis, Aster, Rolan",
        "Aurora, Frieren, Lamentis, Aster, Rolan",
        "Laios, Aurora, Lamentis, Aster, Rolan",
    ),
    "Talking Root": (
        "Valka, Sylphira, Baden, Aurora, Rolan",
        "Valka, Baelran, Sylphira, Baden, Rolan",
        "Athalia, Baelran, Sylphira, Baden, Rolan",
    ),
    "Mirage Frostspike": (
        "Rowan, Contess, Frieren, Aster, Rolan",
        "Contess, Peggy, Frieren, Aster, Rolan",
        "Rowan, Peggy, Frieren, Aster, Rolan",
    ),
    "Novik": (
        "Contess, Aster, Smokey & Meerky, Rolan, Senea",
        "Contess, Peggy, Aster, Rolan, Senea",
        "Contess, Aster, Rolan, Hugin, Senea",
    ),
    "Marshtoad": (
        "Shemira, Contess, Nazrik, Aster, Rolan",
        "Shemira, Contess, Aster, Rolan, Marene",
        "Shemira, Solise, Contess, Aster, Rolan",
    ),
}
TEAMS |= {
    bosses.mode(boss): _teams("gacha.gg", date(2026, 10, 29), *lines) for boss, lines in _SIMULATED.items()
}
# Für einen Boss ohne eigenes Team. Senea kommt zuletzt, gegen manche Bosse taugen normale Angriffe nichts.
TEAMS[DREAM] = _teams(
    "gachacalculator.com",
    date(2026, 12, 25),
    "Aster, Frieren, Rolan, Contess, Rowan",
    "Senea, Rolan, Contess, Solise, Evie",
)


# Aufgaben der Helden aus dem Einsteiger-Team. Fehlt einer, übernimmt ein eigener dieselbe Aufgabe.
STARTER = {"Thador": "Tank", "Eironn": "Schaden", "Ulmus": "Tank", "Rowan": "Support", "Shemira": "Schaden"}
CARRY, CARRY_FACTION = "Shemira", "Graveborn"  # um sie herum ist das Team gebaut
MIN_OWN = 2  # so viele Helden des Einsteiger-Teams müssen da sein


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
    if (
        mode.startswith((ARENA, DREAM))
        and size == TEAM_SIZE
        and not faction
        and (strong := team.with_bonus(entries))
    ):
        # Nur nach der Rangliste standen dort am 31.12.2026 schwach aufgestiegene Helden wie Evie.
        return strong, f"Rangliste mit Aufstieg und Fraktionsbonus von {team.bonus(strong):.0%}"
    return team.choose(entries, faction, size), "Rangliste, kein Guide-Team passt zu euren Helden"


def _starter(entries: list[Entry]) -> tuple[list[Entry], str]:
    """Das Einsteiger-Team, fehlende Helden ersetzt durch die besten eigenen mit derselben Aufgabe."""
    own = {key(entry[0].name): entry for entry in entries}
    there = [own[key(name)] for name in STARTER if key(name) in own]
    lost = [name for name in STARTER if key(name) not in own]
    if len(there) < MIN_OWN or not lost:
        return [], ""
    carry = next(
        (e for e in team.ranked(entries) if team.role(e) == "Schaden" and CARRY_FACTION in e[2]), None
    )
    fixed, open_roles = list(there), Counter(STARTER[name] for name in lost)
    if CARRY in lost and carry:
        fixed.append(carry)
        open_roles -= Counter(["Schaden"])
    chosen = team.with_bonus(entries, fixed, open_roles)
    extra = [e[0].name for e in chosen if e not in there]
    return chosen, f"Guide prydwen.gg, {', '.join(extra)} statt {', '.join(lost)}"


def options(
    entries: list[Entry], kinds: dict[str, str], today: date | None = None
) -> list[tuple[list[Entry], str]]:
    """Teams für die AFK Stages, das aussichtsreichste zuerst: Guide, Fraktionsbonus, Rangliste."""
    first = choose(STAGES, entries, kinds, today=today)
    extra = team.with_bonus(entries)
    found = [_starter(entries)]
    for chosen in (extra, team.with_bonus(entries, unlike=extra)):
        found.append((chosen, f"Rangliste mit Fraktionsbonus von {team.bonus(chosen):.0%}"))
    # Ein vollständiges Guide-Team geht vor, die reine Rangliste kommt zuletzt.
    found.insert(0 if first[1].startswith("Guide") else len(found), first)
    different: dict[frozenset, tuple[list[Entry], str]] = {}
    for chosen, reason in found:
        if chosen:
            different.setdefault(team_key(chosen), (chosen, reason))
    return list(different.values())


def team_key(entries: list[Entry]) -> frozenset[str]:
    return frozenset(key(e[0].name) for e in entries)


def pick(
    folder: Path, entries: list[Entry], kinds: dict[str, str], skip: Iterable[frozenset[str]] = ()
) -> tuple[list[Entry], str]:
    """Das Team vom letzten Sieg, sonst der nächste Vorschlag. skip: Diese haben hier schon verloren."""
    own = {key(e[0].name): e for e in entries}
    found = options(entries, kinds)
    for names, why in ((load_best(folder, SECOND), "das zweite Team"), (load_best(folder), LAST_WINNER)):
        if names and names <= set(own):
            found.insert(0, ([own[name] for name in sorted(names)], why))
    return next((option for option in found if team_key(option[0]) not in set(skip)), ([], ""))


def load_best(folder: Path, which: str = MAIN) -> frozenset[str]:
    try:
        return frozenset(json.loads((folder / BEST_FILE).read_text(encoding="utf-8"))[which])
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()


def save_best(folder: Path, names: frozenset[str]) -> None:
    """Merkt sich den Sieger. Gewann vorher ein anderes Team, wird das zum zweiten."""
    before = load_best(folder)
    second = load_best(folder, SECOND) if before == names else before
    known = {MAIN: sorted(names), SECOND: sorted(second)}
    try:
        (folder / BEST_FILE).write_text(json.dumps(known), encoding="utf-8")
    except OSError as error:
        log.warning("Das beste Team ließ sich nicht merken: %s", error)
