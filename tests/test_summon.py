import cv2
import numpy as np
import pytest

from afkbot.config import DEFAULTS
from afkbot.errors import BotError, NotAvailable
from afkbot.tasks import TASKS, summon, wishes
from afkbot.vision import Line

TAVERN = [
    ("5140", 638, 34), ("260", 858, 34), ("Wish List", 880, 190), ("Prize Pool", 902, 1412),
    ("Recruit 1", 241, 1557), ("Recruit 10", 783, 1552), ("10", 807, 1609),
    ("Rate Up", 356, 1872), ("All-Hero", 605, 1866), ("Epic", 853, 1874),
]  # fmt: skip


def letter(size):
    icon = np.full((30, 42, 3), (225, 235, 240), np.uint8)
    cv2.line(icon, (0, 4), (20, 15), (60, 80, 90), 2)
    cv2.line(icon, (41, 4), (20, 15), (60, 80, 90), 2)
    cv2.circle(icon, (20, 15), 7, (30, 130, 235), -1)
    return cv2.resize(icon, size, interpolation=cv2.INTER_AREA)


def diamond(size):
    icon = np.full((30, 42, 3), (240, 180, 200), np.uint8)
    cv2.fillPoly(icon, [np.array([(4, 8), (38, 8), (21, 29)])], (230, 90, 150))
    return cv2.resize(icon, size, interpolation=cv2.INTER_AREA)


def put(image, icon, x, y):
    image[y : y + icon.shape[0], x : x + icon.shape[1]] = icon


@pytest.fixture
def tavern(game, monkeypatch):
    game.stock, game.summoned, game.cost_icon, game.tab = 14, [], letter, 609
    game.opens_after = 0  # so viele Beschwörungen, bis das Schloss an der Wunschliste weg ist
    game.hidden = 0  # so oft verdeckt nach dem Beschwören ein Hinweis den Vorrat
    game.costs = {1: "1", 10: "10"}
    game.screens["overview"]["actions"][(310, 1830)] = "house"
    game.add("house", [("Noble Tavern", 390, 554), ("Emporium", 227, 1007)], {(390, 554): "tavern"})

    def recruit(amount):
        def action():
            game.summoned.append(amount)
            game.stock -= amount
            game.state = "result"

        return action

    game.recruit = recruit
    game.add("tavern", TAVERN, {
        (241, 1557): recruit(1), (783, 1552): recruit(10), (605, 1866): lambda: setattr(game, "tab", 609),
    })  # fmt: skip
    again = lambda: pytest.fail("Im Ergebnis noch einmal beschworen!")  # noqa: E731
    game.add("result", [("Recruit 10", 783, 1700)], {(783, 1700): again})
    game.back = lambda plain=game.back: (
        setattr(game, "state", "tavern") if game.state == "result" else plain()
    )
    plain, full = game.screenshot, game.read

    def screenshot():
        image = plain()
        if game.state == "tavern" and not game.popup:
            put(image, letter((42, 30)), 310, 22)
            for x in (215, 755):
                put(image, game.cost_icon((28, 20)), x, 1604)
            cv2.circle(image, (game.tab, 1755), 95, (60, 210, 40), 8)
            if sum(game.summoned) < game.opens_after:
                rows = [[int(b) for b in f"{int(r, 16):0{summon.LOCK_WIDTH}b}"] for r in summon.LOCK.split()]
                x, y = summon.LOCK_AT
                image[y : y + len(rows), x : x + len(rows[0])][np.array(rows) > 0] = 158
        return image

    def read(image):
        if image.shape[:2] == (1920, 1080):
            return full(image)
        if image.shape[1] == 95 * 3 + 240 and game.summoned and game.hidden:
            game.hidden -= 1
            return []
        texts = {95: str(game.stock), 55: game.costs[1], 50: game.costs[10]}
        return [Line(texts[(image.shape[1] - 240) // 3], 100, 50)]

    game.screenshot, game.read = screenshot, read
    return game


def run(game, tmp_path, **config):
    bot = game.bot(tmp_path, beschwoeren={"probelauf": False, "pro_tag": 1} | config)
    TASKS["beschwoeren"][1](bot)
    return bot.notes


def test_only_a_dry_run_by_default(tavern, tmp_path):
    assert DEFAULTS["beschwoeren"]["probelauf"] is True
    assert "beschwoeren" not in DEFAULTS["ablauf"]["aufgaben"]
    assert run(tavern, tmp_path, probelauf=True, bis_wunschliste=False) == [
        "Probelauf: 14 Einladungen, würde 1 Mal beschwören"
    ]
    assert tavern.summoned == []
    assert not (tmp_path / summon.COUNT_FILE).exists()


@pytest.mark.parametrize(("limit", "expected"), [(1, [1]), (3, [1, 1, 1]), (10, [10]), (12, [10, 1, 1])])
def test_daily_limit(tavern, tmp_path, limit, expected):
    notes = run(tavern, tmp_path, pro_tag=limit)
    assert tavern.summoned == expected
    assert notes == [f"{limit} Mal mit Einladungen beschworen"]
    assert "Tageslimit" in run(tavern, tmp_path, pro_tag=limit)[0]
    assert tavern.summoned == expected


def test_stops_when_invitations_run_out(tavern, tmp_path):
    tavern.stock = 2
    run(tavern, tmp_path, pro_tag=20)
    assert tavern.summoned == [1, 1]
    with pytest.raises(NotAvailable):
        run(tavern, tmp_path, pro_tag=20)


@pytest.mark.parametrize("change", [
    {"cost_icon": diamond}, {"costs": {1: "300", 10: "2700"}}, {"costs": {1: "?", 10: "?"}}, {"stock": "x"},
])  # fmt: skip
def test_never_pays_with_anything_else(tavern, tmp_path, change):
    for name, value in change.items():
        setattr(tavern, name, value)
    with pytest.raises(BotError):
        run(tavern, tmp_path)
    assert tavern.summoned == []
    assert list((tmp_path / "debug").glob("*beschwoeren.png"))


def test_diamond_in_the_bar_is_no_invitation(monkeypatch):
    assert summon._is_letter(letter((42, 30)))
    assert not summon._is_letter(diamond((42, 30)))


def test_switches_to_all_hero(tavern, tmp_path):
    tavern.tab = 361
    run(tavern, tmp_path)
    assert tavern.summoned == [1]


def test_other_banner_is_not_used(tavern, tmp_path):
    tavern.tab = 361
    del tavern.screens["tavern"]["actions"][(605, 1866)]
    with pytest.raises(BotError):
        run(tavern, tmp_path)
    assert tavern.summoned == []


def test_offer_to_pay_with_diamonds_is_declined(tavern, tmp_path):
    question = "Not enough Invite Letters. Use 300 Diamonds instead?"
    tavern.screens["tavern"]["actions"][(241, 1557)] = lambda: tavern.ask(question, icon=True)
    with pytest.raises(BotError, match="nichts bewirkt"):
        run(tavern, tmp_path)
    assert tavern.confirmed == []
    assert summon._done_today(tmp_path) == 1  # lieber einen Tag aussetzen als über das Limit


@pytest.mark.parametrize(
    ("stock", "limit", "expected"),
    [(14, 10, [10]), (9, 10, []), (25, 20, [10, 10]), (14, 20, [10]), (25, 15, [10])],
)
def test_only_tens(tavern, tmp_path, stock, limit, expected):
    tavern.stock = stock
    notes = run(tavern, tmp_path, pro_tag=limit, nur_zehner=True)
    assert tavern.summoned == expected
    if not expected:
        assert notes == ["Erst 9 von 10 Einladungen, spare weiter"]


@pytest.mark.parametrize(("stock", "text"), [(14, "würde 10 Mal"), (9, "spare weiter")])
def test_dry_run_with_only_tens(tavern, tmp_path, stock, text):
    tavern.stock = stock
    assert (
        text in run(tavern, tmp_path, probelauf=True, bis_wunschliste=False, pro_tag=10, nur_zehner=True)[0]
    )
    assert tavern.summoned == []


@pytest.mark.parametrize(
    ("stock", "tens", "expected", "rest"),
    [(24, False, [10, 10, 1, 1, 1, 1], 0), (24, True, [10, 10], 4), (9, True, [], 9)],
)
def test_no_daily_limit_by_default(tavern, tmp_path, stock, tens, expected, rest):
    assert DEFAULTS["beschwoeren"]["pro_tag"] == 0
    (tmp_path / summon.COUNT_FILE).write_text("kaputt")  # ohne Limit spielt der Zähler keine Rolle
    tavern.stock = stock
    run(tavern, tmp_path, pro_tag=0, nur_zehner=tens)
    assert (tavern.summoned, tavern.stock) == (expected, rest)
    assert tavern.confirmed == []


def test_dry_run_without_limit(tavern, tmp_path):
    assert "würde 14 Mal" in run(tavern, tmp_path, probelauf=True, bis_wunschliste=False, pro_tag=0)[0]
    assert tavern.summoned == []


def test_only_tens_needs_a_matching_limit(tavern, tmp_path):
    with pytest.raises(BotError, match="mindestens 10"):
        run(tavern, tmp_path, pro_tag=5, nur_zehner=True)
    assert tavern.taps == []


def test_waits_until_the_hint_over_the_stock_is_gone(tavern, tmp_path):
    """Nach der ersten echten Beschwörung lag "Covenant Letter Enhanced" darüber (23.12.2026)."""
    tavern.hidden = 5
    assert run(tavern, tmp_path, pro_tag=10, nur_zehner=True) == ["10 Mal mit Einladungen beschworen"]


def test_supplement_with_diamonds_is_never_tapped(tavern, tmp_path):
    tavern.stock, tavern.costs[10] = 4, "Supplement"
    for tens in (True, False):
        run(tavern, tmp_path, pro_tag=10, nur_zehner=tens)
    assert 10 not in tavern.summoned


UNTIL = {"probelauf": True, "bis_wunschliste": True, "pro_tag": 0}


@pytest.fixture
def wish_list(tavern, monkeypatch):
    """Merkt sich, wie viele Beschwörungen es vor dem Einstellen der Liste schon gab."""
    seen = []

    def update(bot):
        seen.append(sum(tavern.summoned))
        wishes._remember(bot.data_dir)
        tavern.state = "tavern"

    tavern.add("list", [("ero Wish List", 433, 388)])
    tavern.screens["tavern"]["actions"][(880, 135)] = "list"
    monkeypatch.setattr(wishes, "update", update)
    return seen


def test_summons_only_until_the_wish_list_opens(tavern, tmp_path, wish_list):
    tavern.stock, tavern.opens_after = 77, 30
    notes = run(tavern, tmp_path, **UNTIL)
    assert (tavern.summoned, tavern.stock) == ([10, 10, 10], 47)
    assert notes == [
        "30 Mal mit Einladungen beschworen",
        "Die Wunschliste ist offen, hebe 47 Einladungen dafür auf",
    ]
    assert wish_list == [30]  # erst, als das Schloss weg war
    run(tavern, tmp_path, **UNTIL)
    assert (tavern.summoned, wish_list) == ([10, 10, 10], [30])  # einmal am Tag genügt


def test_wish_list_is_set_before_summoning(tavern, tmp_path, wish_list):
    run(tavern, tmp_path, pro_tag=0)
    assert wish_list == [0]
    assert sum(tavern.summoned) == 14


def test_own_wish_list_stays_when_turned_off(tavern, tmp_path, wish_list):
    run(tavern, tmp_path, pro_tag=0, wunschliste_einstellen=False)
    assert wish_list == []


def test_wish_list_task_does_not_summon(tavern, tmp_path, wish_list):
    TASKS["wunschliste"][1](tavern.bot(tmp_path))
    assert (wish_list, tavern.summoned) == ([0], [])
    tavern.opens_after, tavern.state = 30, "overview"
    with pytest.raises(NotAvailable, match="noch nicht offen"):
        TASKS["wunschliste"][1](tavern.bot(tmp_path))


def test_locked_wish_list_with_few_invitations(tavern, tmp_path):
    tavern.stock, tavern.opens_after = 12, 30
    assert run(tavern, tmp_path, **UNTIL) == ["10 Mal mit Einladungen beschworen"]
    assert run(tavern, tmp_path, **UNTIL) == ["Erst 2 von 10 Einladungen, spare weiter"]
    assert tavern.summoned == [10]


def test_nothing_without_a_readable_wish_list(tavern, tmp_path):
    tavern.opens_after = 30
    tavern.screens["tavern"]["texts"] = [t for t in TAVERN if t[0] != "Wish List"]
    with pytest.raises(BotError, match="Wish List"):
        run(tavern, tmp_path, **UNTIL)
    assert tavern.summoned == []


def test_open_wish_list_changes_nothing_without_dry_run(tavern, tmp_path):
    """MarmeladenSoos hat die Liste offen und beschwört wirklich. Die neue Vorgabe darf ihn nicht bremsen."""
    tavern.stock = 14
    run(tavern, tmp_path, probelauf=False, bis_wunschliste=True, pro_tag=0)
    assert tavern.stock == 0


def test_summoning_until_the_wish_list_is_the_default(tavern, tmp_path):
    assert tavern.bot(tmp_path).config["beschwoeren"]["bis_wunschliste"] is True


def test_all_hero_tab_has_moved(tavern, tmp_path):
    """Am 01.01.2027 stand "Rate Up Choice" dazwischen, und der Bot hielt All-Hero für nicht gewählt."""
    tabs = ("Rate Up", "All-Hero", "Epic")
    tavern.screens["tavern"]["texts"] = [t for t in TAVERN if t[0] not in tabs] + [
        ("Rate Up", 355, 1871), ("Rate Up Choice", 608, 1895), ("All-Hero", 852, 1865)]  # fmt: skip
    tavern.screens["tavern"]["actions"][(852, 1865)] = lambda: setattr(tavern, "tab", 854)
    tavern.tab = 361
    run(tavern, tmp_path, pro_tag=10)
    assert tavern.summoned == [10]


def test_open_wish_list_is_closed_first(tavern, tmp_path):
    """Texte vom 02.01.2027: Die Übersicht der Wunschliste lag über dem Fenster, und er beschwor nicht."""
    tavern.add(
        "wishes",
        [("recruitments, it'll be a hero from your Wish List.", 427, 525), ("Tap to close", 540, 1815)],
        {(540, 1815): "tavern"},
    )
    tavern.screens["tavern"]["actions"][(605, 1866)] = lambda: (
        setattr(tavern, "tab", 609),
        setattr(tavern, "state", "wishes"),
    )
    tavern.tab = 361
    run(tavern, tmp_path, pro_tag=10)
    assert tavern.summoned == [10]
