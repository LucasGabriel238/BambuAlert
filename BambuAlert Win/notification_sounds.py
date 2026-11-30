import sqlite3
from contextlib import closing
from pathlib import Path


DEFAULT_SOUND = "Notification.Default"
DEFAULT_VOLUME = 100
MAX_VOLUME = 200
SOUND_LABELS = {
    DEFAULT_SOUND: "Padrão do Windows",
    "Notification.IM": "Mensagem",
    "Notification.Reminder": "Lembrete",
}


VOLUME_CONSTRAINT = f"CHECK (volume BETWEEN 0 AND {MAX_VOLUME})"
CREATE_PREFERENCES = f"""
    CREATE TABLE IF NOT EXISTS notification_preferences (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        sound TEXT NOT NULL,
        volume INTEGER NOT NULL DEFAULT {DEFAULT_VOLUME} {VOLUME_CONSTRAINT}
    )
"""


class NotificationSoundPreferences:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(CREATE_PREFERENCES)
            schema, = db.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'notification_preferences'"
            ).fetchone()
            # The old table's CHECK constraint still rejects boosted volumes after an update.
            if "".join(VOLUME_CONSTRAINT.lower().split()) not in "".join(schema.lower().split()):
                columns = {column[1] for column in db.execute("PRAGMA table_info(notification_preferences)")}
                volume = "volume" if "volume" in columns else str(DEFAULT_VOLUME)
                db.execute("ALTER TABLE notification_preferences RENAME TO notification_preferences_previous")
                db.execute(CREATE_PREFERENCES)
                db.execute(f"""
                    INSERT INTO notification_preferences (id, sound, volume)
                    SELECT id, sound, {volume} FROM notification_preferences_previous
                """)
                db.execute("DROP TABLE notification_preferences_previous")

    def get_volume(self) -> int:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT volume FROM notification_preferences WHERE id = 1").fetchone()
        return row[0] if row else DEFAULT_VOLUME

    def save_volume(self, volume: int) -> None:
        if type(volume) is not int or not 0 <= volume <= MAX_VOLUME:
            raise ValueError(volume)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO notification_preferences (id, sound, volume) VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET volume = excluded.volume
            """, (DEFAULT_SOUND, volume))

    def get(self) -> str:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT sound FROM notification_preferences WHERE id = 1").fetchone()
        return row[0] if row and row[0] in SOUND_LABELS else DEFAULT_SOUND

    def save(self, sound: str) -> None:
        if sound not in SOUND_LABELS:
            raise ValueError("Som de notificação desconhecido.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO notification_preferences (id, sound) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET sound = excluded.sound
            """, (sound,))
