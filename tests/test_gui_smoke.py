"""Essais de la fenêtre avec un faux moteur.

Ignorés sans tkinter ou sans affichage (et en CI). Localement :
une fenêtre s'ouvre brièvement.
"""

import os
import sys

import pytest

tk = pytest.importorskip("tkinter")
pytest.importorskip("customtkinter")
if os.environ.get("CI") or (sys.platform.startswith("linux") and not os.environ.get("DISPLAY")):
    pytest.skip("pas d'affichage", allow_module_level=True)

from reshare import gui  # noqa: E402
from reshare.backend.base import Backend, BackendError, Client, Status  # noqa: E402
from reshare.controller import AppController  # noqa: E402
from reshare.settings import SettingsStore  # noqa: E402


class Fake(Backend):
    def __init__(self, active=False, stop_fails=False):
        self.active, self.stop_fails, self.calls = active, stop_fails, []

    def check(self):
        return []

    def start(self, s):
        self.calls.append("start")
        if s.ssid == "FAIL":
            raise BackendError("Votre carte ne permet pas de partager")
        self.active = True

    def stop(self):
        self.calls.append("stop")
        if self.stop_fails:
            raise BackendError("Autorisation refusée.")
        self.active = False

    def status(self):
        return Status(self.active, "wlp2s0",
                      [Client("aa:bb", "10.42.0.12", "Pixel")] if self.active else [])


@pytest.fixture
def dialogs(monkeypatch):
    log = {"asked": [], "errors": []}

    def yes(title, msg, **k):
        log["asked"].append(msg)
        return True

    monkeypatch.setattr(gui.messagebox, "askyesno", yes)
    monkeypatch.setattr(gui.messagebox, "askokcancel", yes)
    monkeypatch.setattr(gui.messagebox, "showerror", lambda t, m, **k: log["errors"].append(m))
    return log


def pump(root, ms):
    end = root.tk.call("clock", "milliseconds") + ms
    while root.tk.call("clock", "milliseconds") < end:
        try:
            root.update()
        except tk.TclError:
            return
        root.after(20)


def open_window(backend, tmp_path):
    root = gui.make_root()
    ctrl = AppController(backend, SettingsStore(tmp_path / "s.json"))
    return root, ctrl, gui.ReshareWindow(root, ctrl)


def destroyed(root):
    try:
        root.winfo_exists()
        return False
    except tk.TclError:
        return True


def test_start_stop_and_close(dialogs, tmp_path):
    root, ctrl, w = open_window(Fake(), tmp_path)
    pump(root, 500)
    assert w.state_var.get() == "Partage arrêté"
    assert len(w.client_rows) == 0
    w._on_action(); pump(root, 700)
    assert w.state_var.get() == "Partage actif"
    assert len(w.client_rows) == 1
    assert w.hero_ssid_var.get() == "Reshare-AP"
    assert w.hero_pw_var.get() == ctrl.settings.password
    w._on_close(); pump(root, 700)
    assert destroyed(root) and not ctrl.backend.active


def test_start_error_is_shown(dialogs, tmp_path):
    root, _, w = open_window(Fake(), tmp_path)
    pump(root, 300)
    w.ssid_var.set("FAIL"); w._on_action(); pump(root, 700)
    assert dialogs["errors"] and w.notice_var.get().startswith("Votre carte")
    w._destroy()


def test_foreign_share_offers_takeover(dialogs, tmp_path):
    b = Fake(active=True)
    root, ctrl, w = open_window(b, tmp_path)
    pump(root, 1200)
    assert any("déjà actif" in m for m in dialogs["asked"])
    assert b.calls == ["stop", "start"] and ctrl.started_by_us
    w._destroy()


def test_failed_stop_on_close_can_quit_anyway(dialogs, tmp_path):
    root, _, w = open_window(Fake(stop_fails=True), tmp_path)
    pump(root, 300)
    w._on_action(); pump(root, 600)
    w._on_close(); pump(root, 800)
    assert any("quand même" in m for m in dialogs["asked"]) and destroyed(root)
