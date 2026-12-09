"""Télécharge WinDivert 2.2.2 (archive officielle), vérifie son empreinte et
extrait WinDivert.dll + WinDivert64.sys (x64) dans le dossier donné.

Usage : python packaging/fetch_windivert.py <dossier>
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

URL = "https://github.com/basil00/WinDivert/releases/download/v2.2.2/WinDivert-2.2.2-A.zip"
SHA256 = "63cb41763bb4b20f600b6de04e991a9c2be73279e317d4d82f237b150c5f3f15"
MEMBERS = ("WinDivert-2.2.2-A/x64/WinDivert.dll", "WinDivert-2.2.2-A/x64/WinDivert64.sys")


def verify_sha256(path: Path, expected: str) -> bool:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest() == expected.lower()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    dest = Path(argv[1])
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "windivert.zip"
        urllib.request.urlretrieve(URL, archive)
        if not verify_sha256(archive, SHA256):
            print("Empreinte SHA-256 de WinDivert inattendue : arrêt.", file=sys.stderr)
            return 1
        with zipfile.ZipFile(archive) as z:
            for member in MEMBERS:
                (dest / Path(member).name).write_bytes(z.read(member))
    print(f"WinDivert extrait dans {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
