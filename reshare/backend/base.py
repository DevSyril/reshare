"""Interface commune des moteurs de partage (Linux, Windows)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from reshare.settings import Settings

UNSUPPORTED_ADAPTER_HINT = (
    "Votre carte ne permet pas de partager son propre Wi-Fi : "
    "branchez un câble ou une seconde clé Wi-Fi."
)


@dataclass
class Client:
    mac: str
    ip: str | None
    name: str | None


@dataclass
class Status:
    active: bool
    wan: str | None
    clients: list[Client] = field(default_factory=list)


class BackendError(Exception):
    """Erreur dont le message, en français, peut être affiché tel quel."""


class Backend(ABC):
    @abstractmethod
    def check(self) -> list[str]:
        """Avertissements bloquants ; liste vide si tout est prêt."""

    @abstractmethod
    def start(self, s: Settings) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def status(self) -> Status: ...
