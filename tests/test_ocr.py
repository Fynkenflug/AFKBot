"""Prüft die echte Texterkennung. Schlägt an, wenn ein Update sie verändert."""

import cv2
import numpy as np

from afkbot.vision import Screen, make_ocr_reader


def test_reads_buttons_at_the_right_place():
    image = np.full((1920, 1080, 3), 235, np.uint8)
    for text, x, y in (("Battle Modes", 330, 1890), ("AFK Progress", 20, 1860), ("Guild", 720, 1890)):
        cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_DUPLEX, 1.0, (40, 40, 40), 2, cv2.LINE_AA)
    screen = Screen(image, make_ocr_reader()(image))
    assert screen.is_overview()
    hit = screen.find("Battle Modes")
    assert abs(hit.x - 435) < 25
    assert abs(hit.y - 1880) < 15
