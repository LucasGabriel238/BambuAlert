import ctypes
import re
from functools import cache
from uuid import uuid4


LAN_CODE = re.compile(r"[A-Za-z0-9]{8}")
SERVICE = b"Bambu Alertas LAN"
PREFIX = b"mac-keychain:"
KEYCHAIN_REFERENCE = re.compile(rb"mac-keychain:[a-f0-9]{32}")


@cache
def _keychain():
    security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    foundation = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    pointer = ctypes.c_void_p
    size = ctypes.c_uint32
    fields = [pointer, size, ctypes.c_char_p, size, ctypes.c_char_p]
    signatures = {
        "SecKeychainAddGenericPassword": [*fields, size, ctypes.c_char_p, ctypes.POINTER(pointer)],
        "SecKeychainFindGenericPassword": [*fields, ctypes.POINTER(size), ctypes.POINTER(pointer), ctypes.POINTER(pointer)],
        "SecKeychainItemFreeContent": [pointer, pointer],
        "SecKeychainItemDelete": [pointer],
    }
    for name, arguments in signatures.items():
        function = getattr(security, name)
        function.argtypes = arguments
        function.restype = ctypes.c_int32
    foundation.CFRelease.argtypes = [pointer]
    foundation.CFRelease.restype = None
    return security, foundation.CFRelease


def is_keychain_reference(reference) -> bool:
    return isinstance(reference, bytes) and KEYCHAIN_REFERENCE.fullmatch(reference) is not None


def _fields(reference: bytes):
    account = reference.removeprefix(PREFIX)
    return None, len(SERVICE), SERVICE, len(account), account


def _check(status: int):
    if status:
        raise OSError(f"Não foi possível acessar as Chaves do macOS ({status}).")


def protect_lan_code(code: str) -> bytes:
    if not LAN_CODE.fullmatch(code):
        raise ValueError("Informe um código de acesso LAN de oito caracteres.")
    reference = PREFIX + uuid4().hex.encode("ascii")
    secret = code.encode("ascii")
    security, _ = _keychain()
    _check(security.SecKeychainAddGenericPassword(*_fields(reference), len(secret), secret, None))
    return reference


def unprotect_lan_code(reference: bytes) -> str:
    if not is_keychain_reference(reference):
        raise ValueError("Código de acesso LAN inválido.")
    security, _ = _keychain()
    size = ctypes.c_uint32()
    data = ctypes.c_void_p()
    _check(security.SecKeychainFindGenericPassword(*_fields(reference), ctypes.byref(size), ctypes.byref(data), None))
    try:
        if size.value != 8 or not data.value:
            raise ValueError("Código de acesso LAN inválido.")
        code = ctypes.string_at(data, size.value).decode("ascii")
        if not LAN_CODE.fullmatch(code):
            raise ValueError("Código de acesso LAN inválido.")
        return code
    finally:
        if data.value:
            security.SecKeychainItemFreeContent(None, data)


def discard_lan_code(reference: bytes) -> bool:
    if not is_keychain_reference(reference):
        return True
    try:
        security, release = _keychain()
        item = ctypes.c_void_p()
        status = security.SecKeychainFindGenericPassword(*_fields(reference), None, None, ctypes.byref(item))
        if status == -25300:  # errSecItemNotFound
            return True
        if status != 0 or not item.value:
            return False
        try:
            return security.SecKeychainItemDelete(item) in (0, -25300)
        finally:
            release(item)
    except OSError:
        return False
