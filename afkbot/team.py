"""Stellt aus den eigenen Helden das beste Team nach der Rangliste zusammen."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from itertools import combinations

from .guide.modes import ORDER
from .invest import ASCENSIONS, TEAM_SIZE, Entry

FACTIONS = ("Lightbearer", "Mauler", "Wilder", "Graveborn")
ROLES = ("Tank", "Support")  # Support sind im Spiel die Heiler und Unterstützer


def _strength(entry: Entry) -> tuple[int, int, int]:
    """Zuerst zählt die Rangliste, bei Gleichstand Aufstieg und EX-Stufe."""
    hero, tier, _ = entry
    ascension = ASCENSIONS.index(hero.ascension) if hero.ascension else -1
    return ORDER.index(tier) if tier in ORDER else 99, -ascension, -(hero.ex or 0)


def ranked(entries: list[Entry]) -> list[Entry]:
    return sorted(entries, key=_strength)


def choose(entries: list[Entry], faction: str = "", size: int = TEAM_SIZE) -> list[Entry]:
    """Die fünf besten Helden, darunter ein Tank und ein Unterstützer, wenn es sie gibt.

    size: so viele Plätze sind frei, wenn das Spiel einige Helden vorgibt.
    faction: nur Helden dieser Fraktion, zum Beispiel "Wilder" für einen Turm im Legend Trial.
    """
    best_first = [e for e in ranked(entries) if not faction or faction in e[2].split()]
    team = []
    for role in ROLES:
        if best := next((e for e in best_first if e[2].endswith(role)), None):
            team.append(best)
    team += [e for e in best_first if e not in team]
    return team[:size]


# Alle Helden bekommen so viel mehr Angriff und Leben, nachgelesen am 28.12.2026 bei gameleap.com.
BONUS = {(3,): 0.10, (3, 2): 0.14, (4,): 0.18, (4, 1): 0.18, (3, 1): 0.10, (3, 1, 1): 0.10, (5,): 0.22}
WILD = ("Celestial", "Hypogean", "Dimensional")  # Celestial und Hypogean zählen für jede Fraktion
WORTH = {"S+": 1.4, "S": 1.3, "A+": 1.2, "A": 1.1, "B": 1.0, "C": 0.8, "D": 0.6}
PER_ASCENSION = 0.08  # Schätzung: So viel stärker macht jede Aufstiegsstufe
MAX_CANDIDATES = 16


def role(entry: Entry) -> str:
    """Aufgabe im Team: "Tank", "Support" oder "Schaden"."""
    kind = entry[2].split()[-1] if entry[2] else ""
    return kind if kind in ROLES else "Schaden"


def bonus(entries: list[Entry]) -> float:
    """Fraktionsbonus des Teams. Celestial und Hypogean füllen die größte Fraktion auf."""
    factions = Counter(word for e in entries for word in e[2].split() if word in FACTIONS)
    counts = sorted(factions.values(), reverse=True) or [0]
    wild = sum(any(w in e[2].split() for w in WILD[:2]) for e in entries)
    return max(BONUS.get(tuple(c for c in option if c), 0.0) for option in _spread(counts, wild))


def _spread(counts: list[int], wild: int) -> Iterator[list[int]]:
    """Alle Möglichkeiten, die neutralen Helden auf die Fraktionen zu verteilen."""
    if not wild:
        yield sorted(counts, reverse=True)
        return
    for i in range(len(counts)):
        yield from _spread([c + (i == k) for k, c in enumerate(counts)], wild - 1)


def value(entries: list[Entry]) -> float:
    """Geschätzte Stärke: Rangliste mal Aufstieg, dazu der Fraktionsbonus."""
    total = 0.0
    for hero, tier, _ in entries:
        level = ASCENSIONS.index(hero.ascension) if hero.ascension in ASCENSIONS else 0
        total += WORTH.get(tier, 0.6) * (1 + PER_ASCENSION * level)
    return total * (1 + bonus(entries))


def with_bonus(
    entries: list[Entry],
    fixed: list[Entry] = (),
    roles: Counter | None = None,
    unlike: list[Entry] = (),
) -> list[Entry]:
    """Das stärkste Team samt Fraktionsbonus. Leer, wenn keins zusammenkommt.

    fixed: diese Helden sind gesetzt. roles: So viele je Aufgabe kommen dazu. Ohne Angabe braucht das
    Team einen Tank, mindestens einen Unterstützer und zwei Helden, die Schaden machen.
    unlike: Mindestens zwei Helden sollen andere sein als in diesem Team.
    """
    fixed = list(fixed)
    free = [e for e in entries if e not in fixed][:MAX_CANDIDATES]
    best: list[Entry] = []
    for extra in combinations(free, TEAM_SIZE - len(fixed)):
        group = [*fixed, *extra]
        if roles is None:
            have = Counter(map(role, group))
            fits = 1 <= have["Tank"] <= 2 and have["Support"] >= 1 and have["Schaden"] >= 2
        else:
            fits = Counter(map(role, extra)) == roles
        fits = fits and sum(e in unlike for e in group) <= TEAM_SIZE - 2
        if fits and (not best or value(group) > value(best)):
            best = group
    return best


def missing_roles(team: list[Entry]) -> list[str]:
    return [role for role in ROLES if not any(e[2].endswith(role) for e in team)]
