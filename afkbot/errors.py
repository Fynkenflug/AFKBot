class BotError(Exception):
    """Eine Aufgabe konnte nicht beendet werden. Der Bot macht mit der nächsten weiter."""


class DeviceError(Exception):
    """Keine Verbindung zum Emulator. Der Lauf wird abgebrochen."""


class SetupError(DeviceError):
    """Eine Einstellung stimmt nicht. Neu verbinden würde daran nichts ändern."""
