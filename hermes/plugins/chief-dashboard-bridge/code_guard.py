"""Read-only code for a helper with read access to the Second Brain: runs inside its code-execution kernel.

`vault_guard.py` puts one line in front of every `execute_code` cell such a helper runs. That line loads this file in
the kernel (Hermes's persistent Python process for the conversation) and calls `install()` before the cell's own code:

1. On Windows the kernel lowers its own integrity level to Low. Windows then refuses every write the kernel makes to an
   ordinary folder (the user's files, the Second Brain, the helper's own home; only the few folders Windows marks Low,
   such as AppData\\LocalLow, take them), whatever makes it: Python's file functions, a C library, ctypes, or a program
   it starts (a child process inherits the Low token). Reads are not affected. A process can't raise its level again, so it holds for the kernel's life; Hermes starts a new kernel on
   `reset`, and the line runs first there too. If the level can't be lowered, the cell doesn't run.
2. An audit hook turns Python-level writes (open for writing, rename, delete, mkdir, copy, ...) into one plain
   message that tells the helper how to save a file instead (`write_file()`, which the file-tool guard checks). On a
   backend without integrity levels (a remote sandbox) the hook is the guard, and `vault_guard` asks the owner first.

Stdlib only, and nothing here imports the plugin package: it runs in the kernel's interpreter.
"""

from __future__ import annotations

import os
import sys
from typing import Any

MESSAGE = (
    "This helper has read access to the owner's Second Brain, so the code it runs can read files but not write them. "
    "Save a file with write_file() from hermes_tools; put notes for the Second Brain in your hand-off and the chief "
    "will save them."
)
LOW_RID = 0x1000  # SECURITY_MANDATORY_LOW_RID
_MARK = "_chief_read_only_code"

_PATH_EVENTS = {
    # event: indexes of the path arguments it changes
    "os.mkdir": (0,),
    "os.rmdir": (0,),
    "os.remove": (0,),
    "os.rename": (0, 1),
    "os.link": (0, 1),
    "os.symlink": (1,),
    "os.truncate": (0,),
    "os.chmod": (0,),
    "os.chown": (0,),
    "os.chflags": (0,),
    "os.lchflags": (0,),
    "os.lchown": (0,),
    "os.utime": (0,),
    "os.setxattr": (0,),
    "os.removexattr": (0,),
    "os.mkfifo": (0,),
    "os.mknod": (0,),
    "shutil.copyfile": (1,),
    "shutil.copymode": (1,),
    "shutil.copystat": (1,),
    "shutil.copytree": (1,),
    "shutil.rmtree": (0,),
    "shutil.move": (0, 1),
    "shutil.chown": (0,),
    "shutil.make_archive": (0,),
    "shutil.unpack_archive": (1,),
    "_winapi.CopyFile2": (1,),
    "_winapi.CreateJunction": (1,),
}
# open()/os.open flags and CreateFile access bits that mean the file is changed.
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
_WRITE_ACCESS = 0x40000000 | 0x10000000 | 0x2 | 0x4 | 0x10 | 0x100 | 0x10000 | 0x40000 | 0x80000
_CREATE_DISPOSITIONS = (1, 2, 4, 5)  # CREATE_NEW, CREATE_ALWAYS, OPEN_ALWAYS, TRUNCATE_EXISTING
_NULL_DEVICES = {"nul", "/dev/null", "\\\\.\\nul"}


def _null(path: Any) -> bool:
    return isinstance(path, (str, bytes)) and os.fsdecode(path).strip().lower() in _NULL_DEVICES | {os.devnull.lower()}


def _named(path: Any) -> bool:
    """A path that names a file: not an already-open descriptor (an int), the null device or a pipe (multiprocessing
    and asyncio open `\\\\.\\pipe\\...` for reading and writing)."""
    if not isinstance(path, (str, bytes, os.PathLike)) or _null(path):
        return False
    return not os.fsdecode(path).replace("/", "\\").lower().startswith("\\\\.\\pipe\\")


def writes(event: str, args: tuple[Any, ...]) -> bool:
    """Whether an audit event changes something on disk (pure: the tests call it directly)."""
    if event == "open":
        path, mode, flags = (tuple(args) + (None, None, None))[:3]
        if not _named(path):
            return False
        if isinstance(mode, str):
            return any(c in mode for c in "wax+")
        return isinstance(flags, int) and bool(flags & _WRITE_FLAGS)
    if event == "_winapi.CreateFile":
        name, access, _share, disposition = (tuple(args) + (None, 0, 0, 0))[:4]
        return _named(name) and (bool(int(access or 0) & _WRITE_ACCESS) or disposition in _CREATE_DISPOSITIONS)
    if event == "sqlite3.connect":
        # SQLite opens read-write when it can and falls back to read-only (at Low integrity, it can't), so reading a
        # database still works; only a connection that names a file to create is a write.
        path = args[0] if args else None
        if path is None or not _named(path):
            return False
        name = os.fsdecode(path)
        if name == ":memory:" or (name.startswith("file:") and ("mode=ro" in name or "mode=memory" in name)):
            return False
        return not os.path.exists(name.removeprefix("file:").split("?", 1)[0])
    indexes = _PATH_EVENTS.get(event)
    if not indexes:
        return False
    return any(i < len(args) and _named(args[i]) for i in indexes)


_HOOKED = frozenset({*_PATH_EVENTS, "open", "_winapi.CreateFile", "sqlite3.connect"})


def _hook(event: str, args: tuple[Any, ...]) -> None:
    if event in _HOOKED and writes(event, args):
        raise PermissionError(MESSAGE)


def integrity_level() -> int | None:
    """This process's mandatory integrity RID on Windows; None elsewhere or when Windows can't say."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    adv.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
    adv.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    adv.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    adv.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
    token = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        return None
    try:
        buffer, needed = ctypes.create_string_buffer(256), wintypes.DWORD()
        if not adv.GetTokenInformation(token, 25, buffer, 256, ctypes.byref(needed)):  # TokenIntegrityLevel
            return None
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        count = adv.GetSidSubAuthorityCount(sid)[0]
        return int(adv.GetSidSubAuthority(sid, count - 1)[0])
    finally:
        k32.CloseHandle(token)


def lower_integrity() -> None:
    """Drop this process (and every process it starts from now on) to Low integrity. Raises when Windows refuses."""
    import ctypes
    from ctypes import wintypes

    class SidAndAttributes(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    adv.GetLengthSid.argtypes = [ctypes.c_void_p]
    adv.SetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    token, sid = wintypes.HANDLE(), ctypes.c_void_p()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008 | 0x0080, ctypes.byref(token)):  # QUERY | ADJUST_DEFAULT
        raise OSError(ctypes.get_last_error(), "couldn't open this process's token")
    try:
        if not adv.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)):  # Mandatory Label\Low
            raise OSError(ctypes.get_last_error(), "couldn't make the Low label")
        label = SidAndAttributes(sid, 0x20)  # SE_GROUP_INTEGRITY
        if not adv.SetTokenInformation(token, 25, ctypes.byref(label), ctypes.sizeof(label) + adv.GetLengthSid(sid)):
            raise OSError(ctypes.get_last_error(), "Windows refused the Low integrity level")
    finally:
        if sid:
            k32.LocalFree(sid)
        k32.CloseHandle(token)


def install() -> None:
    """Make this interpreter read-only. Idempotent; raises (so the cell that called it doesn't run) when it can't."""
    if not getattr(sys, _MARK, False):
        sys.addaudithook(_hook)
        setattr(sys, _MARK, True)
    if os.name == "nt":
        level = integrity_level()
        if level is None or level > LOW_RID:
            lower_integrity()
            level = integrity_level()
        if level is None or level > LOW_RID:
            raise PermissionError("Couldn't make this helper's code read-only, so it didn't run.")
