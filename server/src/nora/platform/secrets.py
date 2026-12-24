"""Kök 10: sırlar önce Windows Kimlik Yöneticisi'nden (Generic Credential, hedef `Nora/<AD>`), yoksa ortamdan.

Ek bağımlılık yok (ctypes + advapi32). Taşıma operatör kararıyla `scripts/move_secrets_to_vault.py` ile yapılır;
servisin çalıştığı Windows kullanıcısının kasası okunur. Kasada değer yoksa davranış bugünküyle aynıdır (.env).
"""
import ctypes
import os
import sys

TARGET_PREFIX = "Nora/"
CRED_TYPE_GENERIC = 1


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32), ("TargetName", ctypes.c_wchar_p),
        ("Comment", ctypes.c_wchar_p), ("LastWritten", ctypes.c_uint64), ("CredentialBlobSize", ctypes.c_uint32),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", ctypes.c_uint32),
        ("AttributeCount", ctypes.c_uint32), ("Attributes", ctypes.c_void_p), ("TargetAlias", ctypes.c_wchar_p),
        ("UserName", ctypes.c_wchar_p),
    ]


def vault_get(name: str) -> str | None:
    if sys.platform != "win32":
        return None
    try:
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        pointer = ctypes.POINTER(_Credential)()
        if not advapi.CredReadW(TARGET_PREFIX + name, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            return None
        try:
            credential = pointer.contents
            blob = ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize)
            return blob.decode("utf-16-le") or None
        finally:
            advapi.CredFree(pointer)
    except (OSError, AttributeError, UnicodeDecodeError):
        return None


def vault_set(name: str, value: str) -> bool:
    if sys.platform != "win32":
        return False
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    blob = value.encode("utf-16-le")
    buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    credential = _Credential(
        Type=CRED_TYPE_GENERIC, TargetName=TARGET_PREFIX + name, CredentialBlobSize=len(blob),
        CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)), Persist=2, UserName="nora",
    )
    return bool(advapi.CredWriteW(ctypes.byref(credential), 0))


def get_secret(name: str, default: str = "") -> str:
    return vault_get(name) or os.getenv(name, default)
