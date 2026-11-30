import re
from dataclasses import dataclass

from bambu import ACTIVE_PRINT_STATES, STALE_TELEMETRY, PrinterSnapshot, numeric_value
from localization import phrase, translate
from monitoring import CANCELLED_ERROR, Report


PRINT_STATES = {
    "IDLE": "Em espera",
    "PREPARE": "Preparando",
    "RUNNING": "Imprimindo",
    "PAUSE": "Pausada",
    "PAUSED": "Pausada",
    "FINISH": "Finalizada",
    "FAILED": "Falhou",
    "CANCELLED": "Cancelada",
    "CANCELED": "Cancelada",
}
JOB_STATES = ACTIVE_PRINT_STATES | {"FINISH", "FAILED", "CANCELLED", "CANCELED"}
MONITOR_CONNECTING = "Conectando para receber alertas…"
MONITOR_NEEDS_CODE = "Salve o código LAN para receber alertas."
FILAMENT_COLOR = re.compile(r"[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")


def temperature_text(value: float | None, language: str, missing: str = "Sem dados") -> str:
    if value is None:
        return translate(missing, language)
    degrees = f"{value:.1f}".removesuffix(".0")
    if language in {"pt-BR", "es"}:
        degrees = degrees.replace(".", ",")
    return f"{degrees} °C"


def remaining_text(minutes: int, language: str) -> str:
    hours, minutes = divmod(minutes, 60)
    label = phrase("{minutes} min", minutes=minutes)
    if hours:
        label = phrase("{hours} h {minutes} min", hours=hours, minutes=minutes)
    return translate(label, language)


@dataclass(frozen=True)
class PrinterCondition:
    label: str
    group: str = "other"
    tone: str = "neutral"
    note: str = ""


def printer_condition(printer, snapshot: PrinterSnapshot | None, connection, unreachable: bool) -> PrinterCondition:
    if snapshot is None:
        if connection == STALE_TELEMETRY:
            return PrinterCondition("Desatualizada", "unavailable", "warning")
        if not printer.address:
            return PrinterCondition("Sem conexão", "unavailable", note="IP pendente")
        if connection == MONITOR_NEEDS_CODE:
            return PrinterCondition("Sem conexão", "unavailable", note="Código LAN pendente")
        if connection == MONITOR_CONNECTING and not unreachable:
            return PrinterCondition("Conectando…")
        return PrinterCondition("Sem conexão", "unavailable")

    report = Report.from_snapshot(snapshot)
    if report.print_error not in (None, 0, CANCELLED_ERROR) or report.attention_codes():
        return PrinterCondition("Erro", "attention", "error")
    if report.print_error == CANCELLED_ERROR and report.state in {"FAILED", "CANCELED", "CANCELLED"}:
        return PrinterCondition("Cancelada")
    if report.state in {"FAILED", "PAUSE", "PAUSED"}:
        return PrinterCondition(PRINT_STATES[report.state], "attention", "warning")
    if report.state in ACTIVE_PRINT_STATES:
        return PrinterCondition(PRINT_STATES[report.state], "printing", "active")
    if report.state == "FINISH":
        return PrinterCondition("Finalizada", "finished", "success")
    return PrinterCondition(PRINT_STATES.get(report.state, "Sem dados"))


@dataclass(frozen=True)
class FilamentSlot:
    color: str | None
    active: bool


def filament_slots(snapshot: PrinterSnapshot) -> tuple[FilamentSlot, ...]:
    ams = snapshot.status.get("ams")
    ams = ams if isinstance(ams, dict) else {}
    active = numeric_value(ams.get("tray_now"))
    units = ams.get("ams")
    slots = {}

    def add_slot(index, tray):
        material = tray.get("tray_type")
        color = tray.get("tray_color")
        if isinstance(material, str) and material.strip():
            color = f"#{color[:6]}" if isinstance(color, str) and FILAMENT_COLOR.fullmatch(color) else None
            slots[index] = FilamentSlot(color, index == active)

    for unit in units if isinstance(units, list) else ():
        if not isinstance(unit, dict):
            continue
        unit_id = numeric_value(unit.get("id"))
        trays = unit.get("tray")
        if unit_id not in range(4) or not isinstance(trays, list):
            continue
        for tray in trays:
            if isinstance(tray, dict):
                tray_id = numeric_value(tray.get("id"))
                if tray_id in range(4):
                    add_slot(unit_id * 4 + tray_id, tray)
    external = snapshot.status.get("vt_tray")
    if active == 254 and isinstance(external, dict):
        add_slot(active, external)
    return tuple(slots[index] for index in sorted(slots))
