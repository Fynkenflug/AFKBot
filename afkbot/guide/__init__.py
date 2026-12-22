"""Gleicht die eigenen Helden täglich mit einer aktuellen Rangliste aus dem Netz ab.

Das Ergebnis ist nur eine Empfehlung in guide.txt. Aus dem Netz wird nichts
übernommen, das den Bot im Spiel etwas antippen oder ausgeben lässt.
"""

from __future__ import annotations

import time
from pathlib import Path

from .. import invest
from . import store
from .report import report
from .web import GuideError

__all__ = ["GuideError", "report", "update"]


def update(root: Path, own: list[str], fetch=None, pause=time.sleep, phase: str = "auto") -> str:
    """Aktualisiert die Liste und schreibt guide.txt."""
    if phase not in ("auto", *invest.PHASES):
        raise ValueError(f"guide.phase muss auto, {', '.join(invest.PHASES)} sein, nicht {phase!r}")
    roster = store.load_roster(root)
    heroes = store.merge_heroes(roster, [invest.parse_entry(text) for text in own])
    path = root / store.RANKING_FILE
    guide, warning = store.refresh(path, fetch)
    store.add_kinds(guide, heroes, path, fetch, pause)
    text = report(guide, heroes, scanned=roster, wanted_phase=phase)
    if warning:
        text += f"\n\nHinweis: {warning}"
    (root / "guide.txt").write_text(text + "\n", encoding="utf-8")
    return text
