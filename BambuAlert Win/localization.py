import sqlite3
import tkinter as tk
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from weakref import WeakValueDictionary

from translations import TRANSLATIONS


DEFAULT_LANGUAGE = "pt-BR"
LANGUAGES = {
    DEFAULT_LANGUAGE: "Português (BR)",
    "en": "English",
    "es": "Español",
    "zh-CN": "简体中文",
}
TRANSLATION_INDEX = {"en": 0, "es": 1, "zh-CN": 2}


@dataclass(frozen=True)
class Phrase:
    source: str
    values: dict[str, object]


def phrase(source: str, **values) -> Phrase:
    return Phrase(source, values)


def translate(message: str | Phrase, language: str = DEFAULT_LANGUAGE) -> str:
    source = message.source if isinstance(message, Phrase) else message
    versions = TRANSLATIONS.get(source)
    index = TRANSLATION_INDEX.get(language)
    text = versions[index] if versions is not None and index is not None else source
    if isinstance(message, Phrase) and message.values:
        return text.format(**{key: translate(value, language) if isinstance(value, Phrase) else value
                              for key, value in message.values.items()})
    return text


class LanguagePreferences:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS language_preferences (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    language TEXT NOT NULL
                )
            """)

    def get(self) -> str:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT language FROM language_preferences WHERE id = 1").fetchone()
        return row[0] if row and row[0] in LANGUAGES else DEFAULT_LANGUAGE

    def save(self, language: str):
        if language not in LANGUAGES:
            raise ValueError(language)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO language_preferences (id, language) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET language = excluded.language
            """, (language,))


class LocalizedVar(tk.StringVar):
    def __init__(self, master, locale, message):
        super().__init__(master)
        self.locale = locale
        self.set(message)

    def set(self, message):
        self.message = message
        self.refresh()

    def refresh(self):
        super().set(self.locale.text(self.message))


class Localizer:
    def __init__(self, language: str = DEFAULT_LANGUAGE):
        self.language = language
        self.variables = WeakValueDictionary()

    def text(self, message: str | Phrase) -> str:
        return translate(message, self.language)

    def variable(self, master, message="") -> LocalizedVar:
        variable = LocalizedVar(master, self, message)
        self.variables[id(variable)] = variable
        return variable

    def widget(self, widget_type, master, *, text, **options):
        variable = self.variable(master, text)
        widget = widget_type(master, textvariable=variable, **options)
        widget.localized_text = variable
        return widget

    def change(self, language: str):
        self.language = language
        for variable in self.variables.values():
            variable.refresh()
