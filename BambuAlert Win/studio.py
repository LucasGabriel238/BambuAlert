import json
import os
import re
import select
import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import monotonic

from bambu import verify_printer_identity
from lan_credentials import LAN_CODE
from printers import normalize_printer_address


# Bambu Studio's N2S profile identifies the standard A1 by this serial prefix.
A1_SERIAL = re.compile(r"039[A-Z0-9]{12}")
CHECKSUM_LINE = re.compile(r"# MD5 checksum [0-9A-Fa-f]{32}")
SSDP_GROUP = "239.255.255.250"
DISCOVERY_PORTS = (1900, 1990, 2021)


class StudioImportError(Exception):
    pass


@dataclass(frozen=True)
class StudioPrinter:
    serial: str
    name: str = ""
    address: str = ""
    access_code: str = field(default="", repr=False)


def load_studio_printers(path: Path | None = None) -> list[StudioPrinter]:
    if path is None:
        app_data = os.environ.get("APPDATA")
        if not app_data:
            raise StudioImportError("A pasta de configuração do Bambu Studio não está disponível.")
        path = Path(app_data) / "BambuStudio" / "BambuStudio.conf"

    try:
        source = path.read_text(encoding="utf-8-sig").strip()
        settings, end = json.JSONDecoder().raw_decode(source)
        trailer = source[end:].strip()
        if not isinstance(settings, dict) or (trailer and not CHECKSUM_LINE.fullmatch(trailer)):
            raise ValueError("Formato de configuração desconhecido")
    except FileNotFoundError:
        raise StudioImportError("Configuração do Bambu Studio não encontrada. Abra o Studio com sua conta e tente novamente.") from None
    except (OSError, ValueError, RecursionError):
        raise StudioImportError("Não foi possível ler a configuração do Bambu Studio. Tente novamente após fechar o Studio.") from None

    sections = {}
    for section in ("access_code", "user_access_code", "user_access_dev_ip"):
        entries = settings.get(section)
        sections[section] = {
            serial.upper(): value.strip()
            for serial, value in entries.items()
            if A1_SERIAL.fullmatch(serial.upper()) and isinstance(value, str)
        } if isinstance(entries, dict) else {}

    cached_codes = sections["access_code"]
    user_codes = sections["user_access_code"]
    addresses = sections["user_access_dev_ip"]
    printers = []
    for serial in sorted(cached_codes.keys() | user_codes.keys() | addresses.keys()):
        # Prefer a current paired code when a manual LAN code was also saved earlier.
        access_code = next((code for code in (cached_codes.get(serial, ""), user_codes.get(serial, ""))
                            if LAN_CODE.fullmatch(code)), "")
        address = addresses.get(serial, "")
        try:
            if address:
                address = normalize_printer_address(address)
        except ValueError:
            address = ""
        printers.append(StudioPrinter(serial=serial, address=address, access_code=access_code))
    return printers


def parse_announcement(packet: bytes, source_address: str, serials: set[str]) -> StudioPrinter | None:
    lines = packet.decode("utf-8", errors="replace").splitlines()
    if not lines or not lines[0].upper().startswith("NOTIFY * HTTP/"):
        return None
    headers = {}
    for line in lines[1:]:
        if not line.strip():
            break
        key, separator, value = line.partition(":")
        if separator:
            headers[key.strip().lower()] = value.strip()

    serial = headers.get("usn", "").upper().removeprefix("UUID:").split("::", 1)[0]
    if serial not in serials or headers.get("nts", "ssdp:alive").lower() != "ssdp:alive":
        return None
    if not any("bambulab" in headers.get(key, "").lower() for key in ("nt", "usn")) and "devmodel.bambu.com" not in headers:
        return None

    # The sender address comes from the datagram. MQTT verifies the printer's serial again via TLS.
    name = " ".join(headers.get("devname.bambu.com", "").split())[:60]
    return StudioPrinter(serial=serial, name=name, address=source_address)


def discover_studio_printers(printers: list[StudioPrinter], timeout: float = 9) -> list[StudioPrinter]:
    if not printers:
        return []
    pending = {printer.serial for printer in printers}
    candidates = {printer.serial: {} for printer in printers}
    with ExitStack() as stack:
        listeners = []
        for port in DISCOVERY_PORTS:
            try:
                listener = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind(("", port))
                listener.setblocking(False)
            except OSError:
                continue
            try:
                membership = socket.inet_aton(SSDP_GROUP) + socket.inet_aton("0.0.0.0")
                listener.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
            except OSError:
                # A broadcast can still be received when the multicast group is unavailable.
                pass
            listeners.append(listener)

        deadline = monotonic() + timeout
        while listeners and pending:
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            try:
                ready, _, _ = select.select(listeners, [], [], remaining)
            except OSError:
                break
            for listener in ready:
                try:
                    packet, (address, _) = listener.recvfrom(4096)
                except OSError:
                    continue
                printer = parse_announcement(packet, address, pending)
                if printer:
                    addresses = candidates[printer.serial]
                    if len(addresses) < 4:
                        addresses[printer.address] = printer
                    if len(addresses) >= 4:
                        pending.remove(printer.serial)

    def verified_candidate(printer: StudioPrinter) -> StudioPrinter:
        choices = candidates[printer.serial]
        if printer.address:
            choices.setdefault(printer.address, printer)
        for candidate in choices.values():
            if verify_printer_identity(candidate.address, candidate.serial):
                return replace(printer, name=candidate.name, address=candidate.address)
        return replace(printer, address="")

    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(verified_candidate, printers))
