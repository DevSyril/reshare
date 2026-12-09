"""Fenêtre de Reshare (CustomTkinter, grille de tuiles).

Les appels au moteur tournent dans des threads ; leurs résultats reviennent
dans le thread Tk via une file lue par root.after (Tk n'est pas thread-safe).
"""

from __future__ import annotations

import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox

import customtkinter as ctk

from reshare.backend.base import BackendError, Status
from reshare.controller import AppController
from reshare.settings import Settings

REFRESH_MS = 2500
QUEUE_POLL_MS = 100

# Palette : ardoise de nuit, voyant ambre « en direct » réservé au partage actif.
BASE = "#13202A"
TILE = "#1B2B37"
HERO = "#22374A"
FIELD = "#142530"
LINE = "#2C4152"
TEXT = "#E6EDF2"
MUTED = "#8CA0AE"
AMBER = "#F2B33D"
DANGER = "#E36C6E"
STEEL = "#5E8FB0"

_FAMILIES = {
    "win32": ("Segoe UI Variable Display", "Segoe UI"),
    "darwin": ("SF Pro Display", "Helvetica Neue"),
    "linux": ("Ubuntu", "Cantarell", "Inter", "Noto Sans", "DejaVu Sans"),
}


def _pick_family() -> str:
    available = set(tkfont.families())
    key = "linux" if sys.platform.startswith("linux") else sys.platform
    for name in _FAMILIES.get(key, ()):
        if name in available:
            return name
    return "TkDefaultFont"


def make_root() -> ctk.CTk:
    ctk.set_appearance_mode("dark")
    root = ctk.CTk(fg_color=BASE)
    root.title("Reshare")
    root.geometry("780x580")
    root.minsize(680, 520)
    return root


class ReshareWindow:
    def __init__(self, root, controller: AppController):
        self.root = root
        self.ctrl = controller
        self.busy = False
        self.refreshing = False
        self.active = False
        self.closing = False
        self.takeover_offered = False
        self.destroyed = False
        self.client_rows: list = []
        self._results: queue.Queue = queue.Queue()
        self._after_ids: dict[str, str] = {}
        self._password_visible = False
        self._log_visible = False

        family = _pick_family()
        self.f_ssid = ctk.CTkFont(family=family, size=34, weight="bold")
        self.f_title = ctk.CTkFont(family=family, size=15, weight="bold")
        self.f_value = ctk.CTkFont(family=family, size=20, weight="bold")
        self.f_count = ctk.CTkFont(family=family, size=28, weight="bold")
        self.f_body = ctk.CTkFont(family=family, size=13)
        self.f_small = ctk.CTkFont(family=family, size=12)

        self._build()
        self._load_settings()
        self._render_hero()
        self._render_clients([])

        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._schedule("drain", QUEUE_POLL_MS, self._drain)
        self._run(self.ctrl.check, self._after_check)
        self._schedule("tick", 200, self._tick)

    # ---------- construction ----------
    def _tile(self, parent, hero: bool = False):
        return ctk.CTkFrame(parent, fg_color=HERO if hero else TILE,
                            corner_radius=20 if hero else 12,
                            border_width=2 if hero else 0, border_color=HERO)

    def _label(self, parent, text="", font=None, color=TEXT, **kw):
        return ctk.CTkLabel(parent, text=text, font=font or self.f_body, text_color=color,
                            anchor="w", justify="left", **kw)

    def _build(self) -> None:
        g = ctk.CTkFrame(self.root, fg_color="transparent")
        g.pack(fill="both", expand=True, padx=16, pady=16)
        g.columnconfigure(0, weight=5, uniform="c")
        g.columnconfigure(1, weight=3, uniform="c")
        g.rowconfigure(2, weight=1)
        gap = 6

        # Tuile principale : l'état et ce qu'il faut dire aux invités.
        self.hero = self._tile(g, hero=True)
        self.hero.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, gap), pady=(0, gap))
        self.hero.columnconfigure(0, weight=1)
        top = ctk.CTkFrame(self.hero, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=22, pady=(20, 0))
        self.lamp = ctk.CTkFrame(top, width=12, height=12, corner_radius=6, fg_color=MUTED)
        self.lamp.pack(side="left", padx=(0, 8))
        self.state_var = tk.StringVar(value="Partage arrêté")
        self.state_label = self._label(top, font=self.f_title, color=MUTED,
                                       textvariable=self.state_var)
        self.state_label.pack(side="left")

        self.hero_ssid_var = tk.StringVar()
        self.hero_ssid_label = self._label(self.hero, font=self.f_ssid,
                                           textvariable=self.hero_ssid_var)
        self.hero_ssid_label.grid(row=1, column=0, sticky="ew", padx=22, pady=(14, 0))

        pw_row = ctk.CTkFrame(self.hero, fg_color="transparent")
        pw_row.grid(row=2, column=0, sticky="ew", padx=22, pady=(2, 0))
        self._label(pw_row, "Mot de passe", color=MUTED).pack(side="left", padx=(0, 10))
        self.hero_pw_var = tk.StringVar()
        self.hero_pw_label = self._label(pw_row, font=self.f_value)
        self.hero_pw_label.pack(side="left")
        self.eye = ctk.CTkButton(pw_row, text="Afficher", width=70, height=26,
                                 fg_color="transparent", hover_color=LINE, border_width=1,
                                 border_color=LINE, text_color=MUTED, font=self.f_small,
                                 command=self._toggle_password)
        self.eye.pack(side="left", padx=(12, 0))

        self.guide_label = self._label(self.hero, color=MUTED, wraplength=380)
        self.guide_label.grid(row=3, column=0, sticky="ew", padx=22, pady=(14, 0))
        self.notice_var = tk.StringVar()
        self.notice_label = self._label(self.hero, color=DANGER, wraplength=380,
                                        textvariable=self.notice_var)
        self.notice_label.grid(row=4, column=0, sticky="ew", padx=22, pady=(6, 0))
        self.hero.rowconfigure(5, weight=1)

        self.action = ctk.CTkButton(self.hero, text="Démarrer le partage", height=44,
                                    corner_radius=10, font=self.f_title,
                                    command=self._on_action)
        self.action.grid(row=6, column=0, sticky="ew", padx=22, pady=(10, 22))

        # Connexion partagée
        wan = self._tile(g)
        wan.grid(row=0, column=1, sticky="nsew", pady=(0, gap))
        self._label(wan, "Connexion partagée", color=MUTED).pack(fill="x", padx=18, pady=(16, 0))
        self.wan_var = tk.StringVar(value="…")
        self._label(wan, font=self.f_value, textvariable=self.wan_var,
                    wraplength=220).pack(fill="x", padx=18, pady=(2, 16))

        # Correctif TTL
        ttl = self._tile(g)
        ttl.grid(row=1, column=1, sticky="nsew", pady=(0, gap))
        self.ttl_var = tk.BooleanVar(value=True)
        self.ttl_check = ctk.CTkSwitch(ttl, text="Correctif TTL", font=self.f_title,
                                       text_color=TEXT, variable=self.ttl_var,
                                       onvalue=True, offvalue=False,
                                       progress_color=STEEL, button_color=TEXT)
        self.ttl_check.pack(fill="x", padx=18, pady=(16, 2))
        self._label(ttl, "Pour les réseaux qui bloquent le partage de connexion.",
                    color=MUTED, font=self.f_small, wraplength=220).pack(
            fill="x", padx=18, pady=(0, 16))

        # Réglages du réseau
        form = self._tile(g)
        form.grid(row=2, column=0, sticky="nsew", padx=(0, gap), pady=(0, gap))
        form.columnconfigure(0, weight=1)
        self._label(form, "Réglages du réseau", font=self.f_title).grid(
            row=0, column=0, sticky="ew", padx=18, pady=(16, 8))
        self._label(form, "Nom", color=MUTED, font=self.f_small).grid(
            row=1, column=0, sticky="ew", padx=18)
        self.ssid_var = tk.StringVar()
        self.ssid_entry = ctk.CTkEntry(form, textvariable=self.ssid_var, height=34,
                                       fg_color=FIELD, border_color=LINE, text_color=TEXT,
                                       font=self.f_body)
        self.ssid_entry.grid(row=2, column=0, sticky="ew", padx=18, pady=(2, 8))
        self._label(form, "Mot de passe (8 caractères minimum)", color=MUTED,
                    font=self.f_small).grid(row=3, column=0, sticky="ew", padx=18)
        self.pw_var = tk.StringVar()
        self.pw_entry = ctk.CTkEntry(form, textvariable=self.pw_var, show="•", height=34,
                                     fg_color=FIELD, border_color=LINE, text_color=TEXT,
                                     font=self.f_body)
        self.pw_entry.grid(row=4, column=0, sticky="ew", padx=18, pady=(2, 8))
        self.form_hint = self._label(form, color=MUTED, font=self.f_small)
        self.form_hint.grid(row=5, column=0, sticky="ew", padx=18, pady=(0, 14))

        # Appareils connectés
        devices = self._tile(g)
        devices.grid(row=2, column=1, sticky="nsew", pady=(0, gap))
        devices.columnconfigure(0, weight=1)
        devices.rowconfigure(1, weight=1)
        head = ctk.CTkFrame(devices, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(12, 0))
        self._label(head, "Appareils connectés", font=self.f_title).pack(side="left")
        self.count_label = self._label(head, "0", font=self.f_count, color=MUTED)
        self.count_label.pack(side="right")
        self.clients_box = ctk.CTkScrollableFrame(devices, fg_color="transparent",
                                                  scrollbar_button_color=LINE)
        self.clients_box.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 10))
        self.empty_label = self._label(self.clients_box, color=MUTED, font=self.f_small,
                                       wraplength=200)

        # Journal
        bottom = ctk.CTkFrame(g, fg_color="transparent")
        bottom.grid(row=3, column=0, columnspan=2, sticky="ew")
        bottom.columnconfigure(0, weight=1)
        self.log_btn = ctk.CTkButton(bottom, text="Afficher le journal", width=150, height=28,
                                     fg_color="transparent", hover_color=TILE,
                                     text_color=MUTED, font=self.f_small, anchor="w",
                                     command=self._toggle_log)
        self.log_btn.grid(row=0, column=0, sticky="w")
        self.log = ctk.CTkTextbox(bottom, height=110, fg_color=TILE, text_color=MUTED,
                                  font=self.f_small, corner_radius=12)
        self.log.configure(state="disabled")

    def _load_settings(self) -> None:
        s = self.ctrl.settings
        self.ssid_var.set(s.ssid)
        self.pw_var.set(s.password)
        self.ttl_var.set(s.fix_ttl)

    # ---------- rendu ----------
    def _render_hero(self) -> None:
        s = self.ctrl.settings if self.active else self._form_settings()
        self.hero_ssid_var.set(s.ssid)
        self.hero_pw_var.set(s.password)
        shown = s.password if self._password_visible else "•" * len(s.password)
        self.hero_pw_label.configure(text=shown)
        self.eye.configure(text="Masquer" if self._password_visible else "Afficher")
        color = AMBER if self.active else MUTED
        self.lamp.configure(fg_color=color)
        self.state_label.configure(text_color=color)
        self.hero.configure(border_color=AMBER if self.active else HERO)
        self.hero_ssid_label.configure(text_color=TEXT if self.active else MUTED)
        if self.active:
            self.action.configure(text="Arrêter le partage", fg_color="transparent",
                                  border_width=2, border_color=AMBER, text_color=AMBER,
                                  hover_color=TILE)
            self.form_hint.configure(text="Arrêtez le partage pour modifier ces réglages.")
            self.guide_label.configure(
                text="Sur le téléphone ou la tablette, choisissez ce réseau Wi-Fi "
                     "et saisissez ce mot de passe.")
        else:
            self.action.configure(text="Démarrer le partage", fg_color=TEXT,
                                  border_width=0, text_color=BASE, hover_color="#C9D6DF")
            self.form_hint.configure(text="")
            self.guide_label.configure(text="Démarrez le partage pour créer ce réseau Wi-Fi.")

    def _render_clients(self, clients) -> None:
        for row in self.client_rows:
            row.destroy()
        self.client_rows = []
        self.count_label.configure(text=str(len(clients)),
                                   text_color=TEXT if clients else MUTED)
        if not clients:
            if self.active:
                text = f"Personne pour l'instant. Connectez-vous à « {self.ctrl.settings.ssid} »."
            else:
                text = "Démarrez le partage pour accueillir des appareils."
            self.empty_label.configure(text=text)
            self.empty_label.pack(fill="x", padx=10, pady=10)
            return
        self.empty_label.pack_forget()
        for c in clients:
            row = ctk.CTkFrame(self.clients_box, fg_color=HERO, corner_radius=8)
            row.pack(fill="x", padx=4, pady=3)
            self._label(row, c.name or "Appareil sans nom", font=self.f_body).pack(
                fill="x", padx=10, pady=(6, 0))
            detail = "   ".join(x for x in (c.ip, c.mac) if x)
            self._label(row, detail, color=MUTED, font=self.f_small).pack(
                fill="x", padx=10, pady=(0, 6))
            self.client_rows.append(row)

    # ---------- petites actions UI ----------
    def _toggle_password(self) -> None:
        self._password_visible = not self._password_visible
        self.pw_entry.configure(show="" if self._password_visible else "•")
        self._render_hero()

    def _toggle_log(self) -> None:
        self._log_visible = not self._log_visible
        if self._log_visible:
            self.log.grid(row=1, column=0, sticky="ew", pady=(4, 0))
            self.log_btn.configure(text="Masquer le journal")
        else:
            self.log.grid_remove()
            self.log_btn.configure(text="Afficher le journal")

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", f"[{time.strftime('%H:%M:%S')}] {text}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.action.configure(state="disabled" if busy else "normal")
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
            self.notice_var.set(warnings[0])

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
        self.wan_var.set(st.wan or "Aucune connexion détectée")
        if not self.busy:
            self.state_var.set("Partage actif" if st.active else "Partage arrêté")
            self._set_busy(False)
        self._render_hero()
        self._render_clients(st.clients if st.active else [])

    # ---------- démarrer / arrêter ----------
    def _form_settings(self) -> Settings:
        return Settings(ssid=self.ssid_var.get(), password=self.pw_var.get(),
                        fix_ttl=bool(self.ttl_var.get()))

    def _on_action(self) -> None:
        if self.busy:
            return
        self.notice_var.set("")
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
            self.notice_var.set(msg)
            messagebox.showerror("Reshare", msg, parent=self.root)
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
    root = make_root()
    ReshareWindow(root, controller)
    root.mainloop()
