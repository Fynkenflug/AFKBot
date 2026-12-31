"""Plan, wofür sich Diamanten lohnen. Ausgegeben werden sie nur in spend.py, und nur wenn ihr das einschaltet.

Hier steht, was auf der Liste ist und wie viel übrig bleiben muss.
Gilden-Shop: Dort kosten nach Bildern aus dem Spiel (24.12.2026) alle Waren unter "Daily" und die erste Reihe unter
"Monthly" Diamanten.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

GUIDE = "prydwen.gg (Mai 2025) und lootbar.com (Februar 2026)"
SAME_ICON = 0.87  # gemessen: echte Diamanten ab 0,92, alle anderen Zeichen bis 0,75
SIZES = range(24, 56, 2)  # so breit ist das Symbol oben (40) und am Preis (etwas kleiner)

# Das Innere des Diamanten, 20 x 18 Punkte, je Farbe eine Ziffer. Gemessen am 29.12.2026 an der Anzeige oben.
_ICON = (
    "bdebdecdebdebde7ce5ce9deadfbef9de7ce7ce9debdebdebcebcebdeadf"
    "cdeeeedefbdfadeade7de6ce9dedff9de4ce3ce7ceadebdecdeddecdebdf"
    "ccdeefeefeefdefadf7de9de9de7ce9de8de7de8deadecdedeeeeedddbbc"
    "cabeddedeeefdefcdfcefdefdef9cebdeeefeefdefdefdeeeeedddcbbcaa"
    "dbbedddcddcdddeedeeeeeeeeeeeefeeeeeeeeeeeeededcddcddcdcbbbaa"
    "eddedeededcddcddcddddedeeeefefededdedcdccdcbccbcdcdededbbbaa"
    "fdefdeededcddcddcddddeeefeffffededcddcddcdccddcdedeededcccaa"
    "edeedeedeecddcdedefffffffffffffffeeedcddcddcdedeedeedddcccbb"
    "dbcebcecdecdecdfefffffffffffffffffffeeedcddcceccdccdbbdbbdcc"
    "ebcdbcdbcebdecdecdecdecdecdecdecdecdecdebcdbcdcceccecdeddedd"
    "ecdebcebcecddacdabebcebceaceacebcebceacdabecdedeedeedeedeedd"
    "ecdecdecdededbcd9aebcebdebdebcebdebcdabdabddeedeededefddea9a"
    "babddeedeedeecdd9aeabebcebcebdebceabd9aebbddeddfddfddfbbc767"
    "877cbcecdeddedde9beabeaceaceaceabeabd9aeccededdeddfcbc878556"
    "556878dbbecdeddebceabeaceacdabeabeabeabecdedeedecbc989666556"
    "556656978dbceddecdeaceaceaceabeabd9aebcedeedddcc878556556556"
    "556556666a89ebceddebceacebceaceabe9beccedeecda99656556556556"
    "556556656667b9aeddecdeabebcebceaceabecdecdb9a767556556556556"
)
# Das Symbol in der Frage der Sanduhr ist anders gezeichnet, das obere kam dort nur auf 0,76. Gemessen am
# 31.12.2026: dieses kommt dort auf 0,97, Dragon Crystals und andere Währungen höchstens auf 0,46.
_QUESTION_ICON = (
    "cefbdfadfade9de8ce7ce9cecefdefade8ce6ce6ce8cebdecdecdecdecde"
    "defdefdefcefbdf8ce8ce9ceadeade9ce8ce7ce5be7cebdeddeddeddedde"
    "eefeefdefbdfadeadfcefcef9de5beadecdebdeadeadebddccdddeddedde"
    "edeededefdefdefeeeeeeeeedde9cecdedefeefeefeefeeeedefeeededcd"
    "dcddcdddeedeedeeeeeeeeeeeeedefdefdefeeeeeeeeeedeedddcddcddcd"
    "dcddcddcddcddcdddeedeedeeeeeefedeededdeddddcddcdcbccccdcdedd"
    "edddcddcddcddcddddddeeeefefeefddedcddcddcddcdcbccbcdcdedeede"
    "ededcddcddcddcdddeeeefefffffffeeeddddcddcddcddcddcdedeedeedd"
    "edeecddcddcddddeeefffffffffffffffeeeededcddcddcdeddedeedeedd"
    "edeecdecdedefffffffffffffffffffffffffffedeecdecceddeddeccdbb"
    "dbcecdecdfdefeefeffeffefeeeeeeffffeffeeeeeecddbcdbcdbcdbcdbc"
    "dbcebcecdebdecdecdecdecddcddcdecdecdecdecddbcdbcdcceccecdecd"
    "ebcecdecdd9bdabebcebcebcdbcdbcdbcdbcdbcdacdabecdedeedeedeede"
    "ecdedeecdc9ad9bebcebdebdebcebcebcebcdbcdabdabeddedeedeedeede"
    "eddedeecddabd9aeacebdebdebdebdecdebcdabd9bdabddedefdefdefdef"
    "eddeddeddecdd9beabeaceacebcebdebceabd9ad9aebcdeedefcefcefdef"
    "eddeddeddecddabeaceaceaceaceaceabeabd9aeabecdeeeddedefdefdde"
    "ecdeddeddecdeabeabeaceaceabeabeabeabd9aeabecdedeededdeddeede"
)


def _decode(icon: str) -> np.ndarray:
    return (np.array([int(c, 16) for c in icon], np.uint8) * 16 + 8).reshape(18, 20, 3)


ICON, QUESTION_ICON = _decode(_ICON), _decode(_QUESTION_ICON)


@dataclass(frozen=True)
class Wish:
    shop: str
    name: str
    limit: int | None  # teurer nie. None: Der Preis ist noch nicht aus dem Spiel bekannt.


# Wichtigstes zuerst
WISHES = (
    Wish("Guild Store", "Invite Letter", 210),
    Wish("Guild Store", "Epic Invite Letter", None),
    Wish("Guild Store", "Stellar Crystal", None),
)


@dataclass(frozen=True)
class Offer:
    wish: Wish
    price: int
    left: int


def is_diamond(area: np.ndarray, symbol: np.ndarray = ICON) -> bool:
    """Ob in diesem Ausschnitt das Symbol der Diamanten zu sehen ist."""
    best = 0.0
    for width in SIZES:
        icon = cv2.resize(symbol, (width, round(width * 0.9)), interpolation=cv2.INTER_CUBIC)
        if icon.shape[0] <= area.shape[0] and icon.shape[1] <= area.shape[1]:
            best = max(best, float(cv2.matchTemplate(area, icon, cv2.TM_CCOEFF_NORMED).max()))
    return best >= SAME_ICON


def plan(offers: list[Offer], stock: int, reserve: int, per_day: int) -> list[str]:
    """Was der Bot mit diesen Diamanten kaufen würde, je Zeile eine Meldung."""
    parts, unknown, dear = [], [], []
    rest, budget = stock, per_day
    for offer in sorted(offers, key=lambda o: (WISHES.index(o.wish), o.price)):
        text = f"{offer.wish.name} für {offer.price} (noch {offer.left})"
        if offer.wish.limit is None:
            unknown.append(text)
            continue
        if offer.price > offer.wish.limit:
            dear.append(f"{text}, höchstens {offer.wish.limit}")
            continue
        amount = min(offer.left, max(0, min(rest - reserve, budget)) // offer.price) if offer.price else 0
        if amount:
            parts.append(f"{amount}x {offer.wish.name} für {amount * offer.price}")
            rest -= amount * offer.price
            budget -= amount * offer.price
    lines = [f"Diamanten: Vorschlag nach {GUIDE}, hier wird nichts ausgegeben"]
    lines.append(
        "Diamanten: " + ("würde kaufen: " + ", ".join(parts) if parts else "würde jetzt nichts kaufen")
    )
    lines[-1] += f", {stock} -> {rest}, Reserve {reserve}, höchstens {per_day} am Tag"
    if unknown:
        lines.append("Diamanten, Preis erst noch prüfen: " + "; ".join(unknown))
    if dear:
        lines.append("Diamanten, zu teuer: " + "; ".join(dear))
    return lines
