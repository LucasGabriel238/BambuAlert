from __future__ import annotations

import ipaddress
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from lan_credentials import discard_lan_code, is_keychain_reference, LAN_CODE, protect_lan_code, unprotect_lan_code
from mac_paths import application_support


def normalize_printer_address(address: str) -> str:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        raise ValueError("Informe o endereço IP da impressora, como 192.168.1.25.") from None
    if ip.is_unspecified or ip.is_multicast or str(ip) == "255.255.255.255":
        raise ValueError("Informe o endereço IP da impressora.")
    return str(ip)


@dataclass(frozen=True)
class Printer:
    name: str
    address: str
    serial: str

    @classmethod
    def from_fields(cls, name: str, address: str, serial: str, *, allow_missing_address: bool = False):
        name, address, serial = name.strip(), address.strip(), serial.strip().upper()
        if not name or len(name) > 60:
            raise ValueError("Informe um nome de até 60 caracteres para a impressora.")
        if not re.fullmatch(r"[A-Z0-9]{12,32}", serial):
            raise ValueError("Informe o número de série da A1, como aparece nas configurações da impressora.")
        if address or not allow_missing_address:
            address = normalize_printer_address(address)
        return cls(name, address, serial)


class PrinterStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS printers (
                    serial TEXT PRIMARY KEY NOT NULL,
                    name TEXT NOT NULL,
                    address TEXT NOT NULL,
                    lan_code BLOB
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS pending_keychain_cleanup (reference BLOB PRIMARY KEY NOT NULL)
            """)
            if not any(column[1] == "lan_code" for column in db.execute("PRAGMA table_info(printers)")):
                db.execute("ALTER TABLE printers ADD COLUMN lan_code BLOB")

    @classmethod
    def local(cls):
        return cls(application_support() / "BambuAlertas" / "impressoras.sqlite3")

    def list(self) -> list[Printer]:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT name, address, serial FROM printers ORDER BY name COLLATE NOCASE, serial")
            return [Printer(*row) for row in rows]

    def lan_code(self, serial: str) -> str:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT lan_code FROM printers WHERE serial = ?", (serial,)).fetchone()
            return unprotect_lan_code(row[0]) if row and row[0] is not None else ""

    def save(self, printer: Printer, *, lan_code: str = "") -> None:
        self.save_many([printer], lan_codes={printer.serial: lan_code})

    def forget(self, *serials: str) -> bool:
        references = []
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for serial in serials:
                row = db.execute("SELECT lan_code FROM printers WHERE serial = ?", (serial,)).fetchone()
                if row:
                    references.append(row[0])
            db.executemany("DELETE FROM printers WHERE serial = ?", ((serial,) for serial in serials))
            self._queue_cleanup(db, references)
        try:
            return self.cleanup_pending_credentials()
        except sqlite3.Error:
            return False

    @staticmethod
    def _queue_cleanup(db, references):
        db.executemany(
            "INSERT OR IGNORE INTO pending_keychain_cleanup (reference) VALUES (?)",
            ((reference,) for reference in references if is_keychain_reference(reference)),
        )

    def cleanup_pending_credentials(self) -> bool:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = [row[0] for row in db.execute("SELECT reference FROM pending_keychain_cleanup")]
            complete = True
            for reference in pending:
                if discard_lan_code(reference):
                    db.execute("DELETE FROM pending_keychain_cleanup WHERE reference = ?", (reference,))
                else:
                    complete = False
            return complete

    def save_many(
        self, printers: list[Printer], *, importing: bool = False, lan_codes: dict[str, str] | None = None,
    ) -> None:
        codes = lan_codes or {}
        for printer in printers:
            code = codes.get(printer.serial, "")
            if code and not LAN_CODE.fullmatch(code):
                raise ValueError("Informe um c\u00f3digo de acesso LAN de oito caracteres.")

        created = []
        replaced = []
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                for printer in printers:
                    row = db.execute("SELECT lan_code FROM printers WHERE serial = ?", (printer.serial,)).fetchone()
                    previous = row[0] if row else None
                    code = codes.get(printer.serial, "")
                    reference = None
                    if code and not (importing and is_keychain_reference(previous)):
                        reference = protect_lan_code(code)
                        created.append(reference)
                        replaced.append(previous)

                    db.execute("""
                        INSERT INTO printers (serial, name, address, lan_code) VALUES (?, ?, ?, ?)
                        ON CONFLICT(serial) DO UPDATE SET
                            name = CASE WHEN ? THEN printers.name ELSE excluded.name END,
                            address = CASE WHEN ? AND printers.address <> ''
                                           THEN printers.address ELSE excluded.address END,
                            lan_code = COALESCE(excluded.lan_code, printers.lan_code)
                    """, (printer.serial, printer.name, printer.address, reference, importing, importing))
                self._queue_cleanup(db, replaced)
        except BaseException:
            failed = [reference for reference in created if not discard_lan_code(reference)]
            if failed:
                try:
                    with closing(sqlite3.connect(self.path)) as db, db:
                        self._queue_cleanup(db, failed)
                except sqlite3.Error:
                    pass
            raise
