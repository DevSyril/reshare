"""Reglages utilisateur : nom du reseau, mot de passe, correctif TTL."""

from __future__ import annotations

import json
import os
import secrets
import string
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

_ALPHABET = string.ascii_letters + string.digits


@dataclass
class Settings:
    ssid: str = "Reshare-AP"
    password: str = ""
    fix_ttl: bool = True


def validate(s: Settings) -> list[str]:
    errors: list[str] = []
    ssid_len = len(s.ssid.encode("utf-8"))
    if not 1 <= ssid_len <= 32:
        errors.append("Le nom du réseau doit faire entre 1 et 32 octets.")
    if any(ord(c) < 32 or ord(c) == 127 for c in s.ssid):
        errors.append("Le nom du réseau ne doit pas contenir de caractères de contrôle.")
    pw = s.password
    if not (8 <= len(pw) <= 63 and all(32 <= ord(c) <= 126 for c in pw)):
        errors.append(
            "Le mot de passe doit faire de 8 à 63 caractères ASCII imprimables "
            "(sans accents)."
        )
    return errors


def generate_password(length: int = 12) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "Reshare"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "reshare"


class SettingsStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> Settings:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            s = Settings(
                ssid=str(data["ssid"]),
                password=str(data["password"]),
                fix_ttl=bool(data.get("fix_ttl", True)),
            )
            if not validate(s):
                return s
        except (OSError, ValueError, KeyError, TypeError):
            pass
        s = Settings(password=generate_password())
        self.save(s)
        return s

    def save(self, s: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8")
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
