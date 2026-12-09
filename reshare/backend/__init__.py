"""Choix du moteur de partage selon le système."""

from __future__ import annotations

import sys

from reshare.backend.base import Backend, BackendError


def get_backend() -> Backend:
    if sys.platform == "win32":
        from reshare.backend.windows import WindowsBackend

        return WindowsBackend()
    if sys.platform.startswith("linux"):
        from reshare.backend.linux import LinuxBackend

        return LinuxBackend()
    raise BackendError("Système non pris en charge : Reshare fonctionne sous Windows et Linux.")
