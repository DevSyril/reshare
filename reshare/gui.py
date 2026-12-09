"""Fenêtre tkinter de Reshare.

Les appels au moteur tournent dans des threads ; leurs résultats reviennent
dans le thread Tk via une file lue par root.after (Tk n'est pas thread-safe).
"""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from reshare.backend.base import BackendError, Status
from reshare.controller import AppController
from reshare.settings import Settings

REFRESH_MS = 2500
QUEUE_POLL_MS = 100


class ReshareWindow:
    def __init__(self, root: tk.Tk, controller: AppController):
        self.root = root
        self.ctrl = controller
        self.busy = False
        self.refreshing = False
        self.active = False
        self.closing = False
        self.takeover_offered = False
        self.destroyed = False
        self._results: queue.Queue = queue.Queue()
        self._after_ids: dict[str, str] = {}

        root.title("Reshare")
        root.minsize(420, 420)
        self._build()
        self._load_settings()

        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._schedule("drain", QUEUE_POLL_MS, self._drain)
        self._run(self.ctrl.check, self._after_check)
        self._schedule("tick", 200, self._tick)

    # ---------- construction ----------
    def _build(self) -> None:
        f = ttk.Frame(self.root, padding=12)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)

        self.wan_var = tk.StringVar(value="Connexion partagée : …")
        ttk.Label(f, textvariable=self.wan_var).grid(row=0, column=0, columnspan=3, sticky="w")

        ttk.Label(f, text="Nom du réseau :").grid(row=1, column=0, sticky="w", pady=(10, 2))
        self.ssid_var = tk.StringVar()
        self.ssid_entry = ttk.Entry(f, textvariable=self.ssid_var)
        self.ssid_entry.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(10, 2))

        ttk.Label(f, text="Mot de passe :").grid(row=2, column=0, sticky="w", pady=2)
        self.pw_var = tk.StringVar()
        self.pw_entry = ttk.Entry(f, textvariable=self.pw_var, show="•")
        self.pw_entry.grid(row=2, column=1, sticky="ew", pady=2)
        self.eye = ttk.Button(f, text="👁", width=3, command=self._toggle_password)
        self.eye.grid(row=2, column=2, padx=(4, 0))

        self.ttl_var = tk.BooleanVar(value=True)
        self.ttl_check = ttk.Checkbutton(
            f, text="Corriger le TTL (réseau bloquant)", variable=self.ttl_var)
        self.ttl_check.grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 10))

        self.action = ttk.Button(f, text="Démarrer le partage", command=self._on_action)
        self.action.grid(row=4, column=0, columnspan=3, sticky="ew", ipady=6)

        self.state_var = tk.StringVar(value="État : inactif")
        ttk.Label(f, textvariable=self.state_var, wraplength=380, justify="left").grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(10, 4))

        self.tree = ttk.Treeview(f, columns=("name", "mac", "ip"), show="headings", height=5)
        for col, title, width in (("name", "Appareil", 140), ("mac", "Adresse MAC", 140),
                                  ("ip", "IP", 100)):
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=6, column=0, columnspan=3, sticky="nsew")
        f.rowconfigure(6, weight=1)

        self.log_btn = ttk.Button(f, text="▸ Journal", command=self._toggle_log)
        self.log_btn.grid(row=7, column=0, sticky="w", pady=(8, 0))
        self.log = tk.Text(f, height=6, state="disabled", wrap="word")
        self.log_visible = False

    def _load_settings(self) -> None:
        s = self.ctrl.settings
        self.ssid_var.set(s.ssid)
        self.pw_var.set(s.password)
        self.ttl_var.set(s.fix_ttl)

    # ---------- petites actions UI ----------
    def _toggle_password(self) -> None:
        self.pw_entry.configure(show="" if self.pw_entry.cget("show") else "•")

    def _toggle_log(self) -> None:
        self.log_visible = not self.log_visible
        if self.log_visible:
            self.log.grid(row=8, column=0, columnspan=3, sticky="nsew", pady=(4, 0))
            self.log_btn.configure(text="▾ Journal")
        else:
            self.log.grid_remove()
            self.log_btn.configure(text="▸ Journal")

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", f"[{time.strftime('%H:%M:%S')}] {text}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.action.configure(state=state)
        editable = "disabled" if (busy or self.active) else "normal"
        for w in (self.ssid_entry, self.pw_entry, self.ttl_check):
            w.configure(state=editable)

    # ---------- boucles Tk ----------
    def _schedule(self, name: str, ms: int, fn) -> None:
        if self.destroyed:
            return
        self._after_ids[name] = self.root.after(ms, fn)

    def _destroy(self) -> None:
        for after_id in self._after_ids.values():
            try:
                self.root.after_cancel(after_id)
            except tk.TclError:
                pass
        self._after_ids.clear()
        self.destroyed = True
        self.root.destroy()

    # ---------- threads ----------
    def _run(self, fn, on_done) -> None:
        def worker():
            try:
                self._results.put((on_done, fn(), None))
            except Exception as e:  # remonté dans le thread Tk
                self._results.put((on_done, None, e))

        threading.Thread(target=worker, daemon=True).start()

    def _drain(self) -> None:
        try:
            while True:
                on_done, result, error = self._results.get_nowait()
                on_done(result, error)
        except queue.Empty:
            pass
        self._schedule("drain", QUEUE_POLL_MS, self._drain)

    # ---------- état ----------
    def _tick(self) -> None:
        if not self.busy and not self.refreshing and not self.closing:
            self.refreshing = True
            self._run(self.ctrl.refresh, self._after_refresh)
        self._schedule("tick", REFRESH_MS, self._tick)

    def _after_check(self, warnings, error) -> None:
        if error is not None:
            warnings = [str(error)]
        for w in warnings or []:
            self._log(f"Attention : {w}")
        if warnings:
            self.state_var.set("Attention : " + warnings[0])

    def _after_refresh(self, status: Status | None, error) -> None:
        self.refreshing = False
        if status is None:
            return
        self._show_status(status)
        if not self.takeover_offered and not self.busy and self.ctrl.needs_takeover(status):
            self.takeover_offered = True
            self._offer_takeover()

    def _offer_takeover(self) -> None:
        self._log("Un partage est déjà actif (démarré hors de Reshare ou avant un plantage).")
        if not messagebox.askyesno(
                "Reshare",
                "Un partage est déjà actif (démarré hors de Reshare ou avant un plantage) :\n"
                "le correctif TTL ne tourne peut-être pas.\n\n"
                "Le reprendre en main ? Il sera redémarré avec vos réglages.",
                parent=self.root):
            return
        s = self._form_settings()
        self._set_busy(True)
        self.state_var.set("Reprise du partage…")
        self._run(lambda: self.ctrl.take_over(s), self._after_action)

    def _show_status(self, st: Status) -> None:
        self.active = st.active
        self.wan_var.set(f"Connexion partagée : {st.wan or 'aucune détectée'}")
        self.action.configure(text="Arrêter le partage" if st.active else "Démarrer le partage")
        if not self.busy:
            self._set_busy(False)
        if st.active:
            n = len(st.clients)
            suffix = "appareil connecté" if n <= 1 else "appareils connectés"
            self.state_var.set(f"État : actif, {n} {suffix}")
        elif not self.state_var.get().startswith("Attention"):
            self.state_var.set("État : inactif")
        self.tree.delete(*self.tree.get_children())
        for c in st.clients:
            self.tree.insert("", "end", values=(c.name or "?", c.mac, c.ip or "—"))

    # ---------- démarrer / arrêter ----------
    def _form_settings(self) -> Settings:
        return Settings(ssid=self.ssid_var.get(), password=self.pw_var.get(),
                        fix_ttl=bool(self.ttl_var.get()))

    def _on_action(self) -> None:
        if self.busy:
            return
        if self.active:
            self._set_busy(True)
            self.state_var.set("Arrêt du partage…")
            self._log("Arrêt du partage")
            self._run(self.ctrl.stop, self._after_action)
        else:
            s = self._form_settings()
            self._set_busy(True)
            self.state_var.set("Démarrage du partage…")
            self._log(f"Démarrage du partage « {s.ssid} » (correctif TTL : "
                      f"{'oui' if s.fix_ttl else 'non'})")
            self._run(lambda: self.ctrl.start(s), self._after_action)

    def _after_action(self, _result, error) -> None:
        if error is not None:
            msg = str(error) if isinstance(error, BackendError) else f"Erreur inattendue : {error}"
            self._log(f"Erreur : {msg}")
            self.state_var.set("Attention : " + msg.splitlines()[0])
            messagebox.showerror("Reshare", msg, parent=self.root)
        else:
            self.state_var.set("État : …")
        # l'état réel est relu tout de suite
        self.refreshing = True
        self._run(self.ctrl.refresh, self._after_refresh_then_unbusy)

    def _after_refresh_then_unbusy(self, status, error) -> None:
        self.busy = False
        self._after_refresh(status, error)
        self._set_busy(False)

    # ---------- fermeture ----------
    def _on_close(self) -> None:
        if self.busy:
            return
        if not self.ctrl.on_close():
            self._destroy()
            return
        if not messagebox.askokcancel(
                "Reshare", "Le partage est actif.\nL'arrêter et quitter ?", parent=self.root):
            return
        self.closing = True
        self._set_busy(True)
        self.state_var.set("Arrêt du partage…")
        self._run(self.ctrl.stop, self._after_close_stop)

    def _after_close_stop(self, _result, error) -> None:
        if error is not None:
            self.closing = False
            self._set_busy(False)
            if messagebox.askyesno(
                    "Reshare",
                    f"Arrêt impossible : {error}\n\nQuitter quand même "
                    "(le partage restera actif) ?", parent=self.root):
                self._destroy()
            return
        self._destroy()


def run(controller: AppController) -> None:
    root = tk.Tk()
    ReshareWindow(root, controller)
    root.mainloop()
