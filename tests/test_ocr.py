"""Prüft die echte Texterkennung. Schlägt an, wenn ein Update sie verändert."""

import cv2
import numpy as np
from rapidocr.ch_ppocr_rec.typings import TextRecInput, TextRecOutput

from afkbot.vision import (
    Found,
    Line,
    Screen,
    _calm_engine,
    _KnownTexts,
    changed_bands,
    make_ocr_reader,
    threads_for,
)


def test_reads_buttons_at_the_right_place():
    image = np.full((1920, 1080, 3), 235, np.uint8)
    for text, x, y in (("Battle Modes", 330, 1890), ("AFK Progress", 20, 1860), ("Guild", 720, 1890)):
        cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_DUPLEX, 1.0, (40, 40, 40), 2, cv2.LINE_AA)
    screen = Screen(image, make_ocr_reader()(image))
    assert screen.is_overview()
    hit = screen.find("Battle Modes")
    assert abs(hit.x - 435) < 25
    assert abs(hit.y - 1880) < 15


def test_same_picture_is_read_only_once(monkeypatch):
    image = np.full((1920, 1080, 3), 235, np.uint8)
    cv2.putText(image, "Battle", (300, 900), cv2.FONT_HERSHEY_DUPLEX, 1.5, (40, 40, 40), 2, cv2.LINE_AA)
    read = make_ocr_reader()
    first = read(image)
    first_again = read(image.copy())
    assert first == first_again and first is not first_again
    image[850:950] = 235
    assert read(image) == []


def test_threads():
    assert threads_for(3) == 3
    assert 1 <= threads_for(0) <= 2


def test_known_lines_are_not_read_again():
    """Zeilen zählen nur als bekannt, wenn jeder Punkt gleich ist."""
    seen = []

    def recognizer(args):
        seen.append([int(image[0, 0, 0]) for image in args.img])
        return TextRecOutput(
            txts=tuple(f"Text {n}" for n in seen[-1]), scores=tuple(n / 10 for n in seen[-1])
        )

    known = _KnownTexts(recognizer)
    one, two, three = (np.full((48, 200, 3), n, np.uint8) for n in (1, 2, 3))
    assert known(TextRecInput(img=[one, two])).txts == ("Text 1", "Text 2")
    again = known(TextRecInput(img=[two, three, one.copy(), two]))
    assert again.txts == ("Text 2", "Text 3", "Text 1", "Text 2")
    assert again.scores == (0.2, 0.3, 0.1, 0.2)
    assert known(TextRecInput(img=one)).txts == ("Text 1",)
    assert seen == [[1, 2], [3]]


def test_reading_with_memory_gives_the_same_texts():
    image = np.full((1920, 1080, 3), 235, np.uint8)
    for text, y in (("Resonating Hall", 300), ("Level Up", 900), ("Equipment", 1500)):
        cv2.putText(image, text, (300, y), cv2.FONT_HERSHEY_DUPLEX, 1.5, (40, 40, 40), 2, cv2.LINE_AA)
    engine = _calm_engine(1)
    first = engine(image, use_cls=False)
    second = engine(image, use_cls=False)
    assert first.txts == second.txts == ("Resonating Hall", "Level Up", "Equipment")
    assert first.scores == second.scores
    image[840:930] = 235
    cv2.putText(image, "Level Down", (300, 900), cv2.FONT_HERSHEY_DUPLEX, 1.5, (40, 40, 40), 2, cv2.LINE_AA)
    assert engine(image, use_cls=False).txts[1] == "Level Down"


def test_only_the_changed_part_is_read_again():
    """Das Ergebnis ist dasselbe, als läse er alles neu."""
    image = np.full((1920, 1080, 3), 235, np.uint8)
    for text, y in (("Resonating Hall", 300), ("Level Up", 900), ("Equipment", 1500)):
        cv2.putText(image, text, (300, y), cv2.FONT_HERSHEY_DUPLEX, 1.5, (40, 40, 40), 2, cv2.LINE_AA)
    read = make_ocr_reader()
    read(image)
    image = image.copy()
    image[840:930] = 235
    cv2.putText(image, "Confirm", (500, 900), cv2.FONT_HERSHEY_DUPLEX, 1.5, (40, 40, 40), 2, cv2.LINE_AA)
    part, whole = read(image), make_ocr_reader()(image)
    assert (
        [ln.text for ln in part] == [ln.text for ln in whole] == ["Resonating Hall", "Confirm", "Equipment"]
    )
    assert all(abs(a.x - b.x) < 6 and abs(a.y - b.y) < 6 for a, b in zip(part, whole, strict=True))


def test_changed_bands():
    before = np.zeros((1920, 1080, 3), np.uint8)
    after = before.copy()
    assert changed_bands(before, after, []) == []
    after[500:520, 10:20] = 200
    after[1500:1510, 10:20] = 200
    line = Found(Line("Text", 100, 440), 420, 455)  # ragt in den Streifen hinein
    assert changed_bands(before, after, [line]) == [(411, 569), (1450, 1559)]
    after[100:1700, 5] = 200
    assert changed_bands(before, after, []) == [(0, 1920)]
