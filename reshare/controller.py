"""Logique de l'appli, indépendante de Tk (donc testable)."""

from __future__ import annotations

from dataclasses import replace

from reshare.backend.base import Backend, BackendError, Status
from reshare.settings import Settings, SettingsStore, validate


class AppController:
    def __init__(self, backend: Backend, store: SettingsStore):
        self.backend = backend
        self.store = store
        self.settings: Settings = store.load()
        self.started_by_us = False
        self._last = Status(False, None, [])

    def check(self) -> list[str]:
        try:
            return self.backend.check()
        except BackendError as e:
            return [str(e)]

    def start(self, s: Settings) -> None:
        errors = validate(s)
        if errors:
            raise BackendError("\n".join(errors))
        self.settings = replace(s)
        self.store.save(self.settings)
        self.backend.start(self.settings)
        self.started_by_us = True

    def needs_takeover(self, st: Status) -> bool:
        """Un partage tourne sans avoir été démarré par cette fenêtre."""
        return st.active and not self.started_by_us

    def take_over(self, s: Settings) -> None:
        """Arrête le partage existant et le relance avec nos réglages
        (sous Windows, cela relance aussi le correctif TTL)."""
        errors = validate(s)
        if errors:
            raise BackendError("\n".join(errors))
        self.backend.stop()
        self.start(s)

    def stop(self) -> None:
        self.backend.stop()
        self.started_by_us = False

    def refresh(self) -> Status:
        try:
            self._last = self.backend.status()
        except BackendError:
            pass
        return self._last

    def on_close(self) -> bool:
        """Vrai s'il faut arrêter le partage avant de quitter."""
        return self.started_by_us and self.refresh().active
