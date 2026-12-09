import os
import shutil
import stat
import sys
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "connectiy.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or sys.platform == "win32", reason="script Linux")

FAKE_IW = """#!/usr/bin/env bash
if [ "$*" = "dev testap station dump" ]; then
  echo "Station aa:bb:cc:dd:ee:01 (on testap)"
  echo "	inactive time:	10 ms"
  echo "Station aa:bb:cc:dd:ee:02 (on testap)"
fi
"""


@pytest.fixture
def env(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    iw = bindir / "iw"
    iw.write_text(FAKE_IW)
    iw.chmod(iw.stat().st_mode | stat.S_IEXEC)
    conf = tmp_path / "test.conf"
    conf.write_text('SSID="TestSSID"\nAP_INTERFACE="testap"\nWAN_INTERFACE="auto"\n')
    run_dir = tmp_path / "run"
    e = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", CONNECTIY_RUN_DIR=str(run_dir))
    return SimpleNamespace(conf=str(conf), run_dir=run_dir, environ=e)


@pytest.fixture
def env_active(env):
    env.run_dir.mkdir()
    (env.run_dir / "state").write_text("WAN_IFACE=wlp2s0\nCREATED_IFACE=1\n")
    (env.run_dir / "leases").write_text(
        "1765300000 aa:bb:cc:dd:ee:01 10.42.0.12 Pixel-7 01:aa:bb:cc:dd:ee:01\n"
        "1765300000 aa:bb:cc:dd:ee:09 10.42.0.19 * *\n"
    )
    return env


def run(env, *args):
    return subprocess.run(
        ["bash", str(SCRIPT), "-c", env.conf, *args],
        env=env.environ, capture_output=True, text=True, timeout=20,
    )


def test_status_machine_inactive(env):
    r = run(env, "status", "--machine")
    assert r.returncode == 0
    assert r.stdout.splitlines() == ["STATE=inactive"]


def test_status_machine_active_lists_clients(env_active):
    r = run(env_active, "status", "--machine")
    assert r.returncode == 0
    lines = r.stdout.splitlines()
    assert lines[:2] == ["STATE=active", "WAN=wlp2s0"]
    assert "CLIENT=aa:bb:cc:dd:ee:01 10.42.0.12 Pixel-7" in lines
    assert "CLIENT=aa:bb:cc:dd:ee:02 - -" in lines
    assert len([l for l in lines if l.startswith("CLIENT=")]) == 2


def test_dash_c_selects_config(env_active):
    r = run(env_active, "status")
    assert "TestSSID" in r.stdout


def test_env_var_selects_config(env_active):
    e = dict(env_active.environ, CONNECTIY_CONF=env_active.conf)
    r = subprocess.run(["bash", str(SCRIPT), "status"], env=e, capture_output=True, text=True)
    assert "TestSSID" in r.stdout


def test_dnsmasq_conf_has_leasefile():
    assert 'dhcp-leasefile=$RUN_DIR/leases' in SCRIPT.read_text()
