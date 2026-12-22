import pytest

from afkbot.errors import BotError, NotAvailable
from afkbot.runner import Run
from afkbot.tasks import TASKS
from afkbot.tasks.open_quests import RULES, classify, open_quests


def row(y, title, button="Go", progress="0/1"):
    """Eine Zeile der Questliste. Die Texte sind angenommen, die Lage ist aus dem Spiel."""
    return [("20", 137, y + 15), (title, 420, y - 127), (progress, 985, y - 122), (button, 861, y)]


def quest_list(game, *rows, actions=None):
    texts = [("Daily Quests", 218, 67), ("0", 71, 200), *(t for r in rows for t in r)]
    game.add("quests", texts, actions)


@pytest.fixture
def done(monkeypatch):
    """Ersetzt die startbaren Aufgaben und merkt sich, welche liefen."""
    calls = []
    for name in {task for _, task in RULES if task}:
        monkeypatch.setitem(TASKS, name, (name, lambda bot, name=name: calls.append(name)))
    return calls


@pytest.mark.parametrize(("text", "task"), [
    ("Complete 1 Dream Realm battle", "dream_realm"), ("Challenge the Arena once", "arena"),
    ("Challenge the Supreme Arena once", None), ("Send gifts to friends", "freunde"),
    ("Claim AFK Rewards 2 times", "belohnungen"), ("Challenge AFK Stages", "stages"),
    ("Level up heroes 3 times", "leveln"), ("Spend 100 Diamonds in the Arena store", None),
    ("Summon 1 hero", None),
])  # fmt: skip
def test_classify(text, task):
    assert classify(text).task == task


def test_only_open_quests_are_read(game, tmp_path):
    quest_list(
        game,
        row(600, "Claim AFK Rewards", "Claim"),
        row(780, "Send gifts to friends"),
        row(960, "Login", "Claimed"),
    )
    game.state = "quests"
    assert [q.text for q in open_quests(game.bot(tmp_path).look())] == ["Send gifts to friends"]


def test_starts_each_allowed_task_once_and_never_taps_go(game, tmp_path, done):
    quest_list(game, row(600, "Send gifts to friends"), row(780, "Receive gifts from friends"),
               row(960, "Level up heroes 3 times"), row(1140, "Pet the squirrel"), row(1320, "Summon 1 hero"))  # fmt: skip
    bot = game.bot(tmp_path)
    TASKS["tagesquests"][1](bot)
    assert done == ["freunde"]
    notes = " | ".join(bot.notes)
    assert "Nicht erlaubt (leveln): Level up heroes 3 times" in notes
    assert "Unbekannte Quest: Pet the squirrel" in notes
    assert "Bitte selbst erledigen: Summon 1 hero" in notes
    assert not [t for t in game.taps if t[0] == "quests" and t[1] == 861]


def test_allowed_tasks_can_be_changed(game, tmp_path, done):
    quest_list(game, row(600, "Level up heroes 3 times"))
    TASKS["tagesquests"][1](game.bot(tmp_path, tagesquests={"erlaubt": ["leveln"]}))
    assert done == ["leveln"]


def test_finished_tasks_are_not_repeated(game, tmp_path, done):
    quest_list(game, row(600, "Send gifts to friends"), row(780, "Read your mail"))
    Run(["freunde", "tagesquests"]).execute(game.bot(tmp_path))
    assert done == ["freunde", "post"]


@pytest.mark.parametrize(
    ("error", "word"), [(BotError("kaputt"), "fehlgeschlagen"), (NotAvailable("zu"), "übersprungen")]
)
def test_one_failing_task_does_not_stop_the_rest(game, tmp_path, done, monkeypatch, error, word):
    def fail(bot):
        raise error

    monkeypatch.setitem(TASKS, "freunde", ("Freunde", fail))
    quest_list(game, row(600, "Send gifts to friends"), row(780, "Read your mail"))
    bot = game.bot(tmp_path)
    TASKS["tagesquests"][1](bot)
    assert done == ["post"]
    assert any(word in note for note in bot.notes)
    assert "freunde" not in bot.done


def test_scrolls_to_the_end_of_the_list(game, tmp_path, done):
    pages = [[row(600, "Send gifts to friends")], [row(600, "Read your mail")]]
    quest_list(game, *pages[0])

    def swipe(*_args):
        if len(pages) > 1:
            pages.pop(0)
            quest_list(game, *pages[0])

    game.swipe = swipe
    TASKS["tagesquests"][1](game.bot(tmp_path))
    assert done == ["freunde", "post"]


def test_wrong_screen_is_reported(game, tmp_path, done):
    game.add("quests", [("Something else", 540, 100)])
    with pytest.raises(BotError, match="Tagesquests"):
        TASKS["tagesquests"][1](game.bot(tmp_path))
    assert done == []


# Alle Texte des Bildschirms "Daily Quests" aus dem echten Spiel (22.12.2026)
REAL_SCREEN = [
    ("Daily Quests", 218, 67), ("Refreshes in: 08:04:52", 899, 50),
    ("20", 71, 200), ("20", 222, 279), ("40", 372, 280), ("60", 518, 280), ("80", 665, 280),
    ("100", 950, 291), ("100", 897, 358),
    ("Complete AFK Challenge x1.", 493, 474), ("1/1", 987, 477), ("Claim", 886, 597), ("20", 138, 614),
    ("Claim Instant AFK Rewards xl.", 523, 762), ("0/1", 985, 767), ("Go", 861, 889), ("20", 137, 904),
    ("Purchase from Emporium xl.", 500, 1054), ("0/1", 985, 1058), ("Go", 860, 1180), ("20", 135, 1195),
    ("Give Favor x1.", 357, 1344), ("0/1", 985, 1348), ("20", 136, 1485), ("Quick Claim", 849, 1521),
    ("Daily Quests", 328, 1660), ("Guild Quests", 862, 1668),
]  # fmt: skip


def test_reads_the_real_quest_screen(game, tmp_path):
    game.add("quests", REAL_SCREEN)
    game.state = "quests"
    found = open_quests(game.bot(tmp_path).look())
    assert [(q.text, q.task) for q in found] == [
        ("Claim Instant AFK Rewards xl.", "belohnungen"),
        ("Purchase from Emporium xl.", None),
    ]


@pytest.mark.parametrize(
    ("text", "task"),
    [("Complete AFK Challenge x1.", "stages"), ("Give Favor x1.", None), ("Claim Favor x1.", None)],
)
def test_real_quest_texts_are_known(text, task):
    quest = classify(text)
    assert (quest.known, quest.task) == (True, task)
