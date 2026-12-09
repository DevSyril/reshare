"""Point d'entrée : python -m reshare"""

from __future__ import annotations

import sys


def main() -> int:
    from reshare.backend import get_backend
    from reshare.backend.base import BackendError
    from reshare.controller import AppController
    from reshare.settings import SettingsStore, config_dir

    try:
        backend = get_backend()
    except BackendError as e:
        try:
            from tkinter import messagebox

            messagebox.showerror("Reshare", str(e))
        except Exception:
            print(e, file=sys.stderr)
        return 1

    from reshare import gui

    gui.run(AppController(backend, SettingsStore(config_dir() / "settings.json")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
