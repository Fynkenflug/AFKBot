"""Gleicht die eigenen Helden täglich mit einer aktuellen Rangliste aus dem Netz ab.

Das Ergebnis steht in guide.txt. Aus dem Netz kommt nur die Einstufung der Helden. Sie bestimmt,
wen der Bot aufstellt und wen er aufsteigen lässt (tasks/ascend.py, abschaltbar).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .. import invest
from . import advisor, goals, store, teams, wishlist
from .report import make_plan, report
from .web import GuideError

__all__ = ["GuideError", "State", "load", "report", "update"]


@dataclass
class State:
    """Aktueller Guide zusammen mit den eigenen Helden und dem nächsten Vorschlag."""

    guide: dict
    heroes: list[invest.Hero]
    roster: dict
    advice: advisor.Advice
    warning: str
    goals: list[goals.Goal] = field(default_factory=list)
    unknown_goals: list[str] = field(default_factory=list)


def load(
    root: Path, own: list[str], fetch=None, pause=time.sleep, phase: str = "auto", wishes: list[str] = ()
) -> State:
    """Aktualisiert die Rangliste, falls sie älter als einen Tag ist, und wertet sie aus."""
    if phase not in ("auto", *invest.PHASES):
        raise ValueError(f"guide.phase muss auto, {', '.join(invest.PHASES)} sein, nicht {phase!r}")
    roster = store.load_roster(root)
    entries = [invest.parse_entry(text) for text in own]
    heroes = store.merge_heroes(roster, entries)
    path = root / store.RANKING_FILE
    guide, warning = store.refresh(path, fetch)
    owned = [h["name"] for h in roster.get("helden", [])]
    extra = [invest.Hero(name) for name in teams.almost_complete(owned)]
    store.add_kinds(guide, heroes + extra, path, fetch, pause)
    now = datetime.now()
    chosen = goals.choose(guide["helden"], heroes, wishes)
    names = tuple(goal.name for goal in chosen)
    advice = advisor.advise(guide, make_plan(guide, heroes), heroes, roster, entries, phase, now, names)
    if heroes:
        advisor.record(root, advice, now)
    unknown = goals.unknown_wishes(guide["helden"], heroes, wishes)
    return State(guide, heroes, roster, advice, warning, chosen, unknown)


def update(
    root: Path, own: list[str], fetch=None, pause=time.sleep, phase: str = "auto", wishes: list[str] = ()
) -> str:
    """Aktualisiert alles und schreibt guide.txt."""
    state = load(root, own, fetch, pause, phase, wishes)
    text = report(
        state.guide,
        state.heroes,
        scanned=state.roster,
        wanted_phase=phase,
        goals=state.goals,
        unknown=state.unknown_goals,
    )
    text += "\n" + "\n".join(
        wishlist.lines([g.name for g in state.goals], state.heroes, state.guide["helden"])
    )
    text += "\n\n" + "\n".join([*state.advice.lines(), f"  {advisor.trust(root).text}"])
    if state.warning:
        text += f"\n\nHinweis: {state.warning}"
    (root / "guide.txt").write_text(text + "\n", encoding="utf-8")
    return text
