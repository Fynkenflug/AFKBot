"""Plätze in Dream Realm und Arena. Die Texte stammen aus dem echten Spiel (27. und 28.12.2026)."""

from datetime import datetime

import numpy as np
import pytest

from afkbot import ranks
from afkbot.vision import Line, Screen


def screen(*texts):
    lines = [Line(text, x, y) for text, x, y in texts]
    return Screen(np.zeros((1920, 1080, 3), np.uint8), lines)


EPIC = [("Skyclops", 162, 98), ("Epic", 107, 171), ("Results in 09:39:31", 298, 170), ("Rankings", 992, 227),
        ("Server Ranking", 160, 1466), ("Top 7.20%", 249, 1566), ("48.0% (4,368,741)", 338, 1655)]  # fmt: skip


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (EPIC, "Top 7.20% (Epic)"),
        ([("Common I Results in 12:30:22", 289, 169), ("Top 7. 20%", 249, 1566)], "Top 7.20% (Common I)"),
        ([("Not Ranked", 228, 1531), ("5%", 618, 1654)], "noch kein Platz"),
        ([("Battle", 632, 1774)], None),
    ],
)
def test_dream_realm_rank(texts, expected):
    assert ranks.dream_realm_rank(screen(*texts)) == expected


def test_arena_rank():
    won = [("Adept I", 292, 1276), ("1339/1450肉", 953, 1280), ("+35", 992, 1337), ("4650", 487, 1684)]
    assert ranks.arena_rank(screen(*won)) == "Adept I, 1339 von 1450 Punkten"
    assert ranks.arena_rank(screen(("Refresh: 6/6", 966, 1833), ("Tier Promotion", 547, 267))) is None


def test_compares_with_the_day_before(tmp_path):
    def remember(rank, *when):
        return ranks.remember(tmp_path, ranks.DREAM_REALM, rank, datetime(2026, 12, *when))

    assert remember("Top 8.40%", 27, 21) == "Platz Dream Realm: Top 8.40%"
    assert remember("Top 8.10%", 28, 0, 30) == "Platz Dream Realm: Top 8.10%"  # noch derselbe Spieltag
    assert remember("Top 13.61%", 28, 15) == "Platz Dream Realm: Top 13.61%, davor Top 8.10%"
    assert remember("Top 7.20%", 28, 16) == "Platz Dream Realm: Top 7.20%, davor Top 8.10%"
    assert ranks.lines(tmp_path) == ["Platz Dream Realm: Top 7.20%, davor Top 8.10% (Stand 28.12.)"]


@pytest.mark.parametrize("text", ["kaputt", "[]", '{"Arena": {}}'])
def test_broken_file_is_ignored(tmp_path, text):
    (tmp_path / ranks.FILE).write_text(text, encoding="utf-8")
    assert ranks.lines(tmp_path) == []
