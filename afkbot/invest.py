"""Rechnet aus, wie viel sich bei einem Helden lohnt und was es noch kostet.

Kosten der Aufstiege: prydwen.gg/afk-journey/guides/beginner-guide
Kosten der exklusiven Ausrüstung (EX): prydwen.gg/afk-journey/guides/exclusive-weapon-priority
Nötiger Aufstieg je EX-Stufe: gacha.gg
Reihenfolge: nach dem Exclusive Equipment Guide von Yaphalla (13.06.2026)
Diese Zahlen stehen fest im Code. Nur die Einstufung der Helden wird täglich geladen.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

STAND = "Kosten geprüft am 22.12.2026, Reihenfolge nach Yaphalla vom 13.06.2026"

ASCENSIONS = (
    "Elite", "Elite+", "Epic", "Epic+", "Legendary", "Legendary+", "Mythic", "Mythic+",
    "Supreme", "Supreme+", "Paragon 1", "Paragon 2", "Paragon 3", "Paragon 4",
)  # fmt: skip

# Kosten, um die jeweilige Stufe zu erreichen: (Kopien, Eicheln)
ASCENSION_COST = {
    "A-Level": {
        "Elite+": (1, 0), "Epic": (3, 0), "Epic+": (4, 0), "Legendary": (5, 0), "Legendary+": (8, 0),
        "Mythic": (10, 0), "Mythic+": (12, 0), "Supreme": (0, 200), "Supreme+": (20, 0),
    },
    "S-Level": {
        "Epic+": (1, 0), "Legendary": (0, 50), "Legendary+": (2, 0), "Mythic": (0, 100),
        "Mythic+": (2, 0), "Supreme": (0, 200), "Supreme+": (2, 0),
    },
    "Celestial/Hypogean": {
        "Epic+": (1, 0), "Legendary": (1, 0), "Legendary+": (1, 0), "Mythic": (2, 0),
        "Mythic+": (2, 0), "Supreme": (2, 0), "Supreme+": (4, 0),
    },
}  # fmt: skip

# EX-Stufe: (Material, Menge ab der vorigen Stufe, nötiger Aufstieg)
EX_COST = {
    5: ("Tidal Essence", 150, "Mythic+"),
    10: ("Temporal Essence", 75, "Mythic+"),
    15: ("Temporal Essence", 200, "Supreme"),
    20: ("Twilight Essence", 125, "Supreme+"),
    25: ("Twilight Essence", 500, "Supreme+"),
}
RARE = ("Celestial", "Hypogean", "Dimensional")


@dataclass(frozen=True)
class Hero:
    """Ein eigener Held. ascension und ex sind None, wenn sie nicht angegeben wurden."""

    name: str
    ascension: str | None = None
    ex: int | None = None


def parse_entry(text: str) -> Hero:
    """Liest "Gunnar", "Gunnar, Mythic+" oder "Gunnar, Mythic+, EX5"."""
    name, *rest = (part.strip() for part in text.split(","))
    ascension = ex = None
    for part in rest:
        if match := re.fullmatch(r"(?:ex)?\s*\+?\s*(\d{1,2})", part, re.I):
            ex = int(match[1])
            if ex > 29:
                raise ValueError(f"guide.helden: EX+{ex} gibt es nicht ({text!r})")
            continue
        key = re.sub(r"\s+", "", part.lower())
        found = [a for a in ASCENSIONS if a.lower().replace(" ", "") == key]
        if not found:
            raise ValueError(
                f"guide.helden: {part!r} in {text!r} verstehe ich nicht. "
                'Beispiel: "Gunnar, Mythic+, EX5"'
            )
        ascension = found[0]
    if not name:
        raise ValueError(f"guide.helden: Der Name fehlt in {text!r}")
    return Hero(name, ascension, ex)


def is_core(tier: str, kind: str) -> bool:
    """Lohnt sich voll: S und A, dazu seltene Fraktionen ab B."""
    return tier in "SA" or (tier == "B" and any(r in kind for r in RARE))


def targets(tier: str, kind: str) -> tuple[str | None, int, int]:
    """(Ziel-Aufstieg, sinnvolles EX-Ziel, EX-Ziel für später)."""
    if is_core(tier, kind):
        return "Supreme+", 15, 25
    if tier == "B":
        return "Mythic+", 10, 10
    if tier == "C":
        return None, 0, 10
    return None, 0, 0


def cost_group(kind: str) -> str | None:
    if "Celestial" in kind or "Hypogean" in kind:
        return "Celestial/Hypogean"
    return next((g for g in ("A-Level", "S-Level") if g in kind), None)


def start_ascension(group: str) -> str:
    return "Elite" if group == "A-Level" else "Epic"


def ascension_cost(group: str, current: str | None, goal: str) -> tuple[int, int]:
    current = current or start_ascension(group)
    a, b = ASCENSIONS.index(current), ASCENSIONS.index(goal)
    steps = [ASCENSION_COST[group].get(s, (0, 0)) for s in ASCENSIONS[a + 1 : b + 1]]
    return sum(s[0] for s in steps), sum(s[1] for s in steps)


def ex_cost(current: int, goal: int) -> Counter:
    """Materialkosten. Angefangene Fünferstufen werden anteilig gerechnet."""
    total: Counter = Counter()
    for step, (material, amount, _) in EX_COST.items():
        done = min(max(current - (step - 5), 0), 5)
        if step <= goal and done < 5:
            total[material] += amount * (5 - done) // 5
    return total


def _reached(hero: Hero, needed: str) -> bool:
    return hero.ascension is not None and ASCENSIONS.index(hero.ascension) >= ASCENSIONS.index(needed)


def _materials(cost: Counter) -> str:
    return ", ".join(f"{n} {name}" for name, n in cost.items())


def describe(hero: Hero, tier: str, kind: str) -> list[str]:
    """Textzeilen mit Ziel und restlichen Kosten für einen Helden."""
    ascension, ex, later = targets(tier, kind)
    state = f"{hero.ascension or 'Aufstieg unbekannt'}, EX+{hero.ex or 0}"
    lines = [f"  {tier}  {hero.name}" + (f" ({kind})" if kind else "") + f", jetzt: {state}"]
    if ascension is None:
        text = "nur bis EX+10, falls ihr ihn oft nutzt" if later else "nichts Seltenes investieren"
        return [*lines, f"       Empfehlung: {text}"]
    lines.append(f"       Ziel: {ascension} und EX+{ex}" + (f", später EX+{later}" if later > ex else ""))
    group = cost_group(kind)
    if group is None:
        lines.append("       Aufstieg: Kosten unbekannt")
    elif not _reached(hero, ascension):
        copies, acorns = ascension_cost(group, hero.ascension, ascension)
        parts = [f"{copies} weitere Kopien" if copies != 1 else "1 weitere Kopie"] if copies else []
        parts += [f"{acorns} Eicheln"] if acorns else []
        lines.append("       Aufstieg: noch " + ", ".join(parts))
    if cost := ex_cost(hero.ex or 0, ex):
        lines.append(f"       Bis EX+{ex}: noch {_materials(cost)}")
    if later > ex and (cost := ex_cost(max(hero.ex or 0, ex), later)):
        lines.append(f"       Danach bis EX+{later}: {_materials(cost)}")
    return lines


def next_steps(heroes: list[tuple[Hero, str, str]], limit: int = 8) -> list[str]:
    """Reihenfolge für EX-Material: breit auf +10, dann die Wichtigen auf +15, +20, +25."""
    steps = []
    for rank, (hero, tier, kind) in enumerate(heroes):
        level = hero.ex or 0
        for goal in (10, 15, 20, 25):
            if is_core(tier, kind):
                phase = {10: 1, 15: 3, 20: 5, 25: 6}[goal]
            elif goal == 10 and tier in "BC":
                phase = 2 if tier == "B" else 4
            else:
                continue
            if level >= goal:
                continue
            needed = EX_COST[goal][2]
            block = "" if _reached(hero, needed) else f" (braucht {needed})"
            text = f"{hero.name} auf EX+{goal}{block}: {_materials(ex_cost(level, goal))}"
            # Was schon jetzt möglich ist, kommt innerhalb der Phase zuerst.
            steps.append((phase, bool(block), rank, text))
            level = goal
    return [f"  {i}. {text}" for i, (*_, text) in enumerate(sorted(steps)[:limit], 1)]
