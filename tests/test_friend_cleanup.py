"""Inaktive Freunde löschen. Plätze und Texte aus den Bildern vom 30.12.2026, Namen erfunden."""

import pytest

from afkbot.errors import BotError
from afkbot.tasks import TASKS, friend_cleanup


@pytest.mark.parametrize(
    ("text", "days"),
    [("6h ago", 0), ("49m ago", 0), ("20d ago", 20), ("Online", None), ("2O d ago", None), ("20 ago", None)],
)
def test_days(text, days):
    assert friend_cleanup.days_ago(text) == days


class Social:
    PAGE = 4

    def __init__(self, game, friends):
        self.game, self.friends, self.menu, self.top = game, dict(friends), None, 0
        self.question, self.works = "Do you want to unfriend this player?", True
        game.add("friends", [])
        game.screens["friends"]["texts"] = self.texts
        plain = game.tap
        game.tap = lambda x, y: self.tap(x, y) if game.state == "friends" and not game.popup else plain(x, y)
        game.swipe = self.swipe

    def rows(self):
        return [(n, 500 + 230 * i) for i, n in enumerate(list(self.friends)[self.top : self.top + self.PAGE])]

    def swipe(self, *_a):
        self.top = max(0, min(self.top + 2, len(self.friends) - self.PAGE))

    def texts(self):
        out = [("Friends", 201, 65), ("Collection Progress 0/10", 334, 212), ("Send & Receive", 629, 1632)]
        for name, y in self.rows():
            out += [(f"{name}<H1>", 413, y), (self.friends[name], 980, y), ("124K", 352, y + 54)]
            if name == self.menu:
                out += [("Delete", 817, y + 165), ("Block", 812, y + 266)]
        return out

    def tap(self, x, y):
        for name, row in self.rows():
            if self.menu == name and abs(x - 815) < 100:
                assert abs(y - row - 266) > 50, "Block!"
                if abs(y - row - 165) < 30:
                    self.menu = None
                    self.game.ask(self.question, then=lambda n=name: self.works and self.friends.pop(n))
                    return
        self.menu = next((n for n, row in self.rows() if abs(x - 806) < 30 and abs(y - row - 80) < 30), None)


OLD = {
    "Anna": "2h ago",
    "Bert": "30d ago",
    "Carla": "13d ago",
    "Dora": "14d ago",
    "Emil": "Online",
    "Fritz": "99d ago",
}


def run(game, tmp_path, **settings):
    bot = game.bot(tmp_path, freunde={"loeschen": True, **settings})
    friend_cleanup.run(bot)
    return bot


def test_only_inactive_friends_are_deleted(game, tmp_path):
    social = Social(game, OLD)
    bot = run(game, tmp_path)
    assert list(social.friends) == ["Anna", "Carla", "Emil"]
    assert not any(name in note for name in OLD for note in bot.notes)


def test_daily_limit_and_friends_to_keep(game, tmp_path):
    social = Social(game, OLD)
    run(game, tmp_path, loeschen_pro_tag=1, behalten=["bert"])
    run(game, tmp_path, loeschen_pro_tag=1, behalten=["bert"])
    assert list(social.friends) == ["Anna", "Bert", "Carla", "Emil", "Fritz"]


def test_preview_and_defaults_delete_nothing(game, tmp_path):
    social = Social(game, OLD)
    bot = game.bot(tmp_path)
    TASKS["freunde_vorschau"][1](bot)
    assert bot.notes == ["5 Freunde gelesen, 3 davon seit mindestens 14 Tagen nicht da"]
    TASKS["freunde"][1](game.bot(tmp_path))
    assert len(social.friends) == 6 and game.confirmed == []


def test_other_question_is_declined(game, tmp_path):
    social = Social(game, OLD)
    social.question = "Do you want to block this player?"
    with pytest.raises(BotError, match="Rückfrage"):
        run(game, tmp_path)
    assert len(social.friends) == 6 and game.confirmed == []


def test_no_effect_is_an_error(game, tmp_path):
    Social(game, OLD).works = False
    with pytest.raises(BotError, match="noch in der Liste"):
        run(game, tmp_path)
    assert len(game.confirmed) == 1


def test_very_short_limit_is_ignored(game, tmp_path):
    social = Social(game, {"Anna": "3d ago", "Bert": "8d ago"})
    run(game, tmp_path, inaktiv_tage=0)
    assert list(social.friends) == ["Anna"]
