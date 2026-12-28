import random
import time
import subprocess

def human_like_tap(x: int, y: int, min_delay: float = 0.1, max_delay: float = 0.8, jitter_px: int = 5):
    """
    Führt einen ADB-Tap mit zufälliger Position und variablem Delay aus.
    
    :param x: X-Koordinate des Ziels
    :param y: Y-Koordinate des Ziels
    :param min_delay: Minimale Wartezeit vor dem Klick (Sekunden)
    :param max_delay: Maximale Wartezeit vor dem Klick (Sekunden)
    :param jitter_px: Maximale Pixel-Abweichung in X und Y
    """
    # 1. Zufällige Wartezeit generieren
    delay = random.uniform(min_delay, max_delay)
    time.sleep(delay)
    
    # 2. Zufällige Pixel-Abweichung
    offset_x = random.randint(-jitter_px, jitter_px)
    offset_y = random.randint(-jitter_px, jitter_px)
    
    new_x = x + offset_x
    new_y = y + offset_y
    
    # 3. Klick über ADB senden
    try:
        subprocess.run(
            ["adb", "shell", "input", "tap", str(new_x), str(new_y)],
            check=True
        )
    except Exception as e:
        print(f"Fehler beim Klick bei ({new_x}, {new_y}): {e}")

# Beispiel-Verwendung:
# human_like_tap(500, 1000, min_delay=0.2, max_delay=1.5, jitter_px=8)