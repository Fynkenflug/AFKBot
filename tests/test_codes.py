"""Promo-Codes suchen und einlösen. Aufbau der Seiten und des Spiels vom 30.12.2026."""

import json

import pytest

from afkbot.errors import BotError
from afkbot.guide import promo
from afkbot.guide.web import GuideError
from afkbot.tasks import codes, graphics

LDSHOP = """
<h1>*NEW CODE* AFK Journey Codes December 2026</h1><ul><li><strong>Home</strong></li></ul>
<h2></h2><h2>AFK Journey Active Codes December 2026</h2><p>Updated on December 29, 2026.</p>
<ul><li><p><strong>CHRISTMAS2026</strong> — 10 Invite Letters; expires January 25</p></li>
<li><strong>TWO WORDS</strong> — nichts</li><li>Launch the game.</li></ul>
<h2><strong>How to Redeem AFK Journey Codes</strong></h2><ul><li><strong>Diamonds</strong> — currency</li></ul>
<h2><strong>Expired AFK Journey Codes</strong></h2><ul><li>4iYTsNbdXC</li><li>AFKJ10</li></ul>
<p>copy the exclusive code <strong>LDSHOP5FF</strong></p>
"""
BEEBOM = """
<h2>All New AFK Journey Codes</h2><ul>
<li><strong>AFKJ10</strong>: 10 Tickets <button>Copy</button></li>
<li><strong>AFKJ2YRS2026</strong>: Free Rewards (<strong><mark>NEW</mark></strong>)</li></ul>
<h3><strong>Expired</strong> AFK Journey Codes</h3><ul><li>AFKJSeptember</li></ul>
"""
MMO = """<h2><strong>LIST OF ALL ACTIVE REDEEM CODES</strong></h2><ul><li><strong>christmas2026</strong></li>
<li><strong>4IYTSNBDXC</strong> – 1k Diamonds</li></ul>"""


def pages(*texts):
    return dict(zip(promo.SITES, texts, strict=True)).__getitem__


def test_only_active_codes_are_found():
    assert promo.parse(LDSHOP) == (["CHRISTMAS2026"], ["4iYTsNbdXC", "AFKJ10"])
    # Was eine Seite für abgelaufen hält, kommt zuletzt. Klein und groß stimmt wie bei der genaueren Seite.
    assert promo.find(pages(LDSHOP, BEEBOM, MMO)) == ["CHRISTMAS2026", "AFKJ2YRS2026", "AFKJ10", "4iYTsNbdXC"]


def test_one_missing_page_is_fine_but_not_all():
    def broken(url):
        if url == promo.SITES[1] or broken.all:
            raise GuideError("weg")
        return pages(LDSHOP, "", "")(url)

    broken.all = False
    assert promo.find(broken) == ["CHRISTMAS2026"]
    broken.all = True
    with pytest.raises(GuideError):
        promo.find(broken)


class Redeem:
    """answers: Code -> Meldung, "" heißt Belohnung."""

    def __init__(self, game, answers, keyboard=True):
        self.game, self.answers, self.keyboard = game, answers, keyboard
        self.typed, self.open, self.used, self.message = "", False, [], ""
        self.misread = lambda text: text
        game.screens["overview"]["actions"][graphics.AVATAR] = "profile"
        game.add("profile", [("Settings", 1004, 707), ("Namecard", 1004, 838)], {(1004, 659): "settings"})
        tabs = [("Settings", 184, 268), ("Graphics", 421, 268), ("Battle", 659, 265), ("Others", 896, 262)]
        game.add("settings", tabs, {(896, 262): "others"})
        game.add("others", [*tabs, ("Account", 302, 517), ("Character Switch", 785, 516), ("Support", 222, 824),
                            ("Redeem Code", 867, 821), ("Farlight Pass", 808, 957)],
                 {(867, 821): self.show, **{p: lambda: pytest.fail("Falscher Knopf!")
                  for p in ((302, 517), (785, 516), (222, 824), (808, 957))}})  # fmt: skip
        game.add("field", [], {(546, 952): lambda: setattr(self, "open", True),
                               (998, 1868): lambda: setattr(self, "open", False),
                               (870, 1257): self.confirm, (640, 1257): "others"})  # fmt: skip
        game.screens["field"]["texts"] = self.texts
        game.add("won", [("Rewards Obtained", 529, 524), ("Tap to close", 540, 1812)], {(540, 1812): "field"})
        plain = game.screenshot
        game.screenshot = lambda: self.paint(plain())
        game.type_text = self.type

    def show(self):
        self.typed, self.message, self.open, self.game.state = "", "", self.keyboard, "field"

    def type(self, text):
        assert self.open and self.game.state == "field"
        self.typed = text

    def texts(self):
        shown = self.misread(self.typed) or "Tap to enter"
        line = [(shown, 120, 1868), ("OK", 998, 1868)] if self.open else []
        note = [(self.message, 540, 700)] if self.message else []
        return [("Please enter a redeem code", 349, 841), (shown, 546, 950), *line, *note]

    def confirm(self):
        assert not self.open
        self.used.append(self.typed)
        self.message = self.answers[self.typed]
        if not self.message:
            self.game.state = "won"

    def paint(self, image):
        if self.game.state == "field":
            image[660:1280] = (240, 244, 248)
            image[1180:1340, 560:720] = (240, 244, 248)
            image[1174:1341, 787:954] = (100, 160, 90) if self.typed else (120, 120, 120)
        return image


def run(game, tmp_path, *own):
    bot = game.bot(tmp_path, codes={"suchen": False, "eigene": list(own)})
    codes.run(bot)
    return bot


@pytest.mark.parametrize("keyboard", [True, False])
def test_each_code_is_redeemed_once(game, tmp_path, keyboard):
    page = Redeem(game, {"CHRISTMAS2026": "", "AFKJ10": "This code has expired"}, keyboard)
    bot = run(game, tmp_path, "CHRISTMAS2026", "AFKJ10")
    assert page.used == ["CHRISTMAS2026", "AFKJ10"]
    assert bot.notes == ["Promo-Code CHRISTMAS2026: eingelöst", "Promo-Code AFKJ10: abgelaufen"]
    assert game.state == "overview"
    assert run(game, tmp_path, "christmas2026", "AFKJ10").notes == ["Keine neuen Promo-Codes"]
    assert len(page.used) == 2


def test_unclear_answer_stops_for_the_day(game, tmp_path):
    page = Redeem(game, {"FIRST2026": "Something else", "SECOND2026": ""})
    run(game, tmp_path, "FIRST2026", "SECOND2026")
    run(game, tmp_path, "FIRST2026", "SECOND2026")
    assert page.used == ["FIRST2026"]
    assert list((tmp_path / "debug").glob("*code_meldung.png"))


def test_wrong_text_in_the_field_is_not_confirmed(game, tmp_path):
    page = Redeem(game, {"HQC0ZFSC6QYTX": ""})
    page.misread = lambda text: text[:-1]
    with pytest.raises(BotError, match="nicht richtig"):
        run(game, tmp_path, "HQC0ZFSC6QYTX")
    assert page.used == []
    page.misread = lambda text: text.replace("0", "O")  # so liest die Texterkennung manchmal
    game.state = "overview"
    run(game, tmp_path, "HQC0ZFSC6QYTX")
    assert page.used == ["HQC0ZFSC6QYTX"]


def test_daily_limit_and_strange_codes(game, tmp_path):
    many = [f"CODE20{i}" for i in range(20, 28)]
    page = Redeem(game, dict.fromkeys(many, ""))
    bot = run(game, tmp_path, "a; rm -rf", *many)
    run(game, tmp_path, *many)
    assert page.used == many[: codes.MAX_PER_DAY]
    assert "sieht nicht wie ein Promo-Code aus" in bot.notes[0]


def test_broken_file_is_no_reason_to_try_everything_again(game, tmp_path):
    (tmp_path / codes.FILE).write_text(json.dumps({"A": 1}))
    with pytest.raises(BotError, match="nicht lesbar"):
        run(game, tmp_path, "CHRISTMAS2026")


def test_web_page_missing_is_only_a_note(game, tmp_path, monkeypatch):
    def gone():
        raise GuideError("nicht da")

    monkeypatch.setattr(promo, "find", gone)
    bot = game.bot(tmp_path)
    codes.run(bot)
    assert bot.notes == ["nicht da", "Keine neuen Promo-Codes"]
