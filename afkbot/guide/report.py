"""Baut aus Rangliste und eigenen Helden den Text für guide.txt."""

from __future__ import annotations

from datetime import UTC, datetime
from difflib import get_close_matches

from .. import invest
from .goals import Goal
from .goals import lines as goal_lines
from .store import key
from .web import URL

STALE_DAYS = 60
ORDER = "SABCD"
# Ab so vielen Helden werden die schwächeren nur noch aufgezählt.
LONG_LIST = 15


def report(
    guide: dict,
    own: list[invest.Hero],
    today: datetime | None = None,
    scanned: dict | None = None,
    wanted_phase: str = "auto",
    goals: list[Goal] = (),
    unknown: list[str] = (),
) -> str:
    tiers: dict[str, str] = guide["helden"]
    known = {key(name): name for name in tiers}
    plan = make_plan(guide, own)
    lines = _header(guide, today or datetime.now(UTC), scanned) + goal_lines(goals, unknown)
    if plan:
        lines += _plan_lines(plan, own, wanted_phase, tuple(g.name for g in goals))
    else:
        lines += ["", "Die besten Helden laut Liste:"]
        lines += [f"  {tier}  {name}" for name, tier in list(tiers.items())[:10]]
    if not own:
        lines += ["", "Mit helden-scannen.bat lese ich eure Helden aus dem Spiel, dann plane ich für sie."]
    lines += _missing(own, known, scanned)
    lines += _moves(guide, [hero.name for hero, _, _ in plan] or list(tiers)[:20])
    return "\n".join(lines)


def make_plan(guide: dict, own: list[invest.Hero]) -> list[invest.Entry]:
    """Eigene Helden, die in der Rangliste stehen, bester zuerst."""
    tiers, kinds = guide["helden"], guide.get("arten") or {}
    known = {key(name): name for name in tiers}
    mine = {known[key(h.name)]: h for h in own if key(h.name) in known}
    return [
        (invest.Hero(name, mine[name].ascension, mine[name].ex), tier, kinds.get(name, ""))
        for name, tier in tiers.items()
        if name in mine
    ]


def _header(guide: dict, today: datetime, scanned: dict | None) -> list[str]:
    lines = [f"Rangliste vom {guide['stand']}, Quelle: {URL}"]
    if scanned:
        lines.append(
            f"Eure Helden: Scan vom {scanned['stand']}. Automatisch gelesen, bitte einmal prüfen, "
            "vor allem das + beim Aufstieg."
        )
    age = (today.date() - datetime.fromisoformat(guide["stand"]).date()).days
    if age > STALE_DAYS:
        lines.append(f"Achtung: Die Liste ist {age} Tage alt und passt vielleicht nicht mehr.")
    return lines


def _plan_lines(
    plan: list[invest.Entry], own: list[invest.Hero], wanted_phase: str, goals: tuple[str, ...] = ()
) -> list[str]:
    phase = invest.find_phase(plan, own, wanted_phase, goals)
    lines = ["", *invest.advice(phase)]
    if wanted_phase == "auto":
        lines.append("  Falls die Phase nicht stimmt: in eigene-config.toml bei [guide] phase festlegen.")
    if steps := invest.next_ascensions(plan, phase):
        lines += ["", "Nächste Aufstiege:", *steps]
    if steps := invest.next_steps(plan, phase):
        lines += ["", "Nächste Schritte bei der exklusiven Ausrüstung (EX):", *steps]

    lines += ["", "Eure Helden, wichtigste zuerst:"]
    short = [h.name for h, tier, _ in plan if tier in "CD"] if len(plan) > LONG_LIST else []
    for entry in plan:
        if entry[0].name not in short:
            lines += invest.describe(*entry, phase)
    if short:
        lines.append("  Stufe C und D, nichts Seltenes investieren: " + ", ".join(short))
    lines += [
        "",
        "Gold, Erfahrung und Hero Essence gehen in das gemeinsame Level, nicht in einzelne Helden.",
        f"{invest.STAND}. Die Ziele sind Faustregeln.",
    ]
    if any(h.ascension is None or h.ex is None for h, tier, _ in plan if tier in "SAB"):
        lines.append(
            'Für genaue Restkosten den Stand ergänzen, z. B. "Gunnar, Mythic+, EX5". '
            "Ohne Angabe rechne ich ab null."
        )
    return lines


def _missing(own: list[invest.Hero], known: dict[str, str], scanned: dict | None) -> list[str]:
    """Helden, die nicht in der Rangliste stehen: schwach oder vertippt."""
    missing = [h.name for h in own if key(h.name) not in known]
    seen = {key(h["name"]) for h in (scanned or {}).get("helden", [])}
    lines = []
    if weak := [n for n in missing if key(n) in seen]:
        lines += ["", "Nicht unter den besten 100, nichts Seltenes investieren: " + ", ".join(weak)]
    for name in (n for n in missing if key(n) not in seen):
        close = get_close_matches(key(name), known, n=1, cutoff=0.7)
        hint = f" Meint ihr {known[close[0]]}?" if close else " Schwächerer Held oder Tippfehler."
        lines.append(f"Nicht in der Liste: {name}.{hint}")
    return lines


def _moves(guide: dict, names: list[str]) -> list[str]:
    tiers, before = guide["helden"], guide.get("vorher") or {}
    moves = []
    for name in names:
        old, new = before.get(name, tiers[name]), tiers[name]
        if old != new:
            better = ORDER.index(new) < ORDER.index(old)
            moves.append(f"  {name}: {old} -> {new} ({'besser' if better else 'schlechter'})")
    return ["", "Zuletzt geändert:", *moves] if moves else []
