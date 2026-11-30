import sqlite3
from contextlib import closing
from pathlib import Path


MIN_NOTICE_SIZE = 75
DEFAULT_NOTICE_SIZE = 100
MAX_NOTICE_SIZE = 200


class NotificationSizePreferences:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(f"""
                CREATE TABLE IF NOT EXISTS notification_display_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    size INTEGER NOT NULL CHECK (size BETWEEN {MIN_NOTICE_SIZE} AND {MAX_NOTICE_SIZE})
                )
            """)

    def get(self) -> int:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT size FROM notification_display_preferences WHERE id = 1").fetchone()
        return row[0] if row else DEFAULT_NOTICE_SIZE

    def save(self, size: int):
        if type(size) is not int or not MIN_NOTICE_SIZE <= size <= MAX_NOTICE_SIZE:
            raise ValueError(size)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO notification_display_preferences (id, size) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET size = excluded.size
            """, (size,))
