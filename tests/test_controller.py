import pytest

from reshare.backend.base import Backend, BackendError, Client, Status
from reshare.controller import AppController
from reshare.settings import Settings, SettingsStore


class FakeBackend(Backend):
    def __init__(self):
        self.calls = []
        self.active = False
        self.fail_status = False
        self.fail_start = None

    def check(self):
        self.calls.append("check")
        return []

    def start(self, s):
        self.calls.append("start")
        if self.fail_start:
            raise BackendError(self.fail_start)
        self.active = True

    def stop(self):
        self.calls.append("stop")
        self.active = False

    def status(self):
        if self.fail_status:
            raise BackendError("boom")
        return Status(self.active, "wlp2s0", [Client("aa", None, "x")] if self.active else [])


@pytest.fixture
def fake():
    return FakeBackend()


@pytest.fixture
def store(tmp_path):
    return SettingsStore(tmp_path / "settings.json")


@pytest.fixture
def ctrl(fake, store):
    return AppController(fake, store)


def test_initial_settings_loaded(ctrl):
    assert ctrl.settings.ssid == "Reshare-AP" and len(ctrl.settings.password) == 12


def test_start_invalid_settings_never_calls_backend(ctrl, fake):
    with pytest.raises(BackendError, match="8 à 63"):
        ctrl.start(Settings(password="court"))
    assert fake.calls == []


def test_start_saves_settings(ctrl, store):
    ctrl.start(Settings(ssid="Maison", password="abcdefgh"))
    assert store.load().ssid == "Maison"


def test_failed_start_not_marked_as_ours(ctrl, fake):
    fake.fail_start = "nope"
    with pytest.raises(BackendError):
        ctrl.start(Settings(password="abcdefgh"))
    fake.active = True
    assert ctrl.on_close() is False


def test_on_close_requires_stop_only_if_we_started(ctrl, fake):
    fake.active = True
    assert ctrl.on_close() is False  # partage préexistant
    ctrl.start(Settings(password="abcdefgh"))
    assert ctrl.on_close() is True


def test_on_close_false_after_stop(ctrl):
    ctrl.start(Settings(password="abcdefgh"))
    ctrl.stop()
    assert ctrl.on_close() is False


def test_refresh_survives_backend_error(ctrl, fake):
    first = ctrl.refresh()
    fake.fail_status = True
    assert ctrl.refresh() == first


def test_refresh_returns_backend_status(ctrl, fake):
    fake.active = True
    assert ctrl.refresh().active and ctrl.refresh().clients


def test_needs_takeover_when_foreign_share_active(ctrl, fake):
    fake.active = True
    assert ctrl.needs_takeover(ctrl.refresh()) is True
    ctrl.start(Settings(password="abcdefgh"))
    assert ctrl.needs_takeover(ctrl.refresh()) is False


def test_take_over_restarts_with_settings_and_marks_ours(ctrl, fake):
    fake.active = True
    ctrl.take_over(Settings(ssid="Maison", password="abcdefgh"))
    assert fake.calls[-2:] == ["stop", "start"]
    assert ctrl.on_close() is True
