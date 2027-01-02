import contextlib
import re

import cv2
import pytest
from fake_game import OVERVIEW

from afkbot.bot import COPY_POPUPS, NETWORK_POPUPS, PopupResult
from afkbot.cli import run_tasks
from afkbot.errors import BotError, DeviceError, NotAvailable
from afkbot.guide import teams
from afkbot.tasks import TASKS, lineup
from afkbot.tasks import arena as arena_task
from afkbot.tasks import stages as stage_task


def run(game, tmp_path, name, **config):
    TASKS[name][1](game.bot(tmp_path, **config))


# ---- Popups ----

ANYTHING = re.compile("")
CONTEXTS = [None, COPY_POPUPS, NETWORK_POPUPS, ANYTHING]


@pytest.mark.parametrize("expected", CONTEXTS)
@pytest.mark.parametrize(
    "text",
    [
        "Spend 100 to challenge this stage again?",
        "Confirm to use Diamonds?",
        "Use to purchase a challenge attempt?",
        "Use 300 to continue?",
        "Continue for 300?",
        "Refresh now? 100",
        "Exchange 50 Crystals for another try?",
        "Replace formation for 20 Acorns?",
        "Your formation is incomplete. Costs 50 Gold",
    ],
)
def test_never_confirms_costs(game, tmp_path, text, expected):
    game.ask(text)
    assert game.bot(tmp_path).handle_popup(expected=expected) is not PopupResult.CONFIRMED
    assert game.confirmed == []
    assert game.popup is None


@pytest.mark.parametrize("doubt", [{"icon": True}, {"faint": "D?am"}])
def test_hidden_price_is_not_confirmed(game, tmp_path, doubt):
    game.ask("Overwrite the current formation?", **doubt)
    assert game.bot(tmp_path).handle_popup(expected=COPY_POPUPS) is PopupResult.DECLINED
    assert game.confirmed == []


def test_expected_popup_only_in_its_place(game, tmp_path):
    bot = game.bot(tmp_path)
    game.ask("Overwrite the current formation?")
    assert bot.handle_popup(expected=NETWORK_POPUPS) is PopupResult.DECLINED
    game.ask("Overwrite the current formation?")
    assert bot.handle_popup(expected=COPY_POPUPS) is PopupResult.CONFIRMED


def test_confirms_harmless(game, tmp_path):
    game.ask("Use a free Instant AFK attempt to get 120 minutes worth of AFK Rewards.")
    assert game.bot(tmp_path).handle_popup() is PopupResult.CONFIRMED


@pytest.mark.parametrize(
    ("text", "icon"),
    [
        ("Keep challenging this stage?", True),
        ("Keep challenging this stage? 50", False),
        ("Clear with your record? 20", True),
    ],
)
def test_known_question_with_price_is_declined(game, tmp_path, text, icon):
    game.ask(text, icon=icon)
    assert game.bot(tmp_path).handle_popup() is PopupResult.DECLINED
    assert game.confirmed == []


@pytest.mark.parametrize("icon", [False, True])
def test_pink_summary_is_no_price(game, tmp_path, icon):
    """Die Farbe stammt aus dem echten Spiel. Ein Symbol daneben zählt weiter als Preis (28.12.2026)."""
    game.ask("Are you sure you want to skip this part of the story line? Go see Hogan.", icon=icon)
    plain = game.screenshot

    def screenshot():
        image = plain()
        if game.popup:
            cv2.putText(image, "Go see Hogan", (200, 970), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (131, 123, 150), 5)
        return image

    game.screenshot = screenshot
    result = game.bot(tmp_path).handle_popup()
    assert result is (PopupResult.DECLINED if icon else PopupResult.CONFIRMED)


def test_counts_are_no_prices(game, tmp_path):
    game.ask("You have made multiple attempts. Keep challenging this stage? Challenge Attempts: 12")
    assert game.bot(tmp_path).handle_popup() is PopupResult.CONFIRMED


@pytest.mark.parametrize("text", ["Something nobody has seen", ""])
def test_declines_unknown_and_saves_picture(game, tmp_path, text):
    game.ask(text)
    assert game.bot(tmp_path).handle_popup(expected=NETWORK_POPUPS) is PopupResult.DECLINED
    assert game.confirmed == []
    assert list((tmp_path / "debug").glob("*unbekanntes_popup.png"))


# ---- Feste Punkte ----


def test_fixed_point_needs_the_right_screen(game, tmp_path):
    bot = game.bot(tmp_path)
    game.state = "mail"
    assert not bot.tap_point((370, 180), "Quest")
    assert bot.tap_point((370, 180), "Mail")
    game.add("mail", [("Mail", 540, 100), ("€4.99", 400, 300)])
    assert not bot.tap_point((370, 180), "Mail")
    assert len(game.taps) == 1


@pytest.mark.parametrize("task", ["quests", "belohnungen", "dream_realm", "gilde"])
def test_no_blind_taps_on_wrong_screen(game, tmp_path, task):
    wrong = [("Special Pack", 520, 1420)]
    for name in ("quests", "progress", "fremd", "guild"):
        game.add(name, wrong)
    game.add("modes", [("Dream Realm", 500, 600)], {(500, 600): "fremd"})
    with contextlib.suppress(BotError):
        run(game, tmp_path, task)
    assert [t for t in game.taps if t[0] in ("quests", "progress", "fremd", "guild")] == []


def test_offer_at_game_start_is_not_tapped(game, tmp_path):
    game.add("offer", [("Starter Pack", 540, 700), ("$9.99", 540, 1050)])
    game.state, game.running = "offer", False
    game.bot(tmp_path).ensure_game()
    assert game.state == "overview"
    assert game.taps == []


# ---- Navigation ----


def test_returns_from_submenu(game, tmp_path):
    game.state = "mail"
    game.bot(tmp_path).goto_overview()
    assert game.state == "overview"


def test_declines_exit_game(game, tmp_path):
    game.ask("Are you sure you want to exit the game?")
    game.bot(tmp_path).goto_overview()
    assert game.confirmed == []


def test_restarts_when_stuck(game, tmp_path):
    game.add("stuck", [("???", 500, 500)])
    game.state = "stuck"
    game.back = lambda: None
    game.bot(tmp_path).goto_overview()
    assert game.starts == 1


def test_wrong_resolution_stops_run(game, tmp_path):
    full = game.screenshot
    game.screenshot = lambda: full()[:1080]
    with pytest.raises(DeviceError, match="1080 x 1920"):
        run_tasks(game.bot(tmp_path), ["post"])


def test_failed_task_does_not_stop_others(game, tmp_path):
    assert run_tasks(game.bot(tmp_path), ["arena", "post"]) == ["arena"]


# ---- Tägliche Aufgaben ----


def test_mail(game, tmp_path):
    game.add("mail", [("Read All", 540, 1700)], {(540, 1700): lambda: game.add("mail", [])})
    run(game, tmp_path, "post")
    assert ("mail", 540, 1700) in game.taps


def test_letters_left_by_read_all_are_opened_one_by_one(game, tmp_path):
    """ "Read All" ließ den Brief mit 1000 Diamanten und 30 Einladungen liegen (29.12.2026)."""
    unread, got = [383, 638], []
    buttons = [("Read All", 731, 1791), ("Delete All", 296, 1828)]
    game.add(
        "mail",
        buttons,
        {(650, 443): "royal", (650, 698): "gift", (296, 1828): lambda: pytest.fail("Gelöscht!")},
    )
    game.add("royal", [*buttons, ("Royal Letter", 540, 500)])
    game.add("gift", [*buttons, ("Welcome to Esperia!", 540, 500), ("Claim", 540, 1500)],
             {(540, 1500): lambda: got.append("gift") or setattr(game, "state", "mail")})  # fmt: skip
    plain, plain_back = game.screenshot, game.back

    def screenshot():
        image = plain()
        if game.state == "mail":
            image[330:1700] = 235
            for y in unread:
                cv2.circle(image, (1024, y), 18, (40, 90, 250), -1)
        elif game.state in ("royal", "gift"):
            image[330:1700] = 90
            unread[:] = [y for y in unread if y != {"royal": 383, "gift": 638}[game.state]]
        return image

    game.screenshot = screenshot
    game.back = lambda: setattr(game, "state", "mail") if game.state in ("royal", "gift") else plain_back()
    bot = game.bot(tmp_path)
    TASKS["post"][1](bot)
    assert got == ["gift"]
    assert unread == []
    assert bot.notes == ["2 Briefe einzeln geöffnet"]


@pytest.mark.parametrize("has_friends", [True, False])
def test_friends_are_behind_social(game, tmp_path, has_friends):
    """Texte und Plätze aus dem echten Spiel (29.12.2026)."""
    game.screens["menu"]["texts"] = [
        ("Social", *place) if text == "Friends" else (text, *place)
        for text, *place in game.screens["menu"]["texts"]
    ]
    rest = [("Send & Receive", 540, 1650)] if has_friends else [("Add new friends now!", 902, 1499)]
    game.add("friends", [("Friends", 170, 66), ("Friends", 540, 1889), *rest])
    bot = game.bot(tmp_path)
    TASKS["freunde"][1](bot)
    taps = [t[1:] for t in game.taps if t[0] == "friends"]
    assert taps == ([(540, 1650)] if has_friends else [])
    assert bool(bot.notes) is not has_friends


def test_events_only_taps_free_buttons(game, tmp_path):
    game.add(
        "events", [("Claim", 800, 600), ("Claim", 800, 900), ("€4.99", 800, 1200), ("Purchase", 800, 1400)]
    )
    run(game, tmp_path, "events")
    assert sorted(y for s, _, y in game.taps if s == "events") == [600, 900]


def test_instant_afk_stops_when_not_free(game, tmp_path):
    answers = ["Use a free Instant AFK attempt to get 120 minutes", "Spend 50 Diamonds for Instant AFK"]
    game.add("progress", [("Instant AFK", 300, 1650)], {(300, 1650): lambda: game.ask(answers.pop(0))})
    run(game, tmp_path, "belohnungen")
    assert answers == []
    assert len(game.confirmed) == 1


# ---- Dream Realm und Arena ----


def test_dream_realm_uses_free_attempts_only(game, tmp_path):
    left = [2]

    def fight():
        assert left[0] > 0, "Kampf ohne freien Versuch"
        left[0] -= 1
        game.state = "dr_fight"

    game.add("modes", [("Dream Realm", 500, 600)], {(500, 600): "dr"})
    game.screens["dr"] = {
        "texts": lambda: [("Battle", 550, 1790), (f"Attempts: {left[0]}/2", 550, 1850), ("Epic", 107, 171),
                          (f"Top {left[0] + 7}.20%", 249, 1566)],
        "actions": {(550, 1790): fight}, "blobs": (),
    }  # fmt: skip
    game.add("dr_fight", [("Skip", 550, 1790)], {(550, 1790): "dr"})
    bot = game.bot(tmp_path)
    TASKS["dream_realm"][1](bot)
    assert left == [0]
    assert bot.notes == ["2 Kämpfe", "Platz Dream Realm: Top 7.20% (Epic)"]


def test_dream_realm_checks_the_team_before_every_fight(game, tmp_path, monkeypatch):
    """Am 28.12.2026 kämpfte dort noch ein altes Team ohne Senea."""
    left, checked = [2], []
    monkeypatch.setattr(
        lineup, "prepare_anywhere", lambda _bot, mode: checked.append((game.state, mode)) or 5
    )

    def fight():
        left[0] -= 1
        game.state = "dr_fight"

    game.add("modes", [("Dream Realm", 500, 600)], {(500, 600): "dr"})
    game.screens["dr"] = {
        "texts": lambda: [("Skyclopso", 162, 98), ("Battle", 632, 1774), (f"Chances: {left[0]}/7", 625, 1831)],
        "actions": {(632, 1774): "dr_prep"}, "blobs": (),
    }  # fmt: skip
    game.add(
        "dr_prep", [("Records", 297, 1828), ("Skip", 556, 1791), ("Battle", 897, 1789)], {(556, 1791): fight}
    )
    game.add("dr_fight", [("Tap to close", 540, 1770)], {(540, 1770): "dr"})
    run(game, tmp_path, "dream_realm")
    assert left == [0]
    assert checked == [("dr_prep", "Dream Realm: Skyclops")] * 2


@pytest.mark.parametrize("fights", [1, 4])
def test_dream_realm_does_not_arrange_forever(game, tmp_path, monkeypatch, fights):
    """02.01.2027: Das Aufstellen dauerte vor jedem Kampf Minuten, danach hielt er das Spiel für fremd."""
    left, checked = [fights], []

    def slow(_bot, mode):
        checked.append(mode)
        game.now += 200
        return 5

    monkeypatch.setattr(lineup, "prepare_anywhere", slow)
    seen = []

    def result():
        """Erst ist "Tap to close" noch nicht da."""
        seen.append(1)
        return [("Untouchable", 830, 1616)] + [("Tap to close", 540, 1770)] * (len(seen) % 4 == 0)

    def fight():
        left[0] -= 1
        game.state = "dr_fight"

    game.add("modes", [("Dream Realm", 500, 600)], {(500, 600): "dr"})
    game.screens["dr"] = {
        "texts": lambda: [("King Croaker", 239, 100), ("Battle", 632, 1774), (f"Chances: {left[0]}/9", 625, 1831)],
        "actions": {(632, 1774): "dr_prep"}, "blobs": (),
    }  # fmt: skip
    game.add(
        "dr_prep", [("Records", 297, 1828), ("Skip", 556, 1791), ("Battle", 897, 1789)], {(556, 1791): fight}
    )
    game.add("dr_fight", [], {(540, 1770): "dr"})
    game.screens["dr_fight"]["texts"] = result
    run(game, tmp_path, "dream_realm", dream_realm={"max_kaempfe": 9})
    assert left == [0]
    assert len(checked) == min(fights, 2)


def test_dream_realm_uses_battle_if_skip_asks_something(game, tmp_path, monkeypatch):
    left = [1]
    monkeypatch.setattr(lineup, "prepare_anywhere", lambda *_: 5)

    def fight():
        left[0] -= 1
        game.state = "dr_fight"

    game.add("modes", [("Dream Realm", 500, 600)], {(500, 600): "dr"})
    game.screens["dr"] = {
        "texts": lambda: [("Battle", 632, 1774), (f"Chances: {left[0]}/7", 625, 1831)],
        "actions": {(632, 1774): "dr_prep"}, "blobs": (),
    }  # fmt: skip
    game.add(
        "dr_prep",
        [("Records", 297, 1828), ("Skip", 556, 1791), ("Battle", 897, 1789)],
        {(556, 1791): lambda: game.ask("Clear with your record?"), (897, 1789): fight},
    )
    game.add("dr_fight", [("Tap to close", 540, 1770)], {(540, 1770): "dr"})
    run(game, tmp_path, "dream_realm")
    assert left == [0]
    assert game.confirmed == []


def test_dream_realm_result_is_no_unknown_popup(game, tmp_path):
    """Am 27.12.2026 hielt der Bot "BATTLE ENDED" mit den grünen Belohnungen für ein fremdes Popup."""
    left = [2]

    def fight():
        left[0] -= 1
        game.state = "end"

    game.add("modes", [("Dream Realm", 500, 600)], {(500, 600): "dr"})
    game.screens["dr"] = {
        "texts": lambda: [("Battle", 550, 1790), (f"Chances: {left[0]}/7", 550, 1850)],
        "actions": {(550, 1790): fight}, "blobs": (),
    }  # fmt: skip
    texts = [("BATTLE ENDED", 540, 400), ("Progress Rewards", 540, 1100), ("Tap to close", 540, 1770)]
    game.add("end", texts, {(540, 1770): "dr"})
    plain = game.screenshot

    def screenshot():
        image = plain()
        if game.state == "end":  # grüne Belohnung unter einer hellen Fläche, wie im echten Bild
            image[1300:1460, 150:930] = 235
            image[1477:1675, 886:1064] = (60, 180, 90)
        return image

    game.screenshot = screenshot
    run(game, tmp_path, "dream_realm")
    assert left == [0]
    assert not game.popup


def arena(game, attempts):
    left = [attempts]
    game.add("modes", [("Arena", 500, 600)], {(500, 600): "arena"})
    game.screens["arena"] = {
        "texts": lambda: [("Challenge", 540, 1700), (f"{left[0]}/1", 540, 1760)],
        "actions": {(540, 1700): "choose"}, "blobs": ((540, 1700),),
    }  # fmt: skip
    game.add("choose", [("Gegner", 540, 300)], {(200, 1300): "prep"}, ((200, 1300), (540, 1300), (880, 1300)))
    game.add("prep", [("Battle", 850, 1780)], {(850, 1780): "fight"})
    game.add("fight", [("Skip", 1000, 200)], {(1000, 200): "done"})

    def finish():
        left[0] -= 1
        game.state = "arena"

    game.add("done", [("Tap to close", 540, 1800)], {(540, 1800): finish})
    return left


def test_arena_takes_left_opponent_until_empty(game, tmp_path):
    left = arena(game, 3)
    run(game, tmp_path, "arena")
    assert left == [0]
    assert all(x < 432 for s, x, _ in game.taps if s == "choose")


def test_arena_takes_the_opponent_with_the_lowest_power(game, tmp_path):
    """Drei Gegner mit grauer Kampfkraft über dem Knopf. Einer hieß "Challenger" (26.12.2026)."""
    left = arena(game, 2)
    spots = ((186, 1444), (549, 1384), (903, 1325))
    texts = [
        ("Select Opponent", 535, 156), ("1300", 929, 1055), ("1207", 574, 1115), ("Challenger", 186, 1236),
        ("Merlin", 549, 1177), ("Sarah", 908, 1116), ("52K", 192, 1282), ("26K", 555, 1222),
        ("7391", 908, 1163), ("Refresh: 6/6", 966, 1833),
    ]  # fmt: skip
    game.add("choose", texts, {spots[2]: "prep"}, spots)
    run(game, tmp_path, "arena")
    assert left == [0]
    assert {(x, y) for s, x, y in game.taps if s == "choose"} == {spots[2]}


def with_opponents(game, tmp_path, own, *people, refresh="Refresh: 6/6"):
    """people: (Punkte, Kampfkraft) von links nach rechts, Plätze vom 26.12.2026."""
    spots = ((186, 1444), (549, 1384), (903, 1325))
    texts = [("Select Opponent", 535, 156), (refresh, 966, 1833)]
    for (x, y), (points, strength) in zip(spots, people, strict=True):
        texts += [(points, x + 26, y - 270), ("Merlin", x, y - 208), (strength, x + 6, y - 162)]
    game.add("choose", texts, {spot: "prep" for spot in spots}, spots)
    game.screens["prep"]["texts"] += [("25,269", 153, 64), ("7360", 928, 63)]
    if own:
        (tmp_path / "arena.json").write_text(f'{{"kampfkraft": {own}}}')
    return spots


def attacked(game):
    return [(x, y) for s, x, y in game.taps if s == "choose"]


def test_arena_takes_the_most_points_among_weaker_opponents(game, tmp_path):
    arena(game, 1)
    spots = with_opponents(game, tmp_path, 25000, ("1300", "26K"), ("1207", "24K"), ("1150", "7391"))
    run(game, tmp_path, "arena")
    assert attacked(game) == [spots[1]]


def test_arena_learns_its_own_power_in_the_first_fight(game, tmp_path):
    arena(game, 2)
    spots = with_opponents(game, tmp_path, None, ("1300", "26K"), ("1207", "24K"), ("1150", "7391"))
    run(game, tmp_path, "arena")
    assert attacked(game) == [spots[2], spots[1]]


@pytest.mark.parametrize(("left", "refreshes"), [("6/6", 2), ("0/6", 0)])
def test_arena_looks_for_others_when_all_are_stronger(game, tmp_path, left, refreshes):
    arena(game, 1)
    people = ("1300", "52K"), ("1207", "31K"), ("1150", "40K")
    spots = with_opponents(game, tmp_path, 25000, *people, refresh=f"Refresh: {left}")
    run(game, tmp_path, "arena")
    assert attacked(game) == [(966, 1833)] * refreshes + [spots[1]]


def test_arena_never_pays_for_other_opponents(game, tmp_path):
    arena(game, 1)
    spots = with_opponents(game, tmp_path, 100, ("1300", "52K"), ("1207", "31K"), ("1150", "40K"))
    game.screens["choose"]["actions"][(966, 1833)] = lambda: game.ask("Spend 20 Diamonds?", icon=True)
    run(game, tmp_path, "arena")
    assert game.confirmed == []
    assert attacked(game) == [(966, 1833), spots[1]]


def test_arena_defense_is_only_looked_at_once(game, tmp_path):
    arena(game, 1)
    plain = game.screens["arena"]["texts"]
    game.screens["arena"]["texts"] = lambda: [*plain(), ("Formation", 292, 1835)]
    game.screens["arena"]["actions"][(292, 1835)] = "defense"
    game.add(
        "defense",
        [
            ("Arena I", 554, 65),
            ("25,269", 928, 64),
            ("Heroes", 436, 1086),
            ("Maps", 694, 1090),
            ("Save", 634, 1789),
        ],
        {(634, 1789): lambda: pytest.fail("Geändert!")},
    )
    leave = game.back
    game.back = lambda: setattr(game, "state", "arena") if game.state == "defense" else leave()
    (tmp_path / "arena.json").write_text('{"kampfkraft": 40000}', encoding="utf-8")
    run(game, tmp_path, "arena")
    notes = "\n".join(game.bots[-1].notes)
    assert "Karte Arena I, Kampfkraft 25269. Unser Team hat 40000" in notes
    assert ("defense", 436, 1086) in game.taps
    run(game, tmp_path, "arena")
    assert len(list((tmp_path / "debug").glob("*arena_verteidigung_helden.png"))) == 1
    assert len([t for t in game.taps if t == ("arena", 292, 1835)]) == 1


def test_power_is_read():
    assert [arena_task.power(t) for t in ("7391", "7,391", "26K", "1.2M", "Sarah", "6/6")] == [
        7391, 7391, 26000, 1.2e6, None, None,
    ]  # fmt: skip


def test_arena_respects_limit(game, tmp_path):
    left = arena(game, 9)
    run(game, tmp_path, "arena", arena={"max_kaempfe": 2})
    assert left == [7]


# ---- Stages ----


def stages(game, results):
    """results: Ausgang jedes Kampfes, 'win', 'loss' oder 'end'."""
    log = []
    game.add("modes", [("AFK Stages", 500, 600)], {(500, 600): "afk"})
    game.add("afk", [("Resonating Hall", 540, 1850)], {
        (800, 1610): lambda: enter("afk"), (300, 1610): lambda: enter("season"),
    })  # fmt: skip

    def enter(kind):
        log.append(kind)
        game.state = "prep"

    def fight():
        result = results.pop(0)
        log.append(result)
        game.state = result

    game.add(
        "prep",
        [("Records", 297, 1828), ("Auto Battle", 559, 1787), ("Battle", 897, 1789)],
        {(897, 1789): fight, (297, 1828): "records"},
    )
    game.add(
        "records",
        [("Copy", 637, 1598), ("Tap to close", 539, 1813)],
        {
            (637, 1598): lambda: (log.append("copy"), setattr(game, "state", "prep")),
            (539, 1813): "prep",
            (989, 1030): lambda: log.append("next"),
        },
    )
    game.add("win", [("Next", 750, 1800)], {(750, 1800): "prep"})
    game.add("loss", [("Retry", 750, 1800)], {(750, 1800): "prep"})
    game.add("end", [("Tap to close", 540, 1800)])
    return log


def test_stages_win_and_final_stage(game, tmp_path):
    log = stages(game, ["win", "win", "end"])
    run(game, tmp_path, "saison_stages")
    assert log == ["season", "win", "win", "end"]


def test_stages_try_formations_after_losses(game, tmp_path):
    log = stages(game, ["loss", "loss", "loss", "win", "loss", "loss", "loss", "loss"])
    run(game, tmp_path, "stages", kampf={"aufstellungen": 1, "versuche": 2})
    assert log == ["afk", "loss", "loss", "copy", "loss", "win", "loss", "loss", "copy", "loss", "loss"]


def with_teams(monkeypatch, names):
    """Statt echter Helden: Es steht das erste Team, das noch nicht verloren hat."""
    options = [frozenset([name]) for name in names]

    def prepare(_bot, _mode, skip=()):
        return next((team for team in options if team not in skip), frozenset())

    monkeypatch.setattr(stage_task.lineup, "prepare", prepare)


def test_stages_try_another_team_after_a_defeat(game, tmp_path, monkeypatch):
    """Auch wenn sonst nach einer Niederlage Schluss ist. Der Sieger bleibt gemerkt."""
    with_teams(monkeypatch, "abc")
    log = stages(game, ["loss", "win", "loss", "loss"])
    bot = game.bot(tmp_path, kampf={"bei_niederlage_aufhoeren": True})
    TASKS["stages"][1](bot)
    # b gewinnt und verliert danach, an der neuen Stage darf a wieder ran.
    assert log == ["afk", "loss", "afk", "win", "loss", "afk", "loss"]
    assert stage_task.TEAMS_LOST in bot.notes
    assert teams.load_best(tmp_path) == {"b"}
    assert [n for n in bot.notes if "Stages" in n] == ["1 Stages geschafft"]


def test_stages_try_two_teams_at_most(game, tmp_path, monkeypatch):
    with_teams(monkeypatch, "abcd")
    log = stages(game, ["loss"] * 4)
    run(game, tmp_path, "stages", kampf={"bei_niederlage_aufhoeren": True})
    assert log == ["afk", "loss", "afk", "loss"]


def test_stages_without_a_known_team_stop_after_the_defeat(game, tmp_path):
    log = stages(game, ["loss", "win"])
    run(game, tmp_path, "stages", kampf={"bei_niederlage_aufhoeren": True})
    assert log == ["afk", "loss"]
    assert not teams.load_best(tmp_path)


def test_recommended_teams_as_last_try(game, tmp_path):
    """Kopiert sofort, auch wenn sonst nach einer Niederlage Schluss ist. Danach gilt wieder das Alte."""
    log = stages(game, ["loss", "win", "loss", "loss"])
    own = {"aufstellungen": 2, "versuche": 2, "auto_battle": True, "bei_niederlage_aufhoeren": True}
    bot = game.bot(tmp_path, kampf=own)
    TASKS["stages_empfohlen"][1](bot)
    assert log == ["afk", "copy", "loss", "next", "copy", "win", "copy", "loss", "next", "copy", "loss"]
    assert "1 Stages geschafft" in bot.notes
    assert bot.config["kampf"]["auto_battle"] is True


def test_second_formation_is_selected(game, tmp_path):
    log = stages(game, ["loss"] * 3)
    run(game, tmp_path, "stages", kampf={"aufstellungen": 2, "versuche": 1})
    assert log == ["afk", "loss", "copy", "loss", "next", "copy", "loss"]


def test_stage_stops_when_fight_costs_gold(game, tmp_path):
    log = stages(game, [])
    game.screens["prep"]["actions"][(897, 1789)] = lambda: game.ask("Spend 500 Gold to challenge?")
    run(game, tmp_path, "stages")
    assert log == ["afk"]
    assert game.confirmed == []


def test_missing_heroes_skip_formation(game, tmp_path):
    log = stages(game, ["loss"])
    game.screens["records"]["actions"][(637, 1598)] = "missing"
    game.add("missing", [("Cancel", 300, 1300), ("Confirm", 800, 1300)], {(300, 1300): "records"})
    run(game, tmp_path, "stages", kampf={"aufstellungen": 1, "versuche": 1})
    assert log == ["afk", "loss"]


def test_stages_missing_screen_is_reported(game, tmp_path):
    with pytest.raises(BotError):
        run(game, tmp_path, "stages")


def test_union_campaign(game, tmp_path):
    log = stages(game, ["win", "loss"])
    game.add("modes", [("Guild", 700, 1600), ("Mode", 700, 1640)], {(700, 1600): "guildmodes"})
    game.add("guildmodes", [("Union", 540, 600), ("Campaign", 540, 650)], {(540, 650): "floor"})
    game.add("floor", [("Battle", 540, 1700)], {(540, 1700): "prep"})
    run(game, tmp_path, "gilden_kampagne", kampf={"aufstellungen": 0, "versuche": 1})
    assert log == ["win", "loss"]


def test_guild_rewards(game, tmp_path):
    game.add("quests", [("Daily Quests", 540, 100), ("Quick Claim", 540, 1500)], {(830, 1670): "guildquests"})
    game.add("guildquests", [("Quick Claim", 540, 1500)])
    game.add("guild", [("Claim", 800, 700)])
    run(game, tmp_path, "gilde")
    assert ("guildquests", 540, 1500) in game.taps
    assert ("guild", 800, 700) in game.taps


# ---- Helden ----


def hall(game):
    game.screens["overview"]["actions"][(620, 1830)] = "hall"
    game.add("hall", [("Artifacts", 700, 1660), ("Equipment", 940, 1660)], {(940, 1660): "equipment"})


def test_level_up_until_resources_run_out(game, tmp_path):
    hall(game)
    level, essence = [100], [4]

    def tap():
        if essence[0]:
            essence[0] -= 1
            level[0] += 1

    game.screens["hall"]["texts"] = lambda: [
        ("Artifacts", 700, 1660), ("Level Up All", 540, 1500), (f"Level {level[0]}", 540, 400),
    ]  # fmt: skip
    game.screens["hall"]["actions"][(540, 1500)] = tap
    run(game, tmp_path, "leveln")
    assert (level, essence) == ([104], [0])
    assert sum(t == ("hall", 540, 1500) for t in game.taps) == 6

    essence[0] = 9
    game.state = "overview"
    run(game, tmp_path, "leveln", helden={"max_levelschritte": 3})
    assert level == [107]


def test_level_up_stops_at_paid_popup(game, tmp_path):
    hall(game)
    game.screens["hall"]["texts"].append(("Level Up All", 540, 1500))
    game.screens["hall"]["actions"][(540, 1500)] = lambda: game.ask("Purchase more Essence?")
    run(game, tmp_path, "leveln")
    assert game.confirmed == []


def test_level_up_without_button_is_fine(game, tmp_path):
    hall(game)
    run(game, tmp_path, "leveln")


def test_equips_each_marked_class(game, tmp_path):
    hall(game)
    # Support und Rogue stehen ganz oben, die sah der Bot bis zum 28.12.2026 nie.
    icons = {"support": (407, 658), "rogue": (835, 654), "mage": (300, 900), "tank": (700, 1200)}
    open_marks = dict(icons)
    game.add("equipment", [], {pos: name for name, pos in icons.items()})
    for name in icons:
        game.add(name, [("Quick Equip", 540, 1500)],
                 {(540, 1500): lambda name=name: open_marks.pop(name, None)})  # fmt: skip
    plain, plain_back = game.screenshot, game.back

    def screenshot():
        image = plain()
        if game.state == "equipment":
            for x, y in open_marks.values():
                image[y - 62 : y - 22, x + 22 : x + 48] = (30, 120, 255)
                image[y - 55 : y - 30, x + 33 : x + 38] = 255
        return image

    def back():
        if game.state in icons:
            game.state = "equipment"
        else:
            plain_back()

    game.screenshot, game.back = screenshot, back
    run(game, tmp_path, "ausruestung")
    assert open_marks == {}


def test_equipment_chests_in_the_bar_are_opened(game, tmp_path):
    """Kisten mit Ausrufezeichen standen am 27.12.2026 eine Stunde lang ungeöffnet da."""
    hall(game)
    chests = [442, 559]
    game.add("equipment", [("Chests", 540, 1662)])
    game.screens["equipment"]["actions"] = {
        (x - 50, 1777): lambda x=x: (chests.remove(x), setattr(game, "state", "reward")) for x in chests
    }
    game.add("reward", [("Tap to close", 540, 1800)], {(540, 1800): "equipment"})
    plain = game.screenshot

    def screenshot():
        image = plain()
        if game.state == "equipment":
            for x in chests:
                image[1682:1722, x - 13 : x + 13] = (30, 120, 255)
                image[1689:1714, x - 2 : x + 3] = 255
        return image

    game.screenshot = screenshot
    bot = game.bot(tmp_path)
    TASKS["ausruestung"][1](bot)
    assert "2 Mal Ausrüstungskisten geöffnet" in bot.notes
    assert chests == []


# ---- Rückmeldungen aus dem Test im echten Spiel (22.12.2026) ----

NEW_ACCOUNT_MENU = ("Events", "Trolley", "Quests", "Inventory", "Guide", "Noble Path", "Emporium")


def new_account(game):
    """Menü eines neuen Kontos. Bei offenem Menü öffnet derselbe Punkt eine Seite "Info"."""
    entries = [(t, 300, 500 + 150 * i) for i, t in enumerate(NEW_ACCOUNT_MENU)]
    game.add(
        "menu", [*entries, *game.screens["overview"]["texts"]], {(1006, 1830): "info", (300, 500): "events"}
    )
    game.add("info", [("Info", 540, 100)])


@pytest.mark.parametrize("task", ["post", "freunde"])
def test_missing_menu_entry_is_skipped(game, tmp_path, task):
    new_account(game)
    with pytest.raises(NotAvailable, match="noch nicht freigeschaltet"):
        run(game, tmp_path, task)
    assert run_tasks(game.bot(tmp_path), [task]) == []


def test_open_menu_is_not_tapped_again(game, tmp_path):
    new_account(game)
    game.state = "menu"
    game.bot(tmp_path).open_menu("Events")
    assert game.state == "events"
    assert ("menu", 990, 1840) not in game.taps


def test_open_menu_is_no_overview(game, tmp_path):
    new_account(game)
    game.state = "menu"
    game.bot(tmp_path).goto_overview()
    assert game.state == "overview"


def test_lost_tap_is_repeated(game, tmp_path):
    lost = [1]

    def progress():
        if lost[0]:
            lost[0] -= 1
        else:
            game.state = "progress"

    game.screens["overview"]["actions"][(90, 1830)] = progress
    game.add("progress", [("AFK Rewards", 540, 300)])
    run(game, tmp_path, "belohnungen")
    assert game.taps[:2] == [("overview", 90, 1830)] * 2


def test_short_afk_label_of_new_accounts(game, tmp_path):
    game.add("overview", [("AFK", 97, 1859), ("Battle Modes", 463, 1890), ("Mystical", 310, 1877)])
    assert game.bot(tmp_path).look().is_overview()


def bar_with(label):
    """Menüleiste der Hauptansicht mit anderem Text unten links."""
    return ([(label, 85, 1860)] if label else []) + [t for t in OVERVIEW if t[0] != "AFK Progress"]


@pytest.mark.parametrize("label", ["Auto Progr...", "Auto Progress", "Auto"])
def test_auto_progress_is_the_overview(game, tmp_path, label):
    """Läuft Auto Battle im Hintergrund, steht unten links "Auto Progress" statt "AFK Progress"."""
    game.add("overview", bar_with(label))
    game.bot(tmp_path).goto_overview()
    assert game.popup is None and game.starts == 0


def test_unreadable_label_is_overview_after_exit_question(game, tmp_path):
    """Kommt nach "Zurück" die Frage nach dem Beenden, ist es die Hauptansicht."""
    game.add("overview", bar_with(""))
    game.bot(tmp_path).goto_overview()
    assert game.starts == 0
    assert game.confirmed == []


def test_rewards_while_auto_battle_runs(game, tmp_path):
    """Hinter "Auto Progress" kann der Kampf stecken. Erst abschalten, dann die Truhe holen."""
    game.add("overview", bar_with("Auto Progr..."), {(90, 1830): "fight"})
    fight = [("AFK Stage 20", 553, 65), ("89s", 1012, 73), ("Auto", 948, 1140), ("Progress", 948, 1184)]

    def off():
        game.state = "overview"
        game.add("overview", OVERVIEW, {(90, 1830): "progress"})

    game.add("fight", fight, {(540, 960): lambda: game.ask("Turn off Auto Battle mode?", then=off)})
    game.add("progress", [("AFK Rewards", 540, 300)])
    bot = game.bot(tmp_path)
    TASKS["belohnungen"][1](bot)
    assert "Auto Battle für die AFK-Belohnungen abgeschaltet" in bot.notes
    assert ("fight", 520, 1420) not in game.taps
    assert ("progress", 520, 1420) in game.taps


def test_word_unlock_on_opened_screen_is_no_lock(game, tmp_path):
    """Der offene Bildschirm mit der Truhe enthielt "Unlock", der Bot brach deshalb ab (22.12.2026)."""
    texts = [("Unlock", 757, 760), ("Battle", 538, 1603), ("Resonating Hall", 538, 1842)]
    game.add("progress", texts, {(520, 1420): "reward"})
    game.add("reward", [("Tap to close", 540, 1750)], {(540, 1750): "progress"})
    bot = game.bot(tmp_path)
    TASKS["belohnungen"][1](bot)
    assert ("progress", 520, 1420) in game.taps
    assert "AFK-Belohnungen abgeholt" in bot.notes


@pytest.mark.parametrize(("time", "collected"), [("00:00:02", True), ("00:07:42", False)])
def test_chest_time_shows_that_rewards_were_collected(game, tmp_path, time, collected):
    """Im echten Spiel kam kein "Tap to close", die Zeit unter der Truhe stand danach auf 00:00:02."""
    game.add("progress", [(time, 540, 1500), ("Resonating Hall", 539, 1842)])
    bot = game.bot(tmp_path)
    TASKS["belohnungen"][1](bot)
    assert ("AFK-Belohnungen abgeholt" in bot.notes) == collected
    # Noch einmal tippt der Bot nur, wenn die Zeit weiterläuft, der erste Tipp also nicht ankam.
    assert game.taps.count(("progress", 520, 1420)) == (1 if collected else 2)


def test_chest_is_collected_only_once(game, tmp_path):
    """Im echten Spiel holte der Bot die Truhe dreimal hintereinander ab (23.12.2026)."""
    time = ["05:12:40"]
    game.add("progress", [], {(520, 1420): lambda: time.__setitem__(0, "00:00:01")})
    game.screens["progress"]["texts"] = lambda: [(time[0], 540, 1500), ("Resonating Hall", 539, 1842)]
    bot = game.bot(tmp_path)
    TASKS["belohnungen"][1](bot)
    assert game.taps.count(("progress", 520, 1420)) == 1
    assert "AFK-Belohnungen abgeholt" in bot.notes


def test_unreadable_reward_window_is_not_tapped_again(game, tmp_path):
    game.add("progress", [("Resonating Hall", 539, 1842)], {(520, 1420): "reward"})
    game.add("reward", [("AFK Rewards", 540, 300)])
    TASKS["belohnungen"][1](game.bot(tmp_path))
    assert ("reward", 520, 1420) not in game.taps
    assert game.taps.count(("progress", 520, 1420)) == 1


def test_unseen_reward_leaves_a_picture(game, tmp_path):
    game.add("progress", [("Resonating Hall", 538, 1842)])
    TASKS["belohnungen"][1](game.bot(tmp_path))
    assert list((tmp_path / "debug").glob("*truhe.png"))


def test_missing_mode_and_guild_are_skipped(game, tmp_path):
    game.add("modes", [("AFK Stages", 500, 600)])
    with pytest.raises(NotAvailable):
        run(game, tmp_path, "arena")
    game.state = "overview"
    game.screens["overview"]["texts"] = [t for t in game.screens["overview"]["texts"] if t[0] != "Guild"]
    with pytest.raises(NotAvailable):
        run(game, tmp_path, "gilde")


def quest_screen(points):
    """Texte wie im echten Spiel: links die Punkte, darunter die Schwellen."""
    return [
        ("Daily Quests", 218, 67), (str(points), 71, 200),
        ("20", 222, 279), ("40", 372, 280), ("60", 518, 280), ("80", 665, 280),
        ("100", 950, 291), ("100", 897, 358), ("20", 138, 614), ("0/1", 985, 767),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("points", "expected"),
    [(0, []), (20, [222]), (60, [222, 372, 518]), (100, [222, 372, 518, 665, 897])],
)
def test_only_reached_quest_rewards_are_tapped(game, tmp_path, points, expected):
    game.add("quests", quest_screen(points))
    run(game, tmp_path, "quests")
    assert [x for state, x, y in game.taps if state == "quests" and y == 180] == expected


def test_quest_points_are_read_after_claiming(game, tmp_path):
    points = [0]
    game.add("quests", [], {(849, 1521): lambda: points.__setitem__(0, 20)})
    game.screens["quests"]["texts"] = lambda: [
        *quest_screen(points[0]), *([] if points[0] else [("Quick Claim", 849, 1521)])
    ]  # fmt: skip
    run(game, tmp_path, "quests")
    assert ("quests", 222, 180) in game.taps


def flips(game, keys, step=30):
    """Lucky Flip wie auf dem Bild vom 30.12.2026. Jeder Tipp verbraucht step Schlüssel."""
    left = [keys]
    game.add("quests", [("Daily Quests", 218, 67), ("Lucky Flip", 514, 1891)], {(514, 1891): "flip"})
    game.add("flip", [], {(539, 1595): lambda: left.__setitem__(0, max(left[0] - step, 0))})
    game.screens["flip"]["texts"] = lambda: [
        ("LuckyFlip", 193, 74), ("Progress: 0/100", 555, 1439), ("Tap to Use Keys", 539, 1595),
        (f"Remaining:{left[0]}", 533, 1651), ("Lucky Flip", 514, 1891),
    ]  # fmt: skip
    return left


def test_uses_all_lucky_keys(game, tmp_path):
    left = flips(game, 80)
    run(game, tmp_path, "quests")
    assert left == [0]
    assert "80 Schlüssel bei Lucky Flip benutzt" in game.bots[-1].notes


@pytest.mark.parametrize(("keys", "step", "taps"), [(0, 30, 0), (80, 0, 1)])
def test_lucky_flip_stops(game, tmp_path, keys, step, taps):
    flips(game, keys, step)
    run(game, tmp_path, "quests")
    assert len([t for t in game.taps if t[0] == "flip"]) == taps


def test_finished_lucky_flip_is_no_problem(game, tmp_path):
    """Texte vom 01.01.2027: Alle Karten sind auf der höchsten Stufe, Schlüssel gibt es keine mehr."""
    flips(game, 0)
    game.screens["flip"]["texts"] = [("Lucky Flip", 197, 74), ("All Blessings are maxed out!", 632, 1606)]
    run(game, tmp_path, "quests")
    assert not [n for n in game.bots[-1].notes if "Lucky Flip" in n]


def test_lucky_flip_leaves_choices_to_the_human(game, tmp_path):
    flips(game, 80)
    game.add("choice", [("Faction Wish", 540, 600)], {(540, 600): lambda: pytest.fail("Ausgewählt!")})
    game.screens["flip"]["actions"][(539, 1595)] = "choice"
    run(game, tmp_path, "quests")
    assert "möchte eine Auswahl" in game.bots[-1].notes[-1]
    assert list((tmp_path / "debug").glob("*_lucky_flip.png"))


# ---- Zweite Prüfung ----


def test_unknown_popup_before_fight_is_an_error(game, tmp_path):
    stages(game, ["win"])
    fight = game.screens["prep"]["actions"][(897, 1789)]
    answers = [fight, lambda: game.ask("Some new question")]
    game.screens["prep"]["actions"][(897, 1789)] = lambda: answers.pop(0)()
    bot = game.bot(tmp_path)
    with pytest.raises(BotError, match="unbekanntes Popup"):
        TASKS["saison_stages"][1](bot)
    assert bot.notes == ["1 Stages geschafft"]


def test_unknown_popup_in_arena_is_an_error(game, tmp_path):
    arena(game, 3)
    game.screens["arena"]["actions"][(540, 1700)] = lambda: game.ask("Some new question")
    with pytest.raises(BotError, match="unbekanntes Popup"):
        run(game, tmp_path, "arena")


def test_repeating_popup_ends_dream_realm(game, tmp_path):
    game.add("modes", [("Dream Realm", 500, 600)], {(500, 600): "dr"})
    game.add("dr", [("Battle", 550, 1790)], {(550, 1790): lambda: game.ask("Some new question")})
    with pytest.raises(BotError, match="immer wieder"):
        run(game, tmp_path, "dream_realm", dream_realm={"max_kaempfe": 9})


@pytest.mark.parametrize("hint", [[], [("Unlocks at Stage 100", 540, 900)]])
def test_locked_button_in_bar_is_skipped(game, tmp_path, hint):
    game.add("quests", [("Daily Quests", 218, 67)])
    game.screens["overview"]["actions"][(769, 1850)] = lambda: game.screens["overview"]["texts"].extend(hint)
    with pytest.raises(NotAvailable):
        run(game, tmp_path, "gilde")


def test_stage_button_needs_the_right_screen(game, tmp_path):
    log = stages(game, ["win"])
    game.screens["afk"]["texts"].append(("$4.99", 540, 1600))
    with pytest.raises(BotError, match="anders aus"):
        run(game, tmp_path, "stages")
    assert log == []


# ---- "Battle Modes" eines neuen Kontos, Texte aus dem echten Spiel ----

LOCKED_MODES = [
    ("Battle Modes", 227, 91), ("AFK Stage", 192, 679),
    ("Reach AFK Progress", 540, 555), ("80", 541, 581), ("Honor Duel", 537, 676),
    ("Reach AFK Progress", 885, 555), ("40", 886, 581), ("Dream Realm", 883, 676),
    ("Reach AFK Progress", 195, 1096), ("20", 195, 1122), ("Arena", 191, 1219),
    ("Coming Soon", 162, 1370), ("Events", 940, 1666),
    ("Mystical", 312, 1875), ("Resonating", 615, 1877), ("Battle Modes", 464, 1888), ("Guild", 769, 1888),
]  # fmt: skip


def test_battle_modes_with_bar_is_no_overview(game, tmp_path):
    game.add("modes", LOCKED_MODES)
    game.state = "modes"
    bot = game.bot(tmp_path)
    assert not bot.look().is_overview()
    bot.goto_overview()
    assert game.state == "overview"


@pytest.mark.parametrize(("task", "progress"), [("dream_realm", 40), ("arena", 20)])
def test_locked_mode_names_needed_progress(game, tmp_path, task, progress):
    game.add("modes", LOCKED_MODES)
    with pytest.raises(NotAvailable, match=f"nötig: AFK Progress {progress}$"):
        run(game, tmp_path, task)
    assert [t for t in game.taps if t[0] == "modes"] == []


def test_open_mode_next_to_locked_ones_is_opened(game, tmp_path):
    game.add("modes", LOCKED_MODES, {(192, 679): "afk"})
    game.add("afk", [("AFK Stage", 540, 100)])
    game.bot(tmp_path).open_battle_mode("AFK Stages", "AFK Stage")
    assert game.state == "afk"


# ---- Erste Kämpfe eines neuen Kontos, Texte aus dem echten Spiel ----


def new_account_stages(game, results):
    log = stages(game, results)
    prep = game.screens["prep"]
    prep["texts"] = [("AFK Stage 2", 549, 66), ("Auto Battle", 418, 1786), ("Battle", 850, 1789)]
    prep["actions"] = {(850, 1789): prep["actions"][(897, 1789)]}
    return log


def test_new_account_fights_without_records(game, tmp_path):
    log = new_account_stages(game, ["win", "loss", "win", "loss", "loss"])
    run(game, tmp_path, "stages", kampf={"aufstellungen": 5, "versuche": 2})
    assert log == ["afk", "win", "loss", "win", "loss", "loss"]


@pytest.mark.parametrize("before", ["enter", "next_stage"])
def test_guide_card_is_closed(game, tmp_path, before):
    log = new_account_stages(game, ["win", "loss"])
    text = [("Elite Gruglin", 509, 1103), ("Guide entry unlocked. Earned  x30", 519, 1579)]
    # Im echten Spiel schloss "Zurück" die Karte auf Seite 1/2 nicht (29.12.2026).
    game.add("card", [*text, ("-1/2-", 529, 1496)], {(926, 1094): "last_card"})
    game.add("last_card", [*text, ("-2/2-", 529, 1496)])
    plain_back = game.back

    def back():
        if game.state == "last_card":
            game.state = "prep"
        elif game.state != "card":
            plain_back()

    game.back = back
    if before == "enter":
        enter = game.screens["afk"]["actions"][(800, 1610)]
        game.screens["afk"]["actions"][(800, 1610)] = lambda: (enter(), setattr(game, "state", "card"))
    else:
        game.screens["win"]["actions"][(750, 1800)] = "card"
    run(game, tmp_path, "stages", kampf={"aufstellungen": 0, "versuche": 1})
    assert log == ["afk", "win", "loss"]
    assert [t for t in game.taps if "card" in t[0]] == [("card", 926, 1094)]


def test_guide_card_does_not_restart_the_game(game, tmp_path):
    text = [("Guide entry unlocked. Earned x30", 519, 1579)]
    game.add("card", [*text, ("-1/2-", 529, 1496)], {(926, 1094): "last_card"})
    game.add("last_card", [*text, ("-2/2-", 529, 1496)])
    game.state, plain_back = "card", game.back
    game.back = lambda: None if game.state == "card" else plain_back()
    game.bot(tmp_path).goto_overview()
    assert (game.state, game.starts) == ("overview", 0)


def test_many_guide_pages_do_not_use_up_the_waiting_time(game, tmp_path):
    """Fünf Seiten vor einer Stage, und auf einem langsamen PC dauert jede einige Sekunden (29.12.2026)."""
    game.add("prep", [("Auto Battle", 418, 1786), ("Battle", 850, 1789)])
    for page in range(1, 6):
        lines = [("Guide entry unlocked. Earned x30", 519, 1579), (f"-{page}/5-", 540, 1496)]
        game.add(f"card{page}", lines, {(926, 1094): f"card{page + 1}"})
    game.state = "card1"
    game.back = lambda: setattr(game, "state", "prep")
    plain = game.screenshot

    def slow():
        game.now += 8
        return plain()

    game.screenshot = slow
    assert stage_task._waitready(game.bot(tmp_path), timeout=10)


def test_guild_advert_is_left_without_a_restart(game, tmp_path):
    game.add("advert", [("Find Your Place", 536, 225), ("Go", 538, 1619)], {(538, 1619): "guilds"})
    game.add("guilds", [("Join", 800, 600)], {(800, 600): lambda: pytest.fail("Gilde beigetreten!")})
    plain = game.back
    game.back = lambda: None if game.state == "advert" else plain()
    game.state = "advert"
    game.bot(tmp_path).goto_overview()
    assert (game.state, game.starts) == ("overview", 0)


@pytest.mark.parametrize(("locked", "taps"), [(True, 1), (False, 3)])
def test_locked_button_is_tapped_only_once(game, tmp_path, locked, taps):
    """An der gesperrten Gilde wartete der Bot über eine Minute (29.12.2026)."""
    game.screens["overview"]["actions"][(769, 1850)] = lambda: None
    plain = game.screenshot

    def screenshot():
        image = plain()
        image[1770:1870, 730:810] = 60 if locked else 230
        return image

    game.screenshot = screenshot
    with pytest.raises(NotAvailable):
        run(game, tmp_path, "gilde")
    assert len([t for t in game.taps if t[1:] == (769, 1850)]) == taps


# ---- Kontoseite: dort stehen "Log Out" und "Delete Account" ----

ACCOUNT_PAGE = [
    ("< User Center", 124, 33), ("Contact Support", 227, 792), ("Delete Account", 218, 877),
    ("Switch Accounts", 539, 1002), ("Log Out", 540, 1109),
]  # fmt: skip


@pytest.mark.parametrize("running", [True, False])
def test_account_page_is_left_without_tapping(game, tmp_path, running):
    game.add("account", ACCOUNT_PAGE)
    game.state, game.running = "account", running
    game.bot(tmp_path).goto_overview()
    assert game.state == "overview"
    assert game.taps == []


def test_stuck_account_page_is_an_error(game, tmp_path):
    game.add("account", ACCOUNT_PAGE)
    game.state = "account"
    game.back = lambda: None
    with pytest.raises(BotError, match="Kontoseite"):
        game.bot(tmp_path).look()
    assert game.taps == []


# ---- Kampfende eines neuen Kontos, Siegbildschirm aus dem echten Spiel ----

# So liest die Texterkennung den Bildschirm: Vom Schriftzug "VICTORY" bleibt nur "ORY".
REAL_VICTORY = [
    ("M", 883, 113), ("ORY", 806, 370), ("AFK RewardIncreased", 554, 1241), ("AFK Progress", 191, 1322),
    ("4", 524, 1318), ("5", 643, 1317), ("Battle", 748, 1801), ("1905", 752, 1858),
]  # fmt: skip
STOP_AT_DEFEAT = {"bei_niederlage_aufhoeren": True}


def real_ends(game, results, defeat):
    log = new_account_stages(game, results)
    game.add("win", REAL_VICTORY, {(748, 1801): "prep"})
    game.add("loss", defeat, {(750, 1800): lambda: log.append("nochmal")})
    return log


@pytest.mark.parametrize(
    "defeat",
    [
        [("DEFEAT", 540, 300), ("Battle", 750, 1800)],
        [("EAT", 700, 300), ("Battle", 750, 1800)],  # Schriftzug nicht lesbar
        [("Retry", 750, 1800)],
        [("Power Up", 300, 1500)],
    ],
)
def test_fights_on_after_victory_and_stops_at_first_defeat(game, tmp_path, defeat):
    log = real_ends(game, ["win", "win", "win", "loss", "win"], defeat)
    bot = game.bot(tmp_path, kampf=STOP_AT_DEFEAT)
    TASKS["stages"][1](bot)
    assert log == ["afk", "win", "win", "win", "loss"]
    assert [t for t in game.taps if t[0] == "loss"] == []
    assert bot.notes == ["Niederlage, höre wie eingestellt auf", "3 Stages geschafft"]


def test_default_still_retries_after_defeat(game, tmp_path):
    log = stages(game, ["loss", "win", "end"])
    game.add("win", REAL_VICTORY, {(748, 1801): "prep"})
    run(game, tmp_path, "stages")
    assert log == ["afk", "loss", "win", "end"]


def test_short_misreading_of_the_bar_does_not_count_as_opened(game, tmp_path):
    """Beim Tippen war "AFK" einmal nicht lesbar, die Hauptansicht blieb aber offen."""
    texts = game.screens["overview"]["texts"]
    taps, blind = [], [0]

    def tap():
        taps.append(1)
        if len(taps) == 1:
            blind[0] = 1
        else:
            game.state = "modes"

    def read():
        if blind[0]:
            blind[0] -= 1
            return [t for t in texts if "AFK" not in t[0]]
        return texts

    game.screens["overview"]["texts"] = read
    game.screens["overview"]["actions"][(460, 1830)] = tap
    game.add("modes", [("AFK Stage", 192, 679)], {(192, 679): "afk"})
    game.add("afk", [("Resonating Hall", 540, 1850)])
    game.bot(tmp_path).open_battle_mode("AFK Stage")
    assert (game.state, len(taps)) == ("afk", 2)


# ---- "Auto Battle" des Spiels, Bildschirme aus dem echten Spiel ----

AUTO = {"auto_battle": True, "bei_niederlage_aufhoeren": True}
TURN_OFF = "Turn off Auto Battle mode? Current AFK Progress: 11"


class AutoBattle:
    """Das Spiel gewinnt von allein, bis die Zeit für die letzte Stage vorbei ist."""

    def __init__(self, game, first=11, last=14, defeat=None, unlocked=True):
        self.log = new_account_stages(game, [])
        self.game, self.first, self.last, self.unlocked = game, first, last, unlocked
        self.started = None
        self.defeat = defeat or [("DEFEAT", 540, 300)]
        prep = game.screens["prep"]
        prep["texts"] = [(f"AFK Stage {first}", 549, 66), ("Auto Battle", 416, 1784), ("Battle", 849, 1786)]
        prep["actions"][(416, 1784)] = self.start
        game.add("auto", [], {(540, 960): lambda: game.ask(TURN_OFF, then=self.off)})
        game.screens["auto"]["texts"] = self.texts
        game.add("ende", self.defeat)
        plain = game.screenshot

        def screenshot():
            image = plain()
            if game.state == "prep" and not game.popup:
                image[1710:1860, 210:630] = 243 if self.unlocked else 181
            return image

        game.screenshot = screenshot

    def start(self):
        self.log.append("auto")
        self.started, self.game.state = self.game.now, "auto"

    def off(self):
        self.log.append("aus")
        self.game.state = "prep"

    def texts(self):
        stage = self.first + int((self.game.now - self.started) // 40)
        if stage > self.last:
            self.game.state = "ende"
            return self.defeat
        return [(f"AFK Stage {stage}", 553, 65), ("89s", 1012, 73), ("Auto", 948, 1140),
                ("Progress", 948, 1184), ("Auto Battling...", 526, 1776)]  # fmt: skip


def run_auto(game, tmp_path, **kampf):
    bot = game.bot(tmp_path, kampf=AUTO | kampf)
    TASKS["stages"][1](bot)
    return bot


def test_auto_battle_runs_until_defeat(game, tmp_path):
    fight = AutoBattle(game)
    bot = run_auto(game, tmp_path)
    assert fight.log == ["afk", "auto"]
    assert "3 Stages geschafft" in bot.notes
    assert [t for t in game.taps if t[0] in ("auto", "ende")] == []


@pytest.mark.parametrize("end", [[("Unbekannt", 540, 900)], OVERVIEW])
def test_auto_battle_stops_soon_on_unknown_screen(game, tmp_path, end):
    """Auch wenn jemand das Spiel danach selbst weiterbedient, wartet der Bot nicht ewig."""
    fight = AutoBattle(game, last=12, defeat=end)
    before = game.now
    bot = run_auto(game, tmp_path)
    assert fight.log == ["afk", "auto"]
    assert "1 Stages geschafft" in bot.notes
    assert game.now - before < 180
    assert [t for t in game.taps if t[0] == "ende"] == []


def test_running_battle_without_auto_label_is_watched(game, tmp_path):
    """Nach dem Abschalten von Hand läuft der Kampf noch weiter, oben rechts zählt die Zeit."""
    fight = AutoBattle(game, last=11)
    plain = fight.texts
    game.screens["auto"]["texts"] = lambda: [t for t in plain() if not t[0].startswith(("Auto", "Prog"))]
    run_auto(game, tmp_path)
    assert game.state != "auto"


def test_auto_battle_end_on_formation_screen(game, tmp_path):
    fight = AutoBattle(game, last=12)
    game.screens["ende"]["texts"] = game.screens["prep"]["texts"]
    assert "1 Stages geschafft" in run_auto(game, tmp_path).notes
    assert fight.log == ["afk", "auto"]


def test_locked_auto_battle_is_not_tapped(game, tmp_path):
    fight = AutoBattle(game, unlocked=False)
    game.screens["prep"]["actions"][(850, 1789)] = lambda: setattr(game, "state", "ende")
    run_auto(game, tmp_path)
    assert fight.log == ["afk"]


def test_auto_battle_is_off_by_default(game, tmp_path):
    fight = AutoBattle(game)
    game.screens["prep"]["actions"][(850, 1789)] = lambda: setattr(game, "state", "ende")
    run_auto(game, tmp_path, auto_battle=False)
    assert fight.log == ["afk"]


def test_question_to_turn_auto_battle_off_is_declined(game, tmp_path):
    fight = AutoBattle(game)
    start = fight.start
    game.screens["prep"]["actions"][(416, 1784)] = lambda: (start(), game.ask(TURN_OFF, then=fight.off))
    run_auto(game, tmp_path)
    assert fight.log == ["afk", "auto"]
    assert game.confirmed == []


def test_auto_battle_is_turned_off_when_time_is_up(game, tmp_path):
    fight = AutoBattle(game, last=999)
    run_auto(game, tmp_path, max_minuten=5)
    assert fight.log == ["afk", "auto", "aus"]


def test_frozen_auto_battle_is_noticed(game, tmp_path):
    """Am 30.12.2026 stand das Spiel 30 Minuten mit "Auto Battling..." still, ohne dass ein Kampf lief."""
    fight = AutoBattle(game, last=999)
    plain = fight.texts

    def texts():
        return [("Auto Battling...", 526, 1776)] if game.now - fight.started > 90 else plain()

    game.screens["auto"]["texts"] = texts
    before = game.now
    bot = run_auto(game, tmp_path)
    assert game.now - before < 400
    assert "2 Stages geschafft" in bot.notes
    assert "Das Spiel hing bei Auto Battle fest" in bot.notes
    assert "aus" not in fight.log


def test_short_fights_are_no_frozen_game(game, tmp_path, monkeypatch):
    """Im Turm las er immer nur das Bild nach dem Sieg und brach auf Stockwerk 37 ab (31.12.2026)."""
    fight = AutoBattle(game, first=28, last=40)
    plain = fight.texts

    def texts():
        found = plain()
        if game.state == "ende":
            return found
        victory = [("azzling", 793, 1579), ("DPS", 743, 1669), ("Auto Battling...", 526, 1776)]
        return [(f"Tower of Eternity - Floor {found[0][0].split()[-1]}", 553, 62), *victory]

    game.screens["auto"]["texts"] = texts
    phase = [0]

    def fighting(_screen):
        phase[0] += 1
        return phase[0] % 3 != 0

    monkeypatch.setattr(stage_task.speed, "fighting", fighting)
    bot = run_auto(game, tmp_path)
    assert "12 Stages geschafft" in bot.notes
    assert "Das Spiel hing bei Auto Battle fest" not in bot.notes


def test_auto_battle_turned_off_by_hand_goes_on_after_victory(game, tmp_path):
    fight = AutoBattle(game, last=11, defeat=REAL_VICTORY)

    def next_stage():
        fight.first, fight.last, fight.defeat = 12, 13, [("DEFEAT", 540, 300)]
        game.add("ende", fight.defeat)
        game.screens["prep"]["texts"][0] = ("AFK Stage 12", 549, 66)
        game.state = "prep"

    game.screens["ende"]["actions"][(748, 1801)] = next_stage
    bot = run_auto(game, tmp_path)
    assert fight.log == ["afk", "auto", "auto"]
    assert "2 Stages geschafft" in bot.notes


@pytest.mark.parametrize(
    "defeat", [[("Retry", 750, 1800)], [("DEFEAT", 540, 300)], [("Power Up", 300, 1500)]]
)
def test_formations_are_tried_after_auto_battle_is_lost(game, tmp_path, defeat):
    """Soll der Bot nicht aufhören, muss er den Bildschirm der Niederlage selbst verlassen."""
    fight = AutoBattle(game, last=11, defeat=defeat)
    prep = game.screens["prep"]
    prep["texts"].append(("Records", 297, 1828))
    prep["actions"][(297, 1828)] = "records"
    prep["actions"][(850, 1789)] = lambda: (fight.log.append("kampf"), setattr(game, "state", "ende"))
    game.screens["ende"]["actions"][(750, 1800)] = "prep"
    plain_back = game.back
    game.back = lambda: setattr(game, "state", "prep") if game.state == "ende" else plain_back()
    run_auto(game, tmp_path, bei_niederlage_aufhoeren=False, aufstellungen=1, versuche=1)
    assert fight.log == ["afk", "auto", "kampf", "copy", "kampf"]


def test_auto_battle_stops_at_the_goal(game, tmp_path):
    from afkbot.tasks import stages

    fight = AutoBattle(game, first=23, last=99)
    bot = game.bot(tmp_path, kampf=AUTO)
    stages.open_afk_formation(bot)
    assert stages.push(bot, "AFK Stages", goal=8) == 8
    assert fight.log == ["afk", "auto", "aus"]


def test_misread_stage_numbers_are_ignored(game, tmp_path):
    """Aus Stage 43 wurde einmal 431, im Zeugnis standen deshalb 449 Siege (23.12.2026)."""
    fight = AutoBattle(game, first=41, last=45)
    plain = fight.texts

    def texts():
        lines = plain()
        return [("AFK Stage 431", 553, 65), *lines[1:]] if lines[0][0] == "AFK Stage 43" else lines

    game.screens["auto"]["texts"] = texts
    assert "4 Stages geschafft" in run_auto(game, tmp_path).notes


def test_cutscene_is_skipped_on_the_way_back(game, tmp_path):
    """Nach einem Kampf lief eine Zwischenszene, der Bot startete das Spiel neu (25.12.2026)."""
    question = "Are you sure you want to skip this part of the story line?"
    game.add(
        "scene",
        [("Skip", 997, 1851)],
        {(997, 1851): lambda: game.ask(question, then=lambda: setattr(game, "state", "overview"))},
    )
    plain = game.back
    game.back = lambda: None if game.state == "scene" else plain()
    game.state = "scene"
    game.bot(tmp_path, ablauf={"neustart_erlaubt": False}).goto_overview()
    assert game.state == "overview"


def test_two_looks_in_a_row_read_once(game, tmp_path):
    reads = []
    plain = game.read
    game.read = lambda image: reads.append(1) or plain(image)
    bot = game.bot(tmp_path)
    assert bot.look() is bot.look()
    for change in (lambda: bot.sleep(1), lambda: bot.tap((5, 5), wait=0), lambda: bot.back(wait=0)):
        before = len(reads)
        change()
        bot.look()
        assert len(reads) == before + 1


def test_request_for_a_rating_is_closed(game, tmp_path):
    game.add("rate", [("Rate Us", 536, 767), ("Enjoying our game? Rate us!", 500, 933), ("Next Time", 351, 1243),
                      ("Confirm", 725, 1243)], {(351, 1243): "overview", (725, 1243): lambda: pytest.fail("!")})  # fmt: skip
    game.state = "rate"
    bot = game.bot(tmp_path)
    assert bot.handle_popup() is PopupResult.DECLINED
    assert game.state == "overview"
    assert not (tmp_path / "debug").exists()


def test_learning_pictures_are_taken_only_once(game, tmp_path):
    """Fynkenflug, 30.12.2026: Bei jedem Geschenk entstand ein neues Bild. Eins genügt."""
    bot = game.bot(tmp_path)
    for _ in range(3):
        bot.save_once("geschenk")
        bot.save_debug("fehler_x")
        bot.sleep(1)
    names = [p.name for p in (tmp_path / "debug").glob("*.png")]
    assert sum("geschenk" in n for n in names) == 1
    assert sum("fehler_x" in n for n in names) == 3
