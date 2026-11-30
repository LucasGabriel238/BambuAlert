from __future__ import annotations

import ipaddress
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from lan_credentials import protect_lan_code, unprotect_lan_code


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
            if not any(column[1] == "lan_code" for column in db.execute("PRAGMA table_info(printers)")):
                db.execute("ALTER TABLE printers ADD COLUMN lan_code BLOB")

    @classmethod
    def local(cls):
        app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        return cls(app_data / "BambuAlertas" / "impressoras.sqlite3")

    def list(self) -> list[Printer]:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT name, address, serial FROM printers ORDER BY name COLLATE NOCASE, serial")
            return [Printer(*row) for row in rows]

    def lan_code(self, serial: str) -> str:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT lan_code FROM printers WHERE serial = ?", (serial,)).fetchone()
        return unprotect_lan_code(row[0]) if row and row[0] is not None else ""

    def save(self, printer: Printer, *, lan_code: str = "") -> None:
        self.save_many([printer], lan_codes={printer.serial: lan_code})

    def forget(self, *serials: str) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("DELETE FROM printers WHERE serial = ?", ((serial,) for serial in serials))

    def save_many(
        self, printers: list[Printer], *, importing: bool = False, lan_codes: dict[str, str] | None = None,
    ) -> None:
        codes = lan_codes or {}
        values = []
        for printer in printers:
            code = codes.get(printer.serial, "")
            values.append({
                "serial": printer.serial,
                "name": printer.name,
                "address": printer.address,
                "lan_code": protect_lan_code(code) if code else None,
                "importing": importing,
            })
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("""
                INSERT INTO printers (serial, name, address, lan_code) VALUES (:serial, :name, :address, :lan_code)
                ON CONFLICT(serial) DO UPDATE SET
                    name = CASE WHEN :importing THEN printers.name ELSE excluded.name END,
                    address = CASE WHEN :importing AND printers.address <> ''
                                   THEN printers.address ELSE excluded.address END,
                    lan_code = CASE WHEN :importing THEN COALESCE(printers.lan_code, excluded.lan_code)
                                    ELSE COALESCE(excluded.lan_code, printers.lan_code) END
            """, values)
