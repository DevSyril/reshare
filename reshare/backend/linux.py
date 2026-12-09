"""Moteur Linux : pilote connectiy.sh (via pkexec pour start/stop)."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from reshare.backend.base import (
    UNSUPPORTED_ADAPTER_HINT, Backend, BackendError, Client, Status,
)
from reshare.settings import Settings, config_dir

REPO_ROOT = Path(__file__).resolve().parents[2]
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_TOOLS = ("pkexec", "iw", "hostapd", "dnsmasq", "iptables")
_SBIN = os.pathsep.join([os.environ.get("PATH", ""), "/usr/sbin", "/sbin", "/usr/local/sbin"])


def render_conf(s: Settings, template: str) -> str:
    values = {
        "SSID": s.ssid,
        "WPA_PASSPHRASE": s.password,
        "FIX_TTL": "yes" if s.fix_ttl else "no",
    }
    out, seen = [], set()
    for line in template.splitlines():
        key = line.split("=", 1)[0].strip()
        if key in values and "=" in line and not line.lstrip().startswith("#"):
            line = f"{key}={shlex.quote(values[key])}"
            seen.add(key)
        out.append(line)
    out += [f"{k}={shlex.quote(v)}" for k, v in values.items() if k not in seen]
    return "\n".join(out) + "\n"


def parse_machine_status(text: str) -> Status:
    active, wan, clients = False, None, []
    for line in text.splitlines():
        key, _, val = line.partition("=")
        if key == "STATE":
            active = val.strip() == "active"
        elif key == "WAN":
            wan = val.strip() or None
        elif key == "CLIENT":
            parts = val.split()
            if not parts:
                continue
            parts += ["-"] * (3 - len(parts))
            mac, ip, name = parts[0], parts[1], " ".join(parts[2:])
            clients.append(Client(mac, None if ip == "-" else ip, None if name == "-" else name))
    return Status(active, wan, clients)


def _error_message(stderr: str) -> str:
    lines = [_ANSI.sub("", l).strip() for l in stderr.splitlines()]
    lines = [l for l in lines if l]
    errs = [l for l in lines if l.startswith("Erreur")]
    if errs:
        msg = re.sub(r"^Erreur\s*:\s*", "", errs[-1])
    elif lines:
        msg = lines[-1]
    else:
        msg = "Le script de partage a échoué sans message."
    if "AP+STA" in msg or "interface AP" in msg:
        msg = f"{msg}\n{UNSUPPORTED_ADAPTER_HINT}"
    return msg


class LinuxBackend(Backend):
    def __init__(self, script: Path | None = None, conf_path: Path | None = None,
                 runner=subprocess.run):
        self.script = Path(script or REPO_ROOT / "connectiy.sh").resolve()
        self.conf_path = Path(conf_path or config_dir() / "connectiy.conf")
        self.template_path = self.script.with_name("connectiy.conf")
        self.runner = runner

    def _run(self, argv: list[str]) -> subprocess.CompletedProcess:
        try:
            return self.runner(argv, capture_output=True, text=True)
        except FileNotFoundError as e:
            raise BackendError(f"Programme introuvable : {e.filename}") from e

    def _privileged(self, command: str) -> None:
        r = self._run(["pkexec", str(self.script), "-c", str(self.conf_path), command])
        if r.returncode in (126, 127):
            raise BackendError("Autorisation refusée.")
        if r.returncode != 0:
            raise BackendError(_error_message(r.stderr or ""))

    def _write_conf(self, s: Settings) -> None:
        try:
            template = self.template_path.read_text(encoding="utf-8")
        except OSError:
            template = ""
        self.conf_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.conf_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(render_conf(s, template))
        os.chmod(self.conf_path, 0o600)

    def check(self) -> list[str]:
        missing = [t for t in _TOOLS if shutil.which(t, path=_SBIN) is None]
        if missing:
            return [
                "Outils manquants : " + ", ".join(missing)
                + ". Installez-les : sudo apt install hostapd dnsmasq iw iptables policykit-1"
            ]
        return []

    def start(self, s: Settings) -> None:
        self._write_conf(s)
        self._privileged("start")

    def stop(self) -> None:
        self._privileged("stop")

    def status(self) -> Status:
        args = ["bash", str(self.script), "status", "--machine"]
        if self.conf_path.exists():
            args[2:2] = ["-c", str(self.conf_path)]
        r = self._run(args)
        if r.returncode != 0:
            raise BackendError(_error_message(r.stderr or ""))
        return parse_machine_status(r.stdout or "")
