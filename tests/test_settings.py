import pytest

from reshare.settings import Settings, SettingsStore, generate_password, validate


def test_validate_accepts_defaults_with_password():
    assert validate(Settings(password="abcdefgh")) == []


@pytest.mark.parametrize("ssid", ["", "x" * 33, "é" * 17])  # "é"*17 = 34 octets
def test_validate_rejects_bad_ssid(ssid):
    assert validate(Settings(ssid=ssid, password="abcdefgh"))


@pytest.mark.parametrize("pw", ["short", "x" * 64, "motdepassé1", "tab\there1"])
def test_validate_rejects_bad_password(pw):
    assert validate(Settings(password=pw))


def test_generate_password_valid_and_random():
    a, b = generate_password(), generate_password()
    assert len(a) == 12 and a.isalnum() and a.isascii() and a != b


def test_store_roundtrip_and_defaults(tmp_path):
    st = SettingsStore(tmp_path / "sub" / "settings.json")
    s = st.load()
    assert s.ssid == "Reshare-AP" and s.fix_ttl and validate(s) == []
    s.ssid = 'Mon "AP" $HOME'
    st.save(s)
    assert SettingsStore(st.path).load() == s


def test_store_corrupt_file_falls_back(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{pas du json")
    assert validate(SettingsStore(p).load()) == []


def test_first_load_persists_generated_password(tmp_path):
    p = tmp_path / "settings.json"
    first = SettingsStore(p).load()
    assert SettingsStore(p).load().password == first.password


@pytest.mark.parametrize("ssid", ["a\ninterface=x", "tab\tssid", "nul\x00", "del\x7f"])
def test_validate_rejects_control_chars_in_ssid(ssid):
    assert validate(Settings(ssid=ssid, password="abcdefgh"))
