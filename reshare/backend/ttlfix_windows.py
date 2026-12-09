"""Correcteur TTL pour Windows, basé sur WinDivert 2.2 (appelé par ctypes).

Le réseau amont envoie ses paquets avec TTL=1 : Windows les jetterait au lieu
de les relayer vers les clients du point d'accès. On capture ces paquets à
l'entrée de l'interface internet, on remet le TTL à 64, et on les réinjecte.
Si le processus meurt, la poignée WinDivert se ferme et le trafic redevient
normal tout seul.

Ce module s'importe sous Linux ; ctypes.windll n'est utilisé qu'à l'appel.
"""

from __future__ import annotations

import ctypes
import socket
import struct
import sys
import threading
from pathlib import Path

from reshare.backend.base import BackendError
from reshare.backend.ttl import rewrite_ttl

WINDIVERT_LAYER_NETWORK = 0
WINDIVERT_SHUTDOWN_BOTH = 3
ADDRESS_SIZE = 80  # sizeof(WINDIVERT_ADDRESS) en 2.x
PACKET_BUFSIZE = 65535


def default_dll_path() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / "WinDivert.dll" if base else Path(__file__).resolve().parent / "WinDivert.dll"


def ttl_filter(if_index: int) -> str:
    # TTL < 2 : seuls les paquets que Windows jetterait au relais (TTL-1 = 0).
    return f"inbound and ip and ifIdx == {int(if_index)} and ip.TTL < 2"


def wan_interface_index() -> int:
    """Index de l'interface utilisée pour joindre internet (route vers 8.8.8.8)."""
    from ctypes import wintypes

    dest = struct.unpack("<I", socket.inet_aton("8.8.8.8"))[0]
    index = wintypes.DWORD(0)
    rc = ctypes.windll.iphlpapi.GetBestInterface(wintypes.DWORD(dest), ctypes.byref(index))
    if rc != 0:
        raise BackendError("Aucune connexion internet à partager.")
    return int(index.value)


def _load_dll(dll_path: Path):
    from ctypes import wintypes

    try:
        dll = ctypes.WinDLL(str(dll_path))
    except OSError as e:
        raise BackendError(f"WinDivert.dll introuvable ou illisible ({dll_path}).") from e
    dll.WinDivertOpen.restype = wintypes.HANDLE
    dll.WinDivertOpen.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int16, ctypes.c_uint64]
    dll.WinDivertRecv.restype = wintypes.BOOL
    dll.WinDivertRecv.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_uint,
                                  ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p]
    dll.WinDivertSend.restype = wintypes.BOOL
    dll.WinDivertSend.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_uint,
                                  ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p]
    dll.WinDivertShutdown.restype = wintypes.BOOL
    dll.WinDivertShutdown.argtypes = [wintypes.HANDLE, ctypes.c_int]
    dll.WinDivertClose.restype = wintypes.BOOL
    dll.WinDivertClose.argtypes = [wintypes.HANDLE]
    return dll


class TtlFixer:
    def __init__(self, if_index: int, dll_path: Path | None = None):
        self.if_index = if_index
        self.dll_path = Path(dll_path or default_dll_path())
        self._dll = None
        self._handle = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._dll = _load_dll(self.dll_path)
        handle = self._dll.WinDivertOpen(ttl_filter(self.if_index).encode("ascii"),
                                         WINDIVERT_LAYER_NETWORK, 0, 0)
        invalid = ctypes.c_void_p(-1).value
        if handle in (None, 0, invalid):
            raise BackendError(
                "Impossible de charger le pilote WinDivert (droits administrateur requis)."
            )
        self._handle = handle
        self._thread = threading.Thread(target=self._loop, name="reshare-ttlfix", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        dll, handle = self._dll, self._handle
        buf = (ctypes.c_ubyte * PACKET_BUFSIZE)()
        addr = (ctypes.c_ubyte * ADDRESS_SIZE)()
        length = ctypes.c_uint(0)
        while True:
            if not dll.WinDivertRecv(handle, buf, PACKET_BUFSIZE, ctypes.byref(length), addr):
                return  # Shutdown ou poignée fermée
            n = length.value
            packet = bytearray(bytes(buf[:n]))
            if rewrite_ttl(packet):
                ctypes.memmove(buf, bytes(packet), n)
            dll.WinDivertSend(handle, buf, n, None, addr)

    def stop(self) -> None:
        if self._handle is None:
            return
        self._dll.WinDivertShutdown(self._handle, WINDIVERT_SHUTDOWN_BOTH)
        if self._thread is not None:
            self._thread.join(2)
        self._dll.WinDivertClose(self._handle)
        self._handle = None
        self._thread = None
