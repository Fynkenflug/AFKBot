"""Schickt nach dem Lauf einen kurzen Bericht über einen Discord-Webhook.

Die Webhook-Adresse ist geheim: Wer sie kennt, kann in den Kanal schreiben.
Sie steht deshalb nur in discord.txt und nie in config.toml, im Log oder auf GitHub.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .errors import BotError
from .runner import Run
from .tasks import TASKS

log = logging.getLogger("afkbot")

WEBHOOK = re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+")
FILE = "discord.txt"
MAX_TEXT = 1900
MAX_PICTURES = 3
MAX_PICTURE_BYTES = 7_000_000


class DiscordError(BotError):
    pass


def load_url(root: Path) -> str | None:
    path = root / FILE
    if not path.is_file():
        return None
    url = path.read_text(encoding="utf-8-sig").strip()
    if not WEBHOOK.fullmatch(url):
        raise DiscordError(f"In {FILE} steht keine gültige Discord-Webhook-Adresse.")
    return url


def save_url(root: Path, url: str) -> None:
    if not WEBHOOK.fullmatch(url.strip()):
        raise DiscordError("Das ist keine Discord-Webhook-Adresse.")
    (root / FILE).write_text(url.strip() + "\n", encoding="utf-8")


def notify(root: Path, text: str, files: list[Path]) -> None:
    """Schickt eine Nachricht, wenn Discord eingerichtet ist. Klappt es nicht, spielt der Bot weiter."""
    try:
        if url := load_url(root):
            send(url, text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…", _sendable(files))
    except (DiscordError, OSError) as error:
        log.warning("Keine Nachricht an Discord: %s", error)


def _sendable(files: list[Path]) -> list[Path]:
    return [p for p in files if p.is_file() and p.stat().st_size <= MAX_PICTURE_BYTES][:MAX_PICTURES]


def report(run: Run, minutes: float) -> str:
    good = sum(r.ok and not r.skipped for r in run.results.values())
    skipped = sum(r.skipped for r in run.results.values())
    failed = [r for r in run.results.values() if not r.ok]
    state = "abgebrochen" if run.aborted else "fertig"
    lines = [f"**AFKBot {state}** nach {minutes:.0f} Minuten: {good} geschafft, {len(failed)} fehlgeschlagen"]
    if skipped:
        lines[0] += f", {skipped} übersprungen"
    if run.aborted:
        lines.append(f"Grund: {run.aborted}")
    for result in run.results.values():
        title = TASKS[result.name][0] if result.name in TASKS else "Spielstart"
        text = "; ".join(filter(None, [result.error, *result.notes]))
        mark = "⏭️" if result.skipped else "✅" if result.ok else "❌"
        again = " (im zweiten Versuch)" if result.ok and result.attempts > 1 else ""
        lines.append(f"{mark} {title}{again}" + (f": {text}" if text else ""))
    if missing := run.open():
        lines.append("Nicht mehr drangekommen: " + ", ".join(missing))
    message = "\n".join(lines)
    return message if len(message) <= MAX_TEXT else message[: MAX_TEXT - 1] + "…"


def pictures(run: Run) -> list[Path]:
    return _sendable([r.picture for r in run.results.values() if not r.ok and r.picture])


def build_body(text: str, files: list[Path]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    payload = json.dumps({"content": text, "allowed_mentions": {"parse": []}}, ensure_ascii=False)
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
        f"Content-Type: application/json\r\n\r\n{payload}\r\n"
    ).encode()
    for i, path in enumerate(files):
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="files[{i}]"; '
            f'filename="fehler_{i + 1}.png"\r\nContent-Type: image/png\r\n\r\n'
        ).encode()
        body += path.read_bytes() + b"\r\n"
    return body + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def send(url: str, text: str, files: list[Path] | None = None, opener=urllib.request.urlopen) -> None:
    body, content_type = build_body(text, files or [])
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": content_type,
            "User-Agent": "AFKBot (https://github.com/Fynkenflug/AFKBot, 1.0)",
        },
    )
    # Fehlermeldungen ohne die Adresse, denn sie landen im Log.
    try:
        with opener(request, timeout=30):
            pass
    except urllib.error.HTTPError as error:
        hint = " Wurde der Webhook gelöscht?" if error.code in (401, 404) else ""
        raise DiscordError(f"Discord hat die Nachricht abgelehnt (Fehler {error.code}).{hint}") from None
    except OSError:
        raise DiscordError("Discord ist nicht erreichbar.") from None
