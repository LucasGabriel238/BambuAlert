import json
import os
import re
from functools import lru_cache
from pathlib import Path

from localization import DEFAULT_LANGUAGE, translate


A1_PREFIX = "039"
MISSING_DESCRIPTION = "Descrição indisponível. Consulte a mensagem na A1 ou no Bambu Studio."
TASK_ERROR_SUFFIX = re.compile(r" \(([0-9A-F]{4}-[0-9A-F]{4}|HMS_(?:[0-9A-F]{4}_){3}[0-9A-F]{4})\)$")
COMMON_A1_MESSAGES = {
    "0300400C": "A impressão foi cancelada.",
    "07008004": "O AMS não conseguiu recolher o filamento. A ponta pode estar presa ou o carretel pode ter travado.",
    "07008011": "O filamento do AMS acabou. Coloque um novo filamento na mesma entrada.",
    "12008004": "A impressora não conseguiu recolher o filamento do cabeçote. Verifique se ele está preso.",
    "12008005": "A impressora está aguardando a inserção do filamento.",
    "12008011": "O filamento do AMS Lite acabou. Coloque um novo filamento na mesma entrada.",
    "12FF200000020002": "O filamento do carretel externo acabou. Coloque um novo rolo.",
}


@lru_cache(maxsize=16)
def _read_catalog(path: Path, language: str, _modified: int) -> dict[str, str]:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(document, dict):
        return {}
    data = document.get("data", document)
    if not isinstance(data, dict):
        return {}

    messages = {}
    for category, length in (("device_error", 8), ("device_hms", 16)):
        section = data.get(category)
        entries = section.get(language) if isinstance(section, dict) else None
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            code, intro = entry.get("ecode"), entry.get("intro")
            if isinstance(code, str) and isinstance(intro, str) and len(code) == length:
                description = " ".join(intro.split())
                if description:
                    messages[code.upper()] = description
    return messages


def _load_catalogs(directories: list[Path], language: str, prefix: str) -> dict[str, str]:
    messages = {}
    for directory in reversed(directories):
        path = directory / f"hms_{language}_{prefix}.json"
        try:
            messages.update(_read_catalog(path, language, path.stat().st_mtime_ns))
        except (OSError, ValueError, RecursionError):
            continue
    return messages


def load_error_messages(language: str = DEFAULT_LANGUAGE) -> dict[str, str]:
    program_roots = (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles(x86)"))
    installed = [Path(root) / "Bambu Studio" / "resources" / "hms" for root in dict.fromkeys(program_roots) if root]
    appdata = os.environ.get("APPDATA")
    directories = ([Path(appdata) / "BambuStudio" / "hms"] if appdata else []) + installed
    english = _load_catalogs(directories, "en", A1_PREFIX)
    common = {code: translate(description, language) for code, description in COMMON_A1_MESSAGES.items()}
    if language == "en":
        return common | english
    vendor_language = "zh-cn" if language == "zh-CN" else language
    localized = _load_catalogs(directories, vendor_language, A1_PREFIX)

    # The bundled table is for a different model. Reuse a translation only where the English text agrees.
    shared_english = _load_catalogs(installed, "en", "094")
    shared_localized = _load_catalogs(installed, vendor_language, "094")
    shared = {code: message for code, message in shared_localized.items()
              if code in english and english[code] == shared_english.get(code)}
    return english | shared | common | localized


def error_word(value) -> int | None:
    if type(value) is int:
        number = value
    elif isinstance(value, str):
        raw = value.strip()
        try:
            if re.fullmatch(r"[0-9a-fA-F]{4}[-_][0-9a-fA-F]{4}", raw):
                number = int(raw[:4] + raw[5:], 16)
            elif re.fullmatch(r"[0-9a-fA-F]{8}", raw) and (raw.startswith("0") or not raw.isdecimal()):
                number = int(raw, 16)
            else:
                number = int(raw, 16 if raw.lower().startswith("0x") else 10)
        except ValueError:
            return None
    else:
        return None
    return number & 0xFFFFFFFF if -(2**31) <= number < 2**32 else None


def hms_codes(entries) -> list[str]:
    codes = {}
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            module = error_word(entry.get("attr"))
            code = error_word(entry.get("code"))
            if module is not None and code is not None and (module or code):
                codes[f"{module:08X}{code:08X}"] = None
    return list(codes)


def describe_error(code: str, messages: dict[str, str], language: str = DEFAULT_LANGUAGE) -> str:
    groups = [code[index:index + 4] for index in range(0, len(code), 4)]
    label = "HMS_" + "_".join(groups) if len(groups) == 4 else "-".join(groups)
    description = messages.get(code, translate(MISSING_DESCRIPTION, language))
    return f"{description} ({label})"


def localize_task_title(title: str, language: str, messages: dict[str, str] | None = None) -> str:
    if language == DEFAULT_LANGUAGE:
        return title
    # Existing tasks store the rendered title. The suffix preserves the Bambu diagnostic code.
    match = TASK_ERROR_SUFFIX.search(title)
    if match is None:
        return translate(title, language)
    code = match[1].removeprefix("HMS_").replace("_", "").replace("-", "")
    if messages is None:
        messages = load_error_messages(language)
    if code in messages or title[:match.start()] == MISSING_DESCRIPTION:
        return describe_error(code, messages, language)
    return title
