import ctypes
import re
import sys
from ctypes import wintypes
from functools import cache


LAN_CODE = re.compile(r"[A-Za-z0-9]{8}")
CRYPTPROTECT_UI_FORBIDDEN = 0x01


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


@cache
def _windows_crypto():
    if sys.platform != "win32":
        raise OSError("A proteção do código LAN requer o Windows.")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    protect = crypt32.CryptProtectData
    unprotect = crypt32.CryptUnprotectData
    blob_pointer = ctypes.POINTER(DataBlob)
    shared_args = [blob_pointer, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob_pointer]
    protect.argtypes = [blob_pointer, wintypes.LPCWSTR, *shared_args]
    unprotect.argtypes = [blob_pointer, ctypes.POINTER(wintypes.LPWSTR), *shared_args]
    protect.restype = unprotect.restype = wintypes.BOOL
    free = kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    return protect, unprotect, free


def _transform(data: bytes, *, encrypt: bool) -> bytes:
    protect, unprotect, free = _windows_crypto()
    operation = protect if encrypt else unprotect
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = DataBlob(len(data), buffer)
    result = DataBlob()
    try:
        if not operation(ctypes.byref(source), None, None, None, None,
                         CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(result)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(buffer, 0, len(data))
        if result.data:
            ctypes.memset(result.data, 0, result.size)
            free(result.data)


def protect_lan_code(code: str) -> bytes:
    if not LAN_CODE.fullmatch(code):
        raise ValueError("Informe um código de acesso LAN de oito caracteres.")
    return _transform(code.encode("ascii"), encrypt=True)


def unprotect_lan_code(protected_code: bytes) -> str:
    if not isinstance(protected_code, bytes) or not protected_code:
        raise ValueError("Código de acesso LAN inválido.")
    code = _transform(protected_code, encrypt=False).decode("ascii")
    if not LAN_CODE.fullmatch(code):
        raise ValueError("Código de acesso LAN inválido.")
    return code
