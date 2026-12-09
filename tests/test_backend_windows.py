import pytest

from reshare.backend.base import BackendError, Client, Status
from reshare.backend.windows import WindowsBackend
from reshare.settings import Settings

GOOD = Settings(password="abcdefgh")


class FakeApi:
    def __init__(self, capability="enabled", on=False, clients=None, wan="Wi-Fi",
                 start_result=(True, ""), log=None, configure_error=None):
        self.cap, self.on, self._clients, self.wan = capability, on, clients or [], wan
        self.start_result, self.log = start_result, log if log is not None else []
        self.configure_error = configure_error
        self.configured = None

    def capability(self):
        return self.cap

    def is_on(self):
        return self.on

    def configure(self, ssid, password):
        self.log.append("configure")
        if self.configure_error:
            raise self.configure_error
        self.configured = (ssid, password)

    def start(self):
        self.log.append("hotspot.start")
        ok, msg = self.start_result
        self.on = ok
        return ok, msg

    def stop(self):
        self.log.append("hotspot.stop")
        self.on = False
        return True, ""

    def clients(self):
        return list(self._clients)

    def wan_name(self):
        return self.wan


class Calls:
    def __init__(self):
        self.log = []

    def factory(self):
        log = self.log

        class Fixer:
            def start(self):
                log.append("fixer.start")

            def stop(self):
                log.append("fixer.stop")

        return Fixer()


@pytest.fixture
def calls():
    return Calls()


def test_check_ok():
    assert WindowsBackend(FakeApi()).check() == []


def test_check_reports_no_internet():
    assert "Aucune connexion internet" in WindowsBackend(FakeApi(capability="no_internet")).check()[0]


def test_check_reports_unsupported_adapter():
    msg = WindowsBackend(FakeApi(capability="disabled_by_hardware_limitation")).check()[0]
    assert "câble ou une seconde clé Wi-Fi" in msg


def test_start_refuses_when_check_fails(calls):
    api = FakeApi(capability="no_internet", log=calls.log)
    with pytest.raises(BackendError, match="Aucune connexion internet"):
        WindowsBackend(api, fixer_factory=calls.factory).start(GOOD)
    assert calls.log == []


def test_start_order_fixer_then_hotspot(calls):
    api = FakeApi(log=calls.log)
    WindowsBackend(api, fixer_factory=calls.factory).start(Settings(ssid="Maison", password="abcdefgh"))
    assert calls.log == ["fixer.start", "configure", "hotspot.start"]
    assert api.configured == ("Maison", "abcdefgh")


def test_start_without_fix_ttl_skips_fixer(calls):
    api = FakeApi(log=calls.log)
    WindowsBackend(api, fixer_factory=calls.factory).start(Settings(password="abcdefgh", fix_ttl=False))
    assert "fixer.start" not in calls.log


def test_failed_hotspot_start_rolls_back(calls):
    api = FakeApi(start_result=(False, "Wi-Fi désactivé"), log=calls.log)
    with pytest.raises(BackendError, match="Wi-Fi désactivé"):
        WindowsBackend(api, fixer_factory=calls.factory).start(GOOD)
    assert calls.log[-1] == "fixer.stop" and not api.is_on()


def test_configure_exception_rolls_back(calls):
    api = FakeApi(log=calls.log, configure_error=OSError("boom"))
    with pytest.raises(BackendError):
        WindowsBackend(api, fixer_factory=calls.factory).start(GOOD)
    assert calls.log[-1] == "fixer.stop"


def test_stop_order_hotspot_then_fixer(calls):
    b = WindowsBackend(FakeApi(log=calls.log), fixer_factory=calls.factory)
    b.start(GOOD)
    b.stop()
    assert calls.log[-2:] == ["hotspot.stop", "fixer.stop"]


def test_status_maps_clients():
    st = WindowsBackend(FakeApi(on=True, clients=[Client("aa:..:01", None, "iPad")],
                                wan="Wi-Fi Ecole")).status()
    assert st == Status(True, "Wi-Fi Ecole", [Client("aa:..:01", None, "iPad")])


def test_status_inactive_has_no_clients():
    assert WindowsBackend(FakeApi(on=False, wan="Wi-Fi")).status() == Status(False, "Wi-Fi", [])


def test_describe_operation_success_and_already_on():
    from reshare.backend.windows import describe_operation

    assert describe_operation("SUCCESS", "") == (True, "")
    assert describe_operation("ALREADY_ON", "") == (True, "")


def test_describe_operation_wifi_off_in_french():
    from reshare.backend.windows import describe_operation

    ok, msg = describe_operation("WI_FI_DEVICE_OFF", "")
    assert not ok and "Wi-Fi est désactivé" in msg


def test_describe_operation_unknown_keeps_details():
    from reshare.backend.windows import describe_operation

    ok, msg = describe_operation("BAND_INTERFERENCE", "détail système")
    assert not ok and "band_interference" in msg and "détail système" in msg
