"""Freundesanfragen, Texte und Plätze aus den Bildern vom 29.12.2026."""

import cv2
import pytest

from afkbot.tasks import TASKS
from afkbot.tasks import friend_requests as requests


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("9316", 9316),
        ("9,316", 9316),
        ("124K", 124_000),
        ("1.2M", 1_200_000),
        ("Lvl. 3", None),
        ("1/200", None),
    ],
)
def test_number(text, value):
    assert requests.number(text) == value


class Social:
    def __init__(self, game, powers, own="9707", friends=True, moves_on=False):
        self.game, self.powers, self.index, self.left, self.asked = game, powers, 0, 3, []
        self.moves_on = moves_on
        game.screens["overview"]["texts"] += [(own, 75, 173)]
        rest = [("Send & Receive", 629, 1632)] if friends else [("Add new friends now!", 903, 1498)]
        plus = requests.PLUS if friends else requests.PLUS_EMPTY
        game.add(
            "friends", [("Friends", 201, 65), ("Collection Progress 0/10", 334, 212), *rest], {plus: "add"}
        )
        game.add("add", [], {(747, 1448): self.ask, (324, 1450): self.other,
                             (870, 436): lambda: pytest.fail("Blocklist!")})  # fmt: skip
        game.screens["add"]["texts"] = lambda: [
            ("Add Friends", 212, 436), ("Friend Requests", 540, 440), ("Blocklist", 870, 436),
            ("R1/200", 128, 705), (self.powers[self.index], 538, 1209),
            (f"C Suggested {self.left}/3", 324, 1450), ("Friend", 747, 1448)]  # fmt: skip

    def ask(self):
        self.asked.append(self.powers[self.index])
        if self.moves_on:
            self.index += 1

    def other(self):
        assert self.left > 0, "Kein Vorschlag mehr frei!"
        self.left -= 1
        self.index += 1


def run(game, tmp_path, **settings):
    bot = game.bot(tmp_path, freunde={"anfragen": True, "anfragen_pro_tag": 3, **settings})
    TASKS["freunde"][1](bot)
    return bot


@pytest.mark.parametrize("friends", [True, False])
def test_only_stronger_players_are_asked(game, tmp_path, friends):
    social = Social(game, ["9316", "124K", "500", "10K"], friends=friends)
    bot = run(game, tmp_path)
    assert social.asked == ["124K", "10K"]
    assert "2 Freundesanfragen an stärkere Spieler geschickt" in bot.notes


def test_daily_limit_holds_over_several_runs(game, tmp_path):
    social = Social(game, ["20K", "21K", "22K", "23K", "24K"], moves_on=True)
    run(game, tmp_path, anfragen_pro_tag=2)
    run(game, tmp_path, anfragen_pro_tag=2)
    assert social.asked == ["20K", "21K"]


def test_nothing_is_sent_when_off_or_unclear(game, tmp_path):
    social = Social(game, ["124K"], own="NightKing")
    run(game, tmp_path)
    assert social.asked == []
    game.screens["overview"]["texts"][-1] = ("9707", 75, 173)
    run(game, tmp_path, anfragen=False)
    (tmp_path / requests.FILE).write_text("kaputt")
    run(game, tmp_path)
    assert social.asked == []


def test_question_is_declined(game, tmp_path):
    social = Social(game, ["124K", "125K"])
    game.screens["add"]["actions"][(747, 1448)] = lambda: game.ask("Spend 10 Diamonds?", icon=True)
    run(game, tmp_path)
    assert game.confirmed == []
    assert social.asked == []


class Inbox:
    """Reiter "Friend Requests" wie auf dem Bild vom 30.12.2026, je Anfrage die Kampfkraft."""

    def __init__(self, game, powers, own="25K", works=True):
        Social(game, ["1"], own=own)
        self.game, self.powers, self.accepted, self.works = game, list(powers), [], works
        game.screens["add"]["actions"] = {(540, 440): "inbox"}
        never = lambda: pytest.fail("Alle auf einmal!")  # noqa: E731
        game.add("inbox", [], {(415, 1796): never, (844, 1792): never})
        game.screens["inbox"]["texts"] = lambda: [
            ("Add Friends", 216, 438), ("Friend Requests", 538, 438), ("Ignore All", 415, 1796),
            ("Agree to All", 844, 1792),
            *((p, 352, 766 + 238 * i) for i, p in enumerate(self.powers)),
            *(("999999", 360, 817 + 238 * i) for i in range(len(self.powers))),
        ]  # fmt: skip
        plain, tap = game.screenshot, game.tap
        game.screenshot = lambda: self.paint(plain())
        game.tap = lambda x, y: (self.check(x, y), tap(x, y))

    def paint(self, image):
        if self.game.state == "inbox" and not self.game.popup:
            for i in range(len(self.powers)):
                cv2.circle(image, (942, 768 + 238 * i), 46, (90, 160, 100), -1)
        return image

    def check(self, x, y):
        row = round((y - 768) / 238)
        if self.game.state == "inbox" and abs(x - 942) < 46 and row < len(self.powers) and self.works:
            self.accepted.append(self.powers.pop(row))


def receive(game, tmp_path, **settings):
    bot = game.bot(tmp_path, freunde=settings)
    TASKS["freunde"][1](bot)
    return bot


def test_only_requests_of_stronger_players_are_accepted(game, tmp_path):
    inbox = Inbox(game, ["15K", "32K", "20K", "1811K"])
    bot = receive(game, tmp_path)
    assert inbox.accepted == ["32K", "1811K"]
    assert inbox.powers == ["15K", "20K"]
    assert "2 Freundesanfragen von stärkeren Spielern angenommen" in bot.notes


@pytest.mark.parametrize(("own", "settings"), [("Name", {}), ("25K", {"annehmen": False})])
def test_nothing_is_accepted_when_off_or_unclear(game, tmp_path, own, settings):
    inbox = Inbox(game, ["32K"], own=own)
    receive(game, tmp_path, **settings)
    assert inbox.accepted == []


def test_stops_when_accepting_does_nothing(game, tmp_path):
    Inbox(game, ["32K"], works=False)
    bot = receive(game, tmp_path)
    assert len([t for t in game.taps if t[0] == "inbox"]) == 1
    assert not any("angenommen" in note for note in bot.notes)
