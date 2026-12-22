"""Richtet den täglichen Start in der Windows-Aufgabenplanung ein."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from .errors import BotError
from .tasks.hourglass import EVENING_FILE

TASK_NAME = "AFKBot"
EVENING_NAME = "AFKBot-Sanduhr"
EVENING_TIME = "23:50"
EVENING_TASKS = "sanduhr quests"  # danach gleich die Belohnung für die Tagesquest


def parse_time(text: str) -> str:
    match = re.fullmatch(r"([01]?\d|2[0-3])[:.]([0-5]\d)", text.strip())
    if not match:
        raise ValueError(f"{text!r} ist keine Uhrzeit. Beispiel: 06:00")
    return f"{int(match[1]):02}:{match[2]}"


def _quote(text: str) -> str:
    """Text für PowerShell in einfache Anführungszeichen setzen."""
    return "'" + re.sub(r"(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def create_script(
    time: str,
    python: str,
    root: Path,
    hours: int,
    name: str = TASK_NAME,
    tasks: str = "",
    catch_up: bool = True,
) -> str:
    # Interactive: BlueStacks braucht die Oberfläche, der Nutzer muss angemeldet sein.
    return "; ".join([
        "$ErrorActionPreference = 'Stop'",
        f"$a = New-ScheduledTaskAction -Execute {_quote(python)} -Argument '{f'-m afkbot auto {tasks}'.strip()}' "
        f"-WorkingDirectory {_quote(str(root))}",
        f"$t = New-ScheduledTaskTrigger -Daily -At {_quote(time)}",
        f"$s = New-ScheduledTaskSettingsSet {'-StartWhenAvailable ' if catch_up else ''}-WakeToRun -AllowStartIfOnBatteries "
        f"-DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours {hours})",
        '$p = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\\$env:USERNAME" -LogonType Interactive',
        f"Register-ScheduledTask -TaskName '{name}' -Action $a -Trigger $t -Settings $s -Principal $p -Force "
        "| Out-Null",
    ])  # fmt: skip


def _powershell(script: str) -> None:
    if os.name != "nt":
        raise BotError("Der Zeitplan geht nur unter Windows.")
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, timeout=60, check=False,
    )  # fmt: skip
    if result.returncode != 0:
        message = result.stderr.decode(errors="replace").strip()
        raise BotError(f"Windows hat den Zeitplan abgelehnt: {message[:400]}")


def enable(text: str, root: Path, max_hours: int) -> str:
    time = parse_time(text)
    _powershell(create_script(time, sys.executable, root, max_hours + 2))
    return time


def enable_evening(text: str, root: Path) -> str:
    """Nur die Sanduhr, kurz vor dem Tageswechsel. Verpasste Läufe werden nicht nachgeholt."""
    time = parse_time(text)
    script = create_script(time, sys.executable, root, 2, EVENING_NAME, EVENING_TASKS, catch_up=False)
    _powershell(script)
    (root / EVENING_FILE).write_text(f"Die Sanduhr wird täglich um {time} Uhr benutzt.\n", encoding="utf-8")
    return time


def disable(name: str = TASK_NAME) -> None:
    _powershell(
        "$ErrorActionPreference = 'Stop'; "
        f"if (Get-ScheduledTask -TaskName '{name}' -ErrorAction SilentlyContinue) "
        f"{{ Unregister-ScheduledTask -TaskName '{name}' -Confirm:$false }}"
    )


def disable_evening(root: Path) -> None:
    disable(EVENING_NAME)
    (root / EVENING_FILE).unlink(missing_ok=True)
