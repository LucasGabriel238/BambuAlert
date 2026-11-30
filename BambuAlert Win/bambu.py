import json
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from threading import Event
from time import monotonic, time
from uuid import uuid4

from paho.mqtt import client as mqtt

from error_catalog import error_word
from lan_credentials import LAN_CODE
from localization import Phrase, phrase, translate
from printers import Printer


PRINTER_CA = Path(__file__).with_name("bambu-printer-ca.pem")
MQTT_PORT = 8883
MAX_REPORT_BYTES = 256 * 1024
TELEMETRY_REFRESH_SECONDS = 25
TELEMETRY_TIMEOUT_SECONDS = 65
STALE_TELEMETRY = "Telemetria desatualizada."
ACTIVE_PRINT_STATES = {"PREPARE", "RUNNING", "PAUSE", "PAUSED"}
JOB_FIELDS = {"mc_percent", "mc_remaining_time", "subtask_name", "gcode_file"}
STATUS_FIELDS = JOB_FIELDS | {
    "gcode_state", "print_error", "hms", "nozzle_temper", "bed_temper", "vt_tray",
}


def numeric_value(value) -> int | None:
    if type(value) is int:
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            pass
    return None


def _merge_ams_rows(previous, changes, *, units=False):
    if not isinstance(changes, list) or not changes:
        return changes
    changes = [row for row in changes if isinstance(row, dict) and numeric_value(row.get("id")) in range(4)]
    if not changes:
        return previous
    rows = {}
    if isinstance(previous, list):
        for row in previous:
            if isinstance(row, dict) and (identifier := numeric_value(row.get("id"))) is not None:
                rows[identifier] = row
    allowed = {"id", "tray"} if units else {"id", "tray_type", "tray_color"}
    for change in changes:
        cleared = len(change) == 1
        identifier = numeric_value(change["id"])
        change = {key: value for key, value in change.items() if key in allowed}
        if not units:
            change = {key: value[:64] if isinstance(value, str) else value
                      for key, value in change.items() if key == "id" or isinstance(value, str)}
        change["id"] = identifier
        previous_row = rows.get(identifier, {})
        # A row containing only its ID reports that the slot has been emptied.
        merged = dict(change) if cleared else previous_row | change
        if units and "tray" in change:
            merged["tray"] = _merge_ams_rows(previous_row.get("tray"), change["tray"])
        rows[identifier] = merged
    return list(rows.values())


class ConnectionTestError(Exception):
    def __init__(self, message: str | Phrase):
        super().__init__(translate(message))
        self.message = message


class PrinterTLSContext(ssl.SSLContext):
    def __new__(cls, serial: str):
        context = super().__new__(cls, ssl.PROTOCOL_TLS_CLIENT)
        context.serial = serial
        return context

    def wrap_socket(self, sock, *, server_hostname=None, **options):
        # Paho connects to the IP. Printer certificates identify the device by serial.
        return super().wrap_socket(sock, server_hostname=self.serial, **options)


@dataclass
class PrinterSnapshot:
    status: dict = field(default_factory=dict)
    firmware: str | None = None
    received_at: float | None = field(default=None, compare=False)

    def update(self, payload: bytes) -> bool:
        if len(payload) > MAX_REPORT_BYTES:
            return False
        telemetry = False
        try:
            report = json.loads(payload)
        except (ValueError, RecursionError):
            return False
        if not isinstance(report, dict):
            return False

        status = report.get("print")
        if isinstance(status, dict) and status.get("command", "push_status") == "push_status":
            status = status.copy()
            for key in ("gcode_state", "subtask_name", "gcode_file"):
                if isinstance(status.get(key), str):
                    status[key] = _display_text(status[key], 512)
            if isinstance(status.get("hms"), list):
                status["hms"] = [
                    {"attr": attr, "code": code}
                    for entry in status["hms"][:128] if isinstance(entry, dict)
                    if (attr := error_word(entry.get("attr"))) is not None
                    and (code := error_word(entry.get("code"))) is not None
                ]
            if "hms" in status and not isinstance(status["hms"], list):
                del status["hms"]
            if isinstance(status.get("vt_tray"), dict):
                spool = status["vt_tray"]
                status["vt_tray"] = {
                    key: value[:64] for key, value in spool.items()
                    if key in {"tray_type", "tray_color"} and isinstance(value, str)
                }
                spool_id = numeric_value(spool.get("id"))
                if spool_id is not None:
                    status["vt_tray"]["id"] = spool_id
            elif "vt_tray" in status and status["vt_tray"] is not None:
                del status["vt_tray"]
            if "print_error" in status:
                status["print_error"] = error_word(status["print_error"])
            for field in ("mc_percent", "nozzle_temper", "bed_temper"):
                if field in status:
                    convert = numeric_value if field == "mc_percent" else _temperature_value
                    status[field] = convert(status[field])
            for field in ("gcode_state", "subtask_name", "gcode_file"):
                if field in status and not isinstance(status[field], str):
                    del status[field]
            if "mc_remaining_time" in status and type(status["mc_remaining_time"]) is not float:
                status["mc_remaining_time"] = numeric_value(status["mc_remaining_time"])
            telemetry = (
                bool(status["gcode_state"].strip()) if isinstance(status.get("gcode_state"), str) else False
            ) or any(
                _temperature_value(status.get(key)) is not None for key in ("nozzle_temper", "bed_temper")
            ) or error_word(status.get("print_error")) is not None or isinstance(status.get("hms"), list)
            telemetry = telemetry or any(
                numeric_value(status.get(key)) is not None for key in ("mc_percent", "mc_remaining_time")
            )
            previous_state = self.print_state
            previous_spool = self.status.get("vt_tray")
            self.status.update({key: status[key] for key in STATUS_FIELDS & status.keys()})
            if previous_state and previous_state not in ACTIVE_PRINT_STATES and self.print_state in ACTIVE_PRINT_STATES:
                for key in JOB_FIELDS - status.keys():
                    self.status.pop(key, None)
            ams = status.get("ams")
            if isinstance(ams, dict):
                ams = {key: value for key, value in ams.items() if key in {"ams", "tray_now"}}
                if "tray_now" in ams:
                    ams["tray_now"] = numeric_value(ams["tray_now"])
                previous_ams = self.status.get("ams", {})
                merged = previous_ams | ams
                if "ams" in ams:
                    merged["ams"] = _merge_ams_rows(previous_ams.get("ams"), ams["ams"], units=True)
                self.status["ams"] = merged
            spool = status.get("vt_tray")
            if (
                isinstance(previous_spool, dict) and isinstance(spool, dict) and spool and spool.keys() != {"id"}
                and spool.get("id", previous_spool.get("id")) == previous_spool.get("id")
            ):
                self.status["vt_tray"] = previous_spool | spool

        info = report.get("info")
        if isinstance(info, dict) and info.get("command") == "get_version":
            modules = info.get("module")
            if isinstance(modules, list):
                for module in modules:
                    if isinstance(module, dict) and module.get("name") == "ota":
                        version = module.get("sw_ver")
                        if isinstance(version, str) and version:
                            self.firmware = _display_text(version, 128)
                            break
        if telemetry:
            self.received_at = time()
        return telemetry

    @property
    def print_state(self) -> str:
        state = self.status.get("gcode_state")
        return state.strip().upper() if isinstance(state, str) else ""

    @property
    def has_print_state(self) -> bool:
        return bool(self.print_state)

    @property
    def progress(self) -> int | None:
        value = numeric_value(self.status.get("mc_percent"))
        return value if value is not None and 0 <= value <= 100 else None

    @property
    def remaining_minutes(self) -> int | None:
        raw_value = self.status.get("mc_remaining_time")
        if type(raw_value) is float:
            return int(raw_value) if isfinite(raw_value) and raw_value >= 0 else None
        value = numeric_value(raw_value)
        return value if value is not None and value >= 0 else None

    @property
    def job_name(self) -> str:
        for key in ("subtask_name", "gcode_file"):
            name = self.status.get(key)
            if isinstance(name, str) and name.strip():
                return " ".join(name.split())
        return ""

    @property
    def nozzle_temperature(self) -> float | None:
        return self._temperature("nozzle_temper")

    @property
    def bed_temperature(self) -> float | None:
        return self._temperature("bed_temper")

    def _temperature(self, field: str) -> float | None:
        return _temperature_value(self.status.get(field))


def _display_text(value: str, limit: int) -> str:
    return value[:limit].encode("utf-8", errors="replace").decode("utf-8")


def _temperature_value(value) -> float | None:
    if type(value) not in (int, float, str):
        return None
    try:
        temperature = float(value)
    except (ValueError, OverflowError):
        return None
    return temperature if isfinite(temperature) else None


def verify_printer_identity(address: str, serial: str) -> bool:
    """Confirm the device certificate without sending any MQTT credentials."""
    context = PrinterTLSContext(serial)
    try:
        context.load_verify_locations(cafile=str(PRINTER_CA))
        with socket.create_connection((address, MQTT_PORT), timeout=2) as sock:
            with context.wrap_socket(sock):
                return True
    except (OSError, ValueError):
        return False


def is_printer_reachable(address: str) -> bool:
    try:
        with socket.create_connection((address, MQTT_PORT), timeout=2):
            return True
    except (OSError, UnicodeError):
        return False


def test_connection(
    printer: Printer, access_code: str, *, ca_file: Path = PRINTER_CA, port: int = MQTT_PORT,
) -> PrinterSnapshot:
    """Read a snapshot over a short-lived MQTT connection to one printer."""
    return _receive_status(printer, access_code, ca_file=ca_file, port=port)


def monitor_connection(
    printer: Printer, access_code: str, stop: Event,
    on_report: Callable[[PrinterSnapshot], None], on_failure: Callable[[str | Phrase], None],
) -> None:
    retry_delay = 3

    def report(snapshot: PrinterSnapshot):
        nonlocal retry_delay
        retry_delay = 3
        on_report(snapshot)

    while not stop.is_set():
        try:
            _receive_status(printer, access_code, stop=stop, on_report=report)
        except ConnectionTestError as error:
            if not stop.is_set():
                on_failure(error.message)
        if stop.wait(retry_delay):
            return
        retry_delay = min(retry_delay * 2, 60)


def _receive_status(
    printer: Printer, access_code: str, *, ca_file: Path = PRINTER_CA, port: int = MQTT_PORT,
    stop: Event | None = None, on_report: Callable[[PrinterSnapshot], None] | None = None,
) -> PrinterSnapshot:
    if not LAN_CODE.fullmatch(access_code):
        raise ConnectionTestError("Informe o código de acesso LAN de oito caracteres da impressora.")

    context = PrinterTLSContext(printer.serial)
    try:
        context.load_verify_locations(cafile=str(ca_file))
    except OSError as exc:
        raise ConnectionTestError("Não foi possível carregar o certificado público da Bambu Lab.") from exc

    snapshot = PrinterSnapshot()
    report_topic = f"device/{printer.serial}/report"
    request_topic = f"device/{printer.serial}/request"
    mqtt_connected = False
    subscribed = False
    last_report = None
    next_refresh = None
    report_sequence = 1
    snapshot_deadline = None

    def on_connect(client, userdata, flags, reason_code, properties):
        nonlocal mqtt_connected
        if reason_code.is_failure:
            if reason_code in ("Bad user name or password", "Not authorized"):
                raise ConnectionTestError("A impressora recusou o código de acesso LAN. Confira o código na A1.")
            raise ConnectionTestError(phrase("A impressora recusou a conexão MQTT ({reason}).", reason=reason_code))
        mqtt_connected = True
        result, _ = client.subscribe(report_topic, qos=0)
        if result != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionTestError("Não foi possível solicitar a assinatura dos relatórios da A1.")

    def request_report(client):
        nonlocal report_sequence
        request = {"pushing": {"sequence_id": str(report_sequence), "command": "pushall", "version": 1, "push_target": 1}}
        report_sequence = 3 if report_sequence == 1 else report_sequence + 1
        result = client.publish(request_topic, json.dumps(request), qos=0)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionTestError("Não foi possível solicitar o estado atual da A1.")

    def on_subscribe(client, userdata, mid, reason_codes, properties):
        nonlocal subscribed, next_refresh
        if not reason_codes or any(code.is_failure for code in reason_codes):
            raise ConnectionTestError("A impressora recusou a assinatura dos relatórios. Confira o número de série.")
        subscribed = True
        request_report(client)
        next_refresh = monotonic() + TELEMETRY_REFRESH_SECONDS
        version_request = {"info": {"sequence_id": "2", "command": "get_version"}}
        result = client.publish(request_topic, json.dumps(version_request), qos=0)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionTestError("Não foi possível solicitar o estado atual da A1.")

    def on_message(client, userdata, message):
        nonlocal snapshot_deadline, last_report
        if message.topic != report_topic or message.retain:
            return
        previous_firmware = snapshot.firmware
        refreshed = snapshot.update(message.payload)
        if refreshed:
            last_report = monotonic()
        if on_report and last_report is not None and (refreshed or snapshot.firmware != previous_firmware):
            on_report(PrinterSnapshot(snapshot.status.copy(), snapshot.firmware, snapshot.received_at))
        if snapshot.has_print_state and snapshot_deadline is None:
            snapshot_deadline = monotonic() + 1.5

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"ba-{uuid4().hex[:18]}",
        protocol=mqtt.MQTTv311,
    )
    client.tls_set_context(context)
    client.username_pw_set("bblp", access_code)
    client.connect_timeout = 5
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    try:
        result = client.connect(printer.address, port, keepalive=10)
        if result != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionTestError("Não foi possível iniciar a sessão MQTT com a impressora.")
        deadline = monotonic() + 10
        while stop is None or not stop.is_set():
            now = monotonic()
            if on_report is not None and last_report is not None:
                if now - last_report >= TELEMETRY_TIMEOUT_SECONDS:
                    raise ConnectionTestError(STALE_TELEMETRY)
                if next_refresh is not None and now >= next_refresh:
                    request_report(client)
                    next_refresh = now + TELEMETRY_REFRESH_SECONDS
                timeout = 0.25
            else:
                remaining = min(deadline, snapshot_deadline or deadline) - now
                if remaining <= 0:
                    break
                timeout = min(0.25, remaining)
            result = client.loop(timeout=timeout)
            if result != mqtt.MQTT_ERR_SUCCESS:
                if on_report is None and subscribed and snapshot.has_print_state:
                    return snapshot
                raise ConnectionTestError("A conexão MQTT com a impressora foi encerrada.")
        if stop is not None and stop.is_set():
            return snapshot
        if subscribed and snapshot.has_print_state:
            return snapshot
        if mqtt_connected:
            raise ConnectionTestError("A A1 autenticou, mas não retornou o estado da impressão. Confira o número de série e tente durante uma impressão.")
        raise ConnectionTestError("A impressora não confirmou a conexão MQTT dentro do tempo limite.")
    except ssl.SSLCertVerificationError as exc:
        if exc.verify_code == 20:  # OpenSSL could not find a trusted issuer for the peer certificate.
            raise ConnectionTestError("O certificado recebido não tem um emissor reconhecido. Um filtro de rede ou antivírus pode estar inspecionando a conexão local.") from exc
        raise ConnectionTestError("Não foi possível verificar a identidade da A1. Confira o IP e o número de série.") from exc
    except ssl.SSLError as exc:
        raise ConnectionTestError("Falha ao abrir a conexão segura com a A1. Confira o IP e o firmware.") from exc
    except (OSError, UnicodeError) as exc:
        raise ConnectionTestError("Não foi possível alcançar a A1. Confira se está ligada e se o computador consegue acessar seu IP na rede local.") from exc
    finally:
        client.disconnect()
