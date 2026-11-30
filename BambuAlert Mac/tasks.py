import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from time import time


PRINT_FINISHED_MESSAGE = "Impressão finalizada. Retire a peça da mesa."

HISTORY_RETENTION_SECONDS = 15 * 24 * 60 * 60


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    printer_name: str
    notified_at: int
    completed_at: int | None


class TaskStore:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    printer_name TEXT NOT NULL,
                    notified_at INTEGER NOT NULL,
                    completed_at INTEGER
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS tasks_completed_at
                ON tasks (completed_at) WHERE completed_at IS NOT NULL
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS active_alerts (
                    serial TEXT NOT NULL,
                    source TEXT NOT NULL,
                    code TEXT NOT NULL,
                    PRIMARY KEY (serial, source, code)
                )
            """)

    def record_alerts(self, serial: str, printer_name: str, groups: dict[str, dict[str, str]]) -> list[Task]:
        if not groups:
            return []
        notified_at = int(time())
        tasks = []
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for source, alerts in groups.items():
                current = {row[0] for row in db.execute(
                    "SELECT code FROM active_alerts WHERE serial = ? AND source = ?", (serial, source),
                )}
                db.executemany(
                    "DELETE FROM active_alerts WHERE serial = ? AND source = ? AND code = ?",
                    ((serial, source, code) for code in current - alerts.keys()),
                )
                for code, title in alerts.items():
                    if code in current:
                        continue
                    db.execute("INSERT INTO active_alerts VALUES (?, ?, ?)", (serial, source, code))
                    task_id = db.execute(
                        "INSERT INTO tasks (title, printer_name, notified_at) VALUES (?, ?, ?)",
                        (title, printer_name, notified_at),
                    ).lastrowid
                    tasks.append(Task(task_id, title, printer_name, notified_at, None))
        return tasks

    def mark_notified(self, task_id: int) -> None:
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            db.execute("UPDATE tasks SET notified_at = ? WHERE id = ? AND completed_at IS NULL", (int(time()), task_id))

    def purge_expired_history(self) -> None:
        cutoff = int(time()) - HISTORY_RETENTION_SECONDS
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            db.execute(
                "DELETE FROM tasks WHERE completed_at IS NOT NULL AND completed_at <= ?",
                (cutoff,),
            )

    def list_tasks(self, *, completed: bool) -> list[Task]:
        order = "WHERE completed_at IS NOT NULL ORDER BY completed_at DESC, id DESC" if completed else (
            "WHERE completed_at IS NULL ORDER BY notified_at, id"
        )
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db:
            rows = db.execute(f"SELECT id, title, printer_name, notified_at, completed_at FROM tasks {order}")
            return [Task(*row) for row in rows]

    def complete(self, task_id: int) -> None:
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db, db:
            db.execute(
                "UPDATE tasks SET completed_at = ? WHERE id = ? AND completed_at IS NULL",
                (int(time()), task_id),
            )
