import hashlib
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fetch_windivert", ROOT / "packaging" / "fetch_windivert.py")
fw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fw)


def test_verify_sha256(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"reshare")
    good = hashlib.sha256(b"reshare").hexdigest()
    assert fw.verify_sha256(p, good)
    assert fw.verify_sha256(p, good.upper())
    assert not fw.verify_sha256(p, "0" * 64)


def test_pinned_constants():
    assert fw.SHA256 == "63cb41763bb4b20f600b6de04e991a9c2be73279e317d4d82f237b150c5f3f15"
    assert fw.URL.endswith("/v2.2.2/WinDivert-2.2.2-A.zip")
