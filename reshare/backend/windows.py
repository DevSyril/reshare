"""Moteur Windows : point d'accès mobile intégré (WinRT) + correcteur TTL."""

from __future__ import annotations

import asyncio

from reshare.backend.base import (
    UNSUPPORTED_ADAPTER_HINT, Backend, BackendError, Client, Status,
)
from reshare.settings import Settings

_STATUS_MESSAGES = {
    "wi_fi_device_off": "Le Wi-Fi est désactivé : activez-le puis réessayez.",
    "radio_restriction": "Le Wi-Fi est bloqué (mode avion ?).",
    "operation_in_progress": "Une opération sur le point d'accès est déjà en cours, réessayez.",
    "entitlement_check_failure": "L'opérateur refuse le partage de connexion sur ce profil.",
    "entitlement_check_timeout": "L'opérateur n'a pas répondu à la vérification du partage.",
    "mobile_broadband_device_off": "Le modem mobile est désactivé.",
    "bluetooth_device_off": "Le Bluetooth est désactivé.",
    "network_limited_connectivity": "La connexion internet est limitée.",
}


def describe_operation(status_name: str, extra: str) -> tuple[bool, str]:
    """Traduit un TetheringOperationStatus (nom de l'enum) en (succès, message)."""
    name = status_name.lower()
    if name in ("success", "already_on"):
        return True, ""
    msg = _STATUS_MESSAGES.get(name) or f"Le point d'accès a refusé l'opération ({name})."
    extra = (extra or "").strip()
    return False, f"{msg} {extra}".strip()


class HotspotApi:
    """Couche fine au-dessus de NetworkOperatorTetheringManager (WinRT).

    Seule partie non testée hors Windows. Les imports WinRT sont faits ici
    pour que le module reste importable sous Linux.
    """

    def __init__(self):
        from winrt.windows.networking.connectivity import NetworkInformation
        from winrt.windows.networking.networkoperators import (
            NetworkOperatorTetheringManager, TetheringCapability,
            TetheringOperationalState,
        )

        self._ni = NetworkInformation
        self._mgr_cls = NetworkOperatorTetheringManager
        self._cap_enum = TetheringCapability
        self._state_enum = TetheringOperationalState

    def _profile(self):
        return self._ni.get_internet_connection_profile()

    def _manager(self):
        profile = self._profile()
        if profile is None:
            raise BackendError("Aucune connexion internet à partager.")
        return self._mgr_cls.create_from_connection_profile(profile)

    def capability(self) -> str:
        profile = self._profile()
        if profile is None:
            return "no_internet"
        cap = self._mgr_cls.get_tethering_capability_from_connection_profile(profile)
        return "enabled" if cap == self._cap_enum.ENABLED else cap.name.lower()

    def is_on(self) -> bool:
        if self._profile() is None:
            return False
        return self._manager().tethering_operational_state == self._state_enum.ON

    def configure(self, ssid: str, password: str) -> None:
        mgr = self._manager()
        cfg = mgr.get_current_access_point_configuration()
        cfg.ssid = ssid
        cfg.passphrase = password
        asyncio.run(_await(mgr.configure_access_point_async(cfg)))

    def _operation(self, op) -> tuple[bool, str]:
        result = asyncio.run(_await(op))
        return describe_operation(result.status.name, result.additional_error_message or "")

    def start(self) -> tuple[bool, str]:
        return self._operation(self._manager().start_tethering_async())

    def stop(self) -> tuple[bool, str]:
        return self._operation(self._manager().stop_tethering_async())

    def clients(self) -> list[Client]:
        out = []
        for c in self._manager().get_tethering_clients():
            names = list(c.host_names)
            out.append(Client(c.mac_address, None, names[0].display_name if names else None))
        return out

    def wan_name(self) -> str | None:
        profile = self._profile()
        return profile.profile_name if profile is not None else None


async def _await(op):
    return await op


def _default_fixer_factory():
    from reshare.backend.ttlfix_windows import TtlFixer, wan_interface_index

    return TtlFixer(wan_interface_index())


class WindowsBackend(Backend):
    def __init__(self, api: HotspotApi | None = None, fixer_factory=None):
        self._api = api
        self._fixer_factory = fixer_factory or _default_fixer_factory
        self._fixer = None

    @property
    def api(self) -> HotspotApi:
        if self._api is None:
            try:
                self._api = HotspotApi()
            except ImportError as e:
                raise BackendError(f"Composants Windows (WinRT) manquants : {e}") from e
        return self._api

    def check(self) -> list[str]:
        try:
            cap = self.api.capability()
        except BackendError as e:
            return [str(e)]
        except OSError as e:
            return [f"Impossible d'interroger le point d'accès mobile : {e}"]
        if cap == "no_internet":
            return ["Aucune connexion internet à partager."]
        if cap != "enabled":
            return [f"{UNSUPPORTED_ADAPTER_HINT} (raison : {cap})"]
        return []

    def _stop_fixer(self) -> None:
        if self._fixer is not None:
            try:
                self._fixer.stop()
            finally:
                self._fixer = None

    def start(self, s: Settings) -> None:
        problems = self.check()
        if problems:
            raise BackendError(problems[0])
        try:
            if s.fix_ttl:
                fixer = self._fixer_factory()
                fixer.start()
                self._fixer = fixer
            self.api.configure(s.ssid, s.password)
            ok, msg = self.api.start()
        except BackendError:
            self._stop_fixer()
            raise
        except Exception as e:  # erreurs WinRT/ctypes : on annule tout
            self._stop_fixer()
            raise BackendError(f"Échec du démarrage du partage : {e}") from e
        if not ok:
            self._stop_fixer()
            raise BackendError(msg or "Le point d'accès n'a pas pu démarrer.")

    def stop(self) -> None:
        try:
            ok, msg = self.api.stop()
        except Exception as e:
            self._stop_fixer()
            raise BackendError(f"Échec de l'arrêt du point d'accès : {e}") from e
        self._stop_fixer()
        if not ok:
            raise BackendError(msg or "Le point d'accès n'a pas pu s'arrêter.")

    def status(self) -> Status:
        try:
            active = self.api.is_on()
            clients = self.api.clients() if active else []
            return Status(active, self.api.wan_name(), clients)
        except BackendError:
            raise
        except Exception as e:
            raise BackendError(f"État du point d'accès illisible : {e}") from e
