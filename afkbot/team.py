"""Stellt aus den eigenen Helden das beste Team nach der Rangliste zusammen."""

from __future__ import annotations

from .guide.modes import ORDER
from .invest import ASCENSIONS, TEAM_SIZE, Entry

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


def missing_roles(team: list[Entry]) -> list[str]:
    return [role for role in ROLES if not any(e[2].endswith(role) for e in team)]
