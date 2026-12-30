"""Prüft die echte Texterkennung. Schlägt an, wenn ein Update sie verändert."""

import cv2
import numpy as np

from afkbot.vision import Screen, _calm_engine, make_ocr_reader, threads_for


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
    assert 1 <= threads_for(0) <= 4


def test_known_lines_are_not_read_again():
    image = np.full((1920, 1080, 3), 235, np.uint8)
    for text, y in (("Resonating Hall", 300), ("Level Up", 900), ("Equipment", 1500)):
        cv2.putText(image, text, (300, y), cv2.FONT_HERSHEY_DUPLEX, 1.5, (40, 40, 40), 2, cv2.LINE_AA)
    engine = _calm_engine(1)
    sizes = []
    plain = engine.text_rec.recognizer
    engine.text_rec.recognizer = lambda args: sizes.append(len(args.img)) or plain(args)
    first = engine(image, use_cls=False)
    second = engine(image, use_cls=False)
    assert first.txts == second.txts == ("Resonating Hall", "Level Up", "Equipment")
    assert first.scores == second.scores
    image[840:930] = 235
    cv2.putText(image, "Level Down", (300, 900), cv2.FONT_HERSHEY_DUPLEX, 1.5, (40, 40, 40), 2, cv2.LINE_AA)
    assert engine(image, use_cls=False).txts[1] == "Level Down"
    assert sizes[0] == 3 and sum(sizes[1:]) < 3  # beim zweiten Blick gar nichts, danach nur, was sich änderte
