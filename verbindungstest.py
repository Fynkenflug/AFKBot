"""Verbindungstest: Screenshot aus BlueStacks holen und optional einmal tippen.

Nur Screenshot:      python verbindungstest.py
Screenshot + Tipp:   python verbindungstest.py 540 960
"""
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

# Bei Bedarf anpassen:
ADB_PFAD = r"C:\platform-tools\adb.exe"
GERAET = "127.0.0.1:5555"  # Adresse steht in BlueStacks bei der ADB-Einstellung
BREITE, HOEHE = 1080, 1920


def finde_adb():
    if Path(ADB_PFAD).exists():
        return ADB_PFAD
    adb = shutil.which("adb")
    if adb:
        return adb
    sys.exit(f"ADB nicht gefunden. Pfad oben im Skript anpassen: {ADB_PFAD}")


def adb(*befehl):
    try:
        return subprocess.run([ADB, *befehl], capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        sys.exit("ADB antwortet nicht. Läuft BlueStacks?")


def verbinden():
    adb("connect", GERAET)
    status = adb("-s", GERAET, "get-state")
    if status.stdout.strip() != b"device":
        sys.exit(f"Keine Verbindung zu {GERAET}. Läuft BlueStacks, ist ADB an, stimmt der Port?")
    print("Verbunden mit", GERAET)


def screenshot():
    daten = adb("-s", GERAET, "exec-out", "screencap", "-p").stdout
    bild = cv2.imdecode(np.frombuffer(daten, np.uint8), cv2.IMREAD_COLOR) if daten else None
    if bild is None:
        sys.exit("Screenshot fehlgeschlagen.")
    return bild


def tippen(x, y):
    if adb("-s", GERAET, "shell", "input", "tap", str(x), str(y)).returncode != 0:
        sys.exit("Tippen fehlgeschlagen.")


if __name__ == "__main__":
    if len(sys.argv) not in (1, 3):
        sys.exit(__doc__)
    ADB = finde_adb()
    verbinden()
    bild = screenshot()
    hoehe, breite = bild.shape[:2]
    cv2.imwrite("screenshot.png", bild)
    print(f"screenshot.png gespeichert ({breite}x{hoehe})")
    if (breite, hoehe) != (BREITE, HOEHE):
        print(f"Achtung: Auflösung sollte {BREITE}x{HOEHE} sein.")
    if len(sys.argv) == 3:
        x, y = int(sys.argv[1]), int(sys.argv[2])
        tippen(x, y)
        print(f"Getippt auf {x}, {y}")
