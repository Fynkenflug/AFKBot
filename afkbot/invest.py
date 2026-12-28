"""Rechnet aus, wie viel sich bei einem Helden lohnt und was es noch kostet.

Kosten der Aufstiege: prydwen.gg/afk-journey/guides/beginner-guide
Kosten der exklusiven Ausrüstung (EX): prydwen.gg/afk-journey/guides/exclusive-weapon-priority
Nötiger Aufstieg je EX-Stufe: gacha.gg
Reihenfolge: nach dem Exclusive Equipment Guide von Yaphalla (13.06.2026)
Paragon: prydwen.gg/afk-journey/guides/ascension-info
Aufbau des ersten Teams: stanshop.co/blog/afk-journey-tier-list
Die Einteilung in drei Phasen und die Ziele je Phase sind daraus abgeleitet.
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
        "Paragon 1": (45, 0), "Paragon 2": (45, 0), "Paragon 3": (68, 0), "Paragon 4": (68, 0),
    },
    "S-Level": {
        "Epic+": (1, 0), "Legendary": (0, 50), "Legendary+": (2, 0), "Mythic": (0, 100),
        "Mythic+": (2, 0), "Supreme": (0, 200), "Supreme+": (2, 0),
        "Paragon 1": (6, 0), "Paragon 2": (6, 0), "Paragon 3": (9, 0), "Paragon 4": (9, 0),
    },
    "Celestial/Hypogean": {
        "Epic+": (1, 0), "Legendary": (1, 0), "Legendary+": (1, 0), "Mythic": (2, 0),
        "Mythic+": (2, 0), "Supreme": (2, 0), "Supreme+": (4, 0),
        "Paragon 1": (4, 0), "Paragon 2": (4, 0), "Paragon 3": (6, 0), "Paragon 4": (6, 0),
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

PHASES = {"frueh": "Early Game", "mittel": "Mid Game", "spaet": "Late Game"}
TEAM_SIZE = 5
# So viele Helden braucht es auf der Stufe davor, um Paragon 1 bis 4 freizuschalten.
PARAGON_NEEDS = (
    ("Paragon 1", 25, "Supreme+"),
    ("Paragon 2", 20, "Paragon 1"),
    ("Paragon 3", 15, "Paragon 2"),
    ("Paragon 4", 15, "Paragon 3"),
)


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
                f'guide.helden: {part!r} in {text!r} verstehe ich nicht. Beispiel: "Gunnar, Mythic+, EX5"'
            )
        ascension = found[0]
    if not name:
        raise ValueError(f"guide.helden: Der Name fehlt in {text!r}")
    return Hero(name, ascension, ex)


def is_core(tier: str, kind: str) -> bool:
    """Lohnt sich voll: S und A, dazu seltene Fraktionen ab B."""
    return tier in "SA" or (tier == "B" and any(r in kind for r in RARE))


Entry = tuple[Hero, str, str]  # Held, Stufe der Rangliste, Seltenheit mit Fraktion und Klasse


@dataclass(frozen=True)
class Phase:
    """Spielphase mit allem, was die Empfehlungen davon brauchen."""

    key: str
    reason: str
    team: tuple[str, ...] = ()  # nur im Early Game: die Helden, auf die es ankommt
    supreme: int = 0
    paragon: str | None = None  # höchste freigeschaltete Paragon-Stufe
    goals: tuple[str, ...] = ()  # Zielhelden, sie kommen immer zuerst
    also: tuple[str, ...] = ()  # nur im Early Game: dürfen danach auch aufsteigen


def _count(heroes: list[Hero], rank: str) -> int:
    return sum(_reached(h, rank) for h in heroes)


def focus_team(entries: list[Entry], goals: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Fünf Helden fürs erste Team: Zielhelden, Tank, Unterstützer, dann die besten übrigen."""
    usable = [(h.name, kind) for h, tier, kind in entries if tier in "SAB"]
    kinds = dict(usable)
    team = [name for name in goals if name in kinds][:TEAM_SIZE]
    for role in ("Tank", "Support"):
        if any(kinds[name].endswith(role) for name in team):
            continue
        if best := next((name for name, kind in usable if kind.endswith(role)), None):
            team.append(best)
    team += [name for name, _ in usable if name not in team]
    return tuple(team[:TEAM_SIZE])


def find_phase(
    entries: list[Entry], everyone: list[Hero], wanted: str = "auto", goals: tuple[str, ...] = ()
) -> Phase:
    supreme = _count(everyone, "Supreme+")
    paragon = None
    for tier, needed, before in PARAGON_NEEDS:
        if _count(everyone, before) < needed:
            break
        paragon = tier
    if wanted != "auto":
        key, reason = wanted, "in den Einstellungen festgelegt"
    elif not any(h.ascension for h in everyone):
        key, reason = "mittel", "angenommen, weil kein Aufstieg bekannt ist"
    else:
        # 25x Supreme+ schaltet Paragon frei. Die Grenze 5 steht für ein volles Team.
        key = "frueh" if supreme < TEAM_SIZE else "mittel" if supreme < 25 else "spaet"
        reason = f"{supreme} {'Held' if supreme == 1 else 'Helden'} auf Supreme+"
    team = focus_team(entries, goals) if key == "frueh" else ()
    also = tuple(n for n in focus_team(entries) if n not in team) if key == "frueh" else ()
    return Phase(key, reason, team, supreme, paragon, goals, also)


def advice(phase: Phase) -> list[str]:
    """Kurze Strategie für die Phase."""
    head = f"Spielphase: {PHASES[phase.key]} ({phase.reason})"
    if phase.key == "frueh":
        return [
            head,
            "  Alles in ein einziges Team stecken: " + ", ".join(phase.team),
            "  Erst alle davon auf Mythic+, dann nacheinander auf Supreme+.",
            "  Helden der Fraktionen Celestial und Hypogean einzeln fertig machen, sie brauchen viele Kopien.",
            "  Twilight Essence sparen. Nächstes Ziel: Level 240, dann öffnen sich die Saison-Inhalte.",
        ]
    if phase.key == "mittel":
        return [
            head,
            f"  Jetzt in die Breite: noch {max(25 - phase.supreme, 0)} Helden auf Supreme+ bis zu Paragon.",
            "  Jeder Held auf Supreme+ hebt außerdem die Levelgrenze um 5.",
            "  Temporal Essence erst auf viele +10 verteilen, dann die wichtigsten auf +15.",
        ]
    unlocked = (
        f"{phase.paragon} ist freigeschaltet" if phase.paragon else "Paragon ist noch nicht freigeschaltet"
    )
    return [
        head,
        f"  {unlocked}. Paragon nur für Helden der Stufen S und A.",
        "  Paragon bringt nur etwa 2,5 bis 3 % Grundwerte je Stufe und PvP-Werte, keine neuen Fähigkeiten.",
        "  Deshalb Kopien zuerst für alle S und A bis Supreme+ nutzen. Essenzen für S und A bis EX+25.",
    ]


def _next_paragon(hero: Hero, phase: Phase) -> str | None:
    if phase.paragon is None or not _reached(hero, "Supreme+"):
        return None
    index = ASCENSIONS.index(hero.ascension) + 1
    return ASCENSIONS[index] if index <= ASCENSIONS.index(phase.paragon) else None


def targets(hero: Hero, tier: str, kind: str, phase: Phase) -> tuple[str | None, int, int]:
    """(Ziel-Aufstieg, sinnvolles EX-Ziel, EX-Ziel für später)."""
    if phase.key == "frueh":
        if hero.name not in phase.team + phase.also:
            return None, 0, 0
        return ("Supreme+" if _reached(hero, "Mythic+") else "Mythic+"), 10, 15
    late = phase.key == "spaet"
    if is_core(tier, kind):
        paragon = _next_paragon(hero, phase) if late and tier in "SA" else None
        return paragon or "Supreme+", 25 if late else 15, 25
    if tier == "B":
        # Ab Mythic+ weiter bis Supreme+: Das zählt für die 25 bis Paragon.
        goal = "Supreme+" if late or _reached(hero, "Mythic+") else "Mythic+"
        return goal, 10, 15 if late else 10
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


def _copies(copies: int, acorns: int) -> str:
    parts = [f"{copies} weitere Kopien" if copies != 1 else "1 weitere Kopie"] if copies else []
    parts += [f"{acorns} Eicheln"] if acorns else []
    return ", ".join(parts)


def describe(hero: Hero, tier: str, kind: str, phase: Phase) -> list[str]:
    """Textzeilen mit Ziel und restlichen Kosten für einen Helden."""
    ascension, ex, later = targets(hero, tier, kind, phase)
    state = f"{hero.ascension or 'Aufstieg unbekannt'}, EX+{hero.ex or 0}"
    lines = [f"  {tier}  {hero.name}" + (f" ({kind})" if kind else "") + f", jetzt: {state}"]
    if ascension is None:
        if phase.key == "frueh" and tier in "SAB":
            text = "noch warten, erst das Team oben fertig machen"
        elif later:
            text = f"nur bis EX+{later}, falls ihr ihn oft nutzt"
        else:
            text = "nichts Seltenes investieren"
        return [*lines, f"       Empfehlung: {text}"]
    lines.append(f"       Ziel: {ascension} und EX+{ex}" + (f", später EX+{later}" if later > ex else ""))
    group = cost_group(kind)
    if group is None:
        lines.append("       Aufstieg: Kosten unbekannt")
    elif not _reached(hero, ascension):
        lines.append("       Aufstieg: noch " + _copies(*ascension_cost(group, hero.ascension, ascension)))
    if cost := ex_cost(hero.ex or 0, ex):
        lines.append(f"       Bis EX+{ex}: noch {_materials(cost)}")
    if later > ex and (cost := ex_cost(max(hero.ex or 0, ex), later)):
        lines.append(f"       Danach bis EX+{later}: {_materials(cost)}")
    return lines


def _ex_stage(hero: Hero, tier: str, kind: str, goal: int, phase: Phase) -> int | None:
    """Rang einer EX-Stufe in der Gesamtreihenfolge. Klein kommt zuerst."""
    if phase.key == "frueh":
        return {10: 1, 15: 3}.get(goal) if hero.name in phase.team else None
    if is_core(tier, kind):
        return {10: 1, 15: 3, 20: 5, 25: 6}[goal]
    if tier == "B":
        return {10: 2, 15: 7}.get(goal) if phase.key == "spaet" else {10: 2}.get(goal)
    return 4 if tier == "C" and goal == 10 else None


def next_steps(entries: list[Entry], phase: Phase, limit: int = 8) -> list[str]:
    """Reihenfolge für EX-Material: breit auf +10, dann die Wichtigen auf +15, +20, +25."""
    steps = []
    for rank, (hero, tier, kind) in enumerate(entries):
        level = hero.ex or 0
        place = phase.team.index(hero.name) if hero.name in phase.team else rank
        for goal in (10, 15, 20, 25):
            stage = _ex_stage(hero, tier, kind, goal, phase)
            if stage is None or level >= goal:
                continue
            needed = EX_COST[goal][2]
            block = "" if _reached(hero, needed) else f" (braucht {needed})"
            text = f"{hero.name} auf EX+{goal}{block}: {_materials(ex_cost(level, goal))}"
            # Was schon jetzt möglich ist, kommt innerhalb der Stufe zuerst.
            steps.append((stage, bool(block), place, text))
            level = goal
    return [f"  {i}. {text}" for i, (*_, text) in enumerate(sorted(steps)[:limit], 1)]


@dataclass(frozen=True)
class Step:
    """Ein geplanter Aufstieg. Die Kosten gelten für die nächste Stufe, nicht für das ganze Ziel."""

    hero: Hero
    goal: str
    next_tier: str
    copies: int
    acorns: int
    text: str

    def cost_text(self) -> str:
        return _copies(self.copies, self.acorns)


def plan_ascensions(entries: list[Entry], phase: Phase) -> list[Step]:
    """Alle sinnvollen Aufstiege, der wichtigste zuerst."""
    steps = []
    for rank, (hero, tier, kind) in enumerate(entries):
        group = cost_group(kind)
        if hero.ascension is None or group is None:
            continue
        core = is_core(tier, kind)
        if phase.key == "frueh":
            early = phase.team + phase.also
            if hero.name not in early or _reached(hero, "Supreme+"):
                continue
            done = _reached(hero, "Mythic+")
            goal = "Supreme+" if done else "Mythic+"
            order = (done, early.index(hero.name), 0)
        elif not _reached(hero, "Supreme+"):
            if not (core or tier == "B"):
                continue
            goal = targets(hero, tier, kind, phase)[0]
            left = ascension_cost(group, hero.ascension, "Supreme+")[0]
            share = left / ascension_cost(group, None, "Supreme+")[0]
            # Fast fertige zuerst: Jeder Supreme+ zählt für die Grenze von 25.
            order = (0 if core else 1, share, rank)
        elif phase.key == "spaet" and tier in "SA" and (goal := _next_paragon(hero, phase)):
            order = (2, rank, 0)
        else:
            continue
        next_tier = ASCENSIONS[ASCENSIONS.index(hero.ascension) + 1]
        text = f"{hero.name} auf {goal}: {_copies(*ascension_cost(group, hero.ascension, goal))}"
        cost = ascension_cost(group, hero.ascension, next_tier)
        steps.append(((hero.name not in phase.goals, *order), Step(hero, goal, next_tier, *cost, text)))
    return [step for _, step in sorted(steps, key=lambda s: (s[0], s[1].text))]


def next_ascensions(entries: list[Entry], phase: Phase, limit: int = 5) -> list[str]:
    """Die nächsten Aufstiege als Textzeilen."""
    return [f"  {i}. {step.text}" for i, step in enumerate(plan_ascensions(entries, phase)[:limit], 1)]
