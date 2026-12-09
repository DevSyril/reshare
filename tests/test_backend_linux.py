import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from reshare.backend.base import BackendError, Client, Status
from reshare.backend.linux import LinuxBackend, parse_machine_status, render_conf
from reshare.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (ROOT / "connectiy.conf").read_text()

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="moteur Linux")
GOOD = Settings(password="abcdefgh")


class FakeRunner:
    def __init__(self, code=0, stdout="", stderr=""):
        self.code, self.stdout, self.stderr = code, stdout, stderr
        self.argv = []

    def __call__(self, argv, **kw):
        self.argv.append(list(argv))
        return subprocess.CompletedProcess(argv, self.code, self.stdout, self.stderr)


@pytest.fixture
def fake_runner():
    return FakeRunner()


@pytest.fixture
def backend(fake_runner, tmp_path):
    return LinuxBackend(script=ROOT / "connectiy.sh", conf_path=tmp_path / "connectiy.conf",
                        runner=fake_runner)


@pytest.fixture
def backend_returning(tmp_path):
    def make(code, stderr):
        return LinuxBackend(script=ROOT / "connectiy.sh", conf_path=tmp_path / "c.conf",
                            runner=FakeRunner(code=code, stderr=stderr))
    return make


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash absent")
def test_render_conf_is_injection_safe(tmp_path):
    s = Settings(ssid='a"b$(touch X)`id`', password="p'w $HOME x", fix_ttl=False)
    conf = tmp_path / "c.conf"
    conf.write_text(render_conf(s, TEMPLATE))
    out = subprocess.run(
        ["bash", "-c", f'. "{conf}"; printf "%s\\n%s\\n%s" "$SSID" "$WPA_PASSPHRASE" "$FIX_TTL"'],
        cwd=tmp_path, capture_output=True, text=True).stdout
    assert out.splitlines() == [s.ssid, s.password, "no"]
    assert not (tmp_path / "X").exists()


def test_render_conf_keeps_other_settings():
    out = render_conf(GOOD, TEMPLATE)
    assert 'AP_IP="10.42.0.1"' in out and out.count("SSID=") == 1


def test_parse_machine_status():
    st = parse_machine_status(
        "STATE=active\nWAN=wlp2s0\nCLIENT=aa:bb:cc:dd:ee:01 10.42.0.12 Pixel-7\n"
        "CLIENT=aa:bb:cc:dd:ee:02 - -\n")
    assert st == Status(True, "wlp2s0", [Client("aa:bb:cc:dd:ee:01", "10.42.0.12", "Pixel-7"),
                                         Client("aa:bb:cc:dd:ee:02", None, None)])


def test_parse_machine_status_inactive():
    assert parse_machine_status("STATE=inactive\n") == Status(False, None, [])


def test_start_uses_pkexec_with_conf(fake_runner, backend):
    backend.start(GOOD)
    argv = fake_runner.argv[0]
    assert argv[0] == "pkexec" and argv[-3:] == ["-c", str(backend.conf_path), "start"]
    assert backend.conf_path.exists()
    assert (backend.conf_path.stat().st_mode & 0o777) == 0o600


def test_stop_uses_pkexec(fake_runner, backend):
    backend.stop()
    assert fake_runner.argv[0][0] == "pkexec" and fake_runner.argv[0][-1] == "stop"


def test_status_runs_without_pkexec(tmp_path):
    r = FakeRunner(stdout="STATE=inactive\n")
    b = LinuxBackend(script=ROOT / "connectiy.sh", conf_path=tmp_path / "c.conf", runner=r)
    assert b.status() == Status(False, None, [])
    assert "pkexec" not in r.argv[0] and r.argv[0][-2:] == ["status", "--machine"]


@pytest.mark.parametrize("code", [126, 127])
def test_start_auth_cancelled(code, backend_returning):
    with pytest.raises(BackendError, match="Autorisation refusée"):
        backend_returning(code, "").start(GOOD)


def test_start_script_error_is_cleaned(backend_returning):
    err = ("\x1b[1;31mErreur : Aucune route par defaut : la machine est-elle connectee"
           " a internet ?\x1b[0m\n")
    with pytest.raises(BackendError) as e:
        backend_returning(1, err).start(GOOD)
    assert str(e.value) == "Aucune route par defaut : la machine est-elle connectee a internet ?"


def test_start_ap_sta_unsupported_hint(backend_returning):
    err = "Erreur : Echec de la creation de l'interface AP sur phy0. ...\n"
    with pytest.raises(BackendError, match="câble ou une seconde clé Wi-Fi"):
        backend_returning(1, err).start(GOOD)


def test_check_lists_missing_tools(tmp_path, monkeypatch):
    monkeypatch.setattr("reshare.backend.linux.shutil.which", lambda name, path=None: None)
    b = LinuxBackend(script=ROOT / "connectiy.sh", conf_path=tmp_path / "c.conf",
                     runner=FakeRunner())
    msgs = b.check()
    assert msgs and "hostapd" in msgs[0]


def test_frozen_backend_stages_script_outside_bundle(tmp_path):
    src = tmp_path / "bundle" / "connectiy.sh"
    src.parent.mkdir()
    src.write_text("#!/usr/bin/env bash\necho ok\n")
    stage = tmp_path / "stage"
    b = LinuxBackend(script=src, conf_path=tmp_path / "c.conf", runner=FakeRunner(),
                     stage_dir=stage)
    assert b.script == (stage / "connectiy.sh").resolve()
    assert b.script.read_text() == src.read_text()
    assert (b.script.stat().st_mode & 0o777) == 0o700
    assert b.template_path == src.with_name("connectiy.conf")


def test_default_script_uses_bundle_when_frozen(monkeypatch, tmp_path):
    from reshare.backend import linux

    monkeypatch.setattr(linux.sys, "frozen", True, raising=False)
    monkeypatch.setattr(linux.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert linux.default_script() == tmp_path / "connectiy.sh"
    assert linux.default_stage_dir() is not None


def test_default_script_is_repo_script_when_not_frozen():
    from reshare.backend import linux

    assert linux.default_script() == ROOT / "connectiy.sh"
    assert linux.default_stage_dir() is None
