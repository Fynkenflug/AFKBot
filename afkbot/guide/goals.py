"""Zielhelden: wenige Helden, auf die sich Aufstiege und später auch die Wunschliste richten.

Zuerst kommen eigene Wünsche aus der Einstellung guide.ziele, dann das Guide-Team, für das am
wenigsten fehlt, dann die besten Helden für Arena und AFK Stages. Wer Supreme+ erreicht hat, ist
fertig, und der nächste rückt nach. Auch Helden, die noch fehlen, können Ziele sein.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..invest import ASCENSIONS, Hero
from . import teams
from .modes import ARENA, STAGES, TIERS
from .store import key

MAX_GOALS = 8
PER_MODE = 2  # so viele kommen für jeden Modus zum Hauptteam dazu
DONE = ASCENSIONS.index("Supreme+")


@dataclass(frozen=True)
class Goal:
    name: str
    tier: str  # Stufe der täglichen Rangliste, leer wenn der Held dort fehlt
    ascension: str | None
    owned: bool
    why: str


def _progress(hero: Hero | None) -> float:
    """0, wenn der Held fehlt, sonst 1 bis 2, je nachdem wie weit er schon ist."""
    if hero is None:
        return 0.0
    level = ASCENSIONS.index(hero.ascension) if hero.ascension else 0
    return 1 + min(level, DONE) / DONE


def main_team(own: dict[str, Hero], today: date | None = None) -> teams.GuideTeam | None:
    """Das Guide-Team für die Stages, dessen Helden schon am weitesten sind. Sonst das erste."""
    found = teams.current(STAGES, today)
    return max(found, key=lambda t: sum(_progress(own.get(key(n))) for n in t.heroes), default=None)


def choose(
    ranking: dict[str, str], heroes: list[Hero], wishes: list[str], today: date | None = None
) -> list[Goal]:
    """Die Zielhelden, wichtigster zuerst. ranking: Stufe je Held aus der täglichen Rangliste."""
    names = {key(name): name for name in ranking}
    own = {key(h.name): h for h in heroes}
    found: dict[str, Goal] = {}

    def add(name: str, why: str) -> bool:
        k = key(name)
        hero = own.get(k)
        done = hero is not None and hero.ascension is not None and ASCENSIONS.index(hero.ascension) >= DONE
        if k in found or done:
            return False
        name = names.get(k, name)
        found[k] = Goal(name, ranking.get(name, ""), hero.ascension if hero else None, hero is not None, why)
        return True

    for name in wishes:
        add(name, "euer Wunsch")
    if team := main_team(own, today):
        for name in team.heroes:
            add(name, f"Hauptteam nach {team.source}")
    for mode in (ARENA, STAGES):
        # Bei gleicher Stufe zuerst, wer schon da und weiter aufgestiegen ist.
        best = [n for n in ranking if TIERS[mode].get(key(n)) == "S+" and ranking[n] in ("S", "A")]
        best.sort(key=lambda n: -_progress(own.get(key(n))))
        added = 0
        for name in best:
            if added >= PER_MODE:
                break
            added += add(name, f"stark in {mode}")
    return list(found.values())[: max(MAX_GOALS, len(wishes))]


def unknown_wishes(ranking: dict[str, str], heroes: list[Hero], wishes: list[str]) -> list[str]:
    known = {key(name) for name in ranking} | {key(h.name) for h in heroes}
    return [name for name in wishes if key(name) not in known]


def lines(goals: list[Goal], unknown: list[str]) -> list[str]:
    """Der Abschnitt für guide.txt."""
    text = ["", "Zielhelden, wichtigster zuerst:"] if goals else []
    for goal in goals:
        state = "fehlt noch" if not goal.owned else goal.ascension or "Aufstieg unbekannt"
        tier = f"Stufe {goal.tier}" if goal.tier else "nicht in der Rangliste"
        by_hand = "" if goal.tier in ("S", "A") else ", steigt nur von Hand auf"
        text.append(f"  {goal.name} ({tier}{by_hand}): {state}, {goal.why}")
    if unknown:
        text += ["", "Bei [guide] ziele kenne ich nicht: " + ", ".join(unknown) + ". Tippfehler?"]
    return text
