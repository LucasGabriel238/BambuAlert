from collections import deque
from dataclasses import dataclass, field
from threading import Event, Lock, Thread

from bambu import ACTIVE_PRINT_STATES, PrinterSnapshot, monitor_connection
from error_catalog import describe_error, error_word, hms_codes, load_error_messages
from localization import Phrase
from printers import Printer
from tasks import PRINT_FINISHED_MESSAGE


FILAMENT_ERRORS = {0x07008011, 0x12008011}
CANCELLED_ERROR = 0x0300400C
MAX_EVENTS_PER_PRINTER = 128


@dataclass(frozen=True)
class Report:
    state: str
    print_error: int | None
    hms: tuple[str, ...] | None

    @classmethod
    def from_snapshot(cls, snapshot: PrinterSnapshot):
        status = snapshot.status
        entries = status.get("hms")
        codes = hms_codes(entries)
        hms = tuple(sorted(codes)) if codes or entries == [] else None
        return cls(snapshot.print_state, error_word(status.get("print_error")), hms)

    def attention_codes(self) -> tuple[str, ...]:
        return tuple(code for code in self.hms or () if self._requires_attention(code))

    def active_alerts(self, previous_state: str) -> dict[str, dict[str, str]]:
        groups: dict[str, dict[str, str]] = {}
        print_code = self.print_error if self.print_error != CANCELLED_ERROR else 0
        error_codes = self.attention_codes()
        messages = load_error_messages() if print_code or error_codes else {}
        if print_code is not None:
            code = f"{print_code:08X}"
            groups["print"] = {code: describe_error(code, messages)} if print_code else {}
        if self.hms is not None:
            groups["hms"] = {code: describe_error(code, messages) for code in error_codes}
        if self.state == "FINISH" and previous_state in ACTIVE_PRINT_STATES and self.print_error in (None, 0):
            groups["job"] = {"finished": PRINT_FINISHED_MESSAGE}
        elif self.state and self.state != "FINISH":
            groups["job"] = {}
        return groups

    def _requires_attention(self, code: str) -> bool:
        if code[8:12] == "0004" or code == "0C0003000003000B":
            return False
        if code.startswith("07") and code[4:8] in {"2000", "2100", "2200", "2300"} and code.endswith("00020001"):
            return self.state in {"PAUSE", "PAUSED"} and self.print_error not in FILAMENT_ERRORS
        return True


@dataclass(frozen=True)
class MonitorUpdate:
    serial: str
    token: object
    report: Report | None = None
    error: str | Phrase = ""
    snapshot: PrinterSnapshot | None = None
    overflow: bool = False


@dataclass
class _Session:
    printer: Printer
    access_code: str = field(repr=False)
    token: object = field(default_factory=object)
    stop: Event = field(default_factory=Event)
    thread: Thread | None = None
    lock: Lock = field(default_factory=Lock)
    latest: MonitorUpdate | None = None
    events: deque[Report] = field(default_factory=lambda: deque(maxlen=MAX_EVENTS_PER_PRINTER))
    overflow: bool = False


class PrinterMonitor:
    def __init__(self):
        self.sessions: dict[str, _Session] = {}
        self.retiring: dict[str, Thread] = {}
        self.report_cursor = 0

    def watch(self, printer: Printer, access_code: str) -> bool:
        serial = printer.serial
        current = self.sessions.get(serial)
        if current and current.printer.address == printer.address and current.access_code == access_code and current.thread and current.thread.is_alive():
            return False
        previous = self.pause(serial)
        session = _Session(printer, access_code)

        def worker():
            if previous is not None:
                previous.join()
            last_report = None

            def on_report(snapshot: PrinterSnapshot):
                nonlocal last_report
                report = Report.from_snapshot(snapshot)
                with session.lock:
                    session.latest = MonitorUpdate(serial, session.token, snapshot=snapshot)
                    if report != last_report:
                        if len(session.events) == MAX_EVENTS_PER_PRINTER:
                            session.overflow = True
                        session.events.append(report)
                last_report = report

            def on_failure(error: str | Phrase):
                nonlocal last_report
                last_report = None
                with session.lock:
                    session.latest = MonitorUpdate(serial, session.token, error=error)

            try:
                monitor_connection(printer, access_code, session.stop, on_report, on_failure)
            except Exception:
                if not session.stop.is_set():
                    on_failure("O monitoramento da impressora foi interrompido.")

        session.thread = Thread(target=worker, daemon=True)
        self.sessions[serial] = session
        session.thread.start()
        return True

    def pause(self, serial: str) -> Thread | None:
        session = self.sessions.pop(serial, None)
        if session is not None:
            session.stop.set()
            if session.thread is not None:
                self.retiring[serial] = session.thread
        thread = self.retiring.get(serial)
        if thread is not None and not thread.is_alive():
            del self.retiring[serial]
            return None
        return thread

    def drain(self, event_budget: int):
        for serial, thread in list(self.retiring.items()):
            if not thread.is_alive():
                del self.retiring[serial]
        sessions = list(self.sessions.items())
        if not sessions:
            return
        start = self.report_cursor % len(sessions)
        self.report_cursor = (start + 1) % len(sessions)
        for serial, session in sessions[start:] + sessions[:start]:
            with session.lock:
                latest = session.latest
                session.latest = None
                overflow = session.overflow
                session.overflow = False
                count = min(8, event_budget, len(session.events))
                events = [session.events.popleft() for _ in range(count)]
            if latest is not None:
                yield latest
            if overflow:
                yield MonitorUpdate(serial, session.token, overflow=True)
            event_budget -= count
            for event in events:
                yield MonitorUpdate(serial, session.token, report=event)

    def close(self):
        for session in self.sessions.values():
            session.stop.set()
        self.sessions.clear()
