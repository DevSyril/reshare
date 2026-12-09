# Reshare GUI : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** une appli graphique Python (tkinter), identique sous Windows et
Linux. Elle démarre et arrête un point d'accès Wi-Fi qui repartage la
connexion du PC, et contourne le blocage TTL=1 du réseau amont.

**Architecture :**
- Une fenêtre tkinter qui passe par un `AppController`. Celui-ci est testable
  sans Tk et ne parle qu'à une interface commune `Backend`.
- Le backend Linux pilote `connectiy.sh` (existant, légèrement retouché) via
  `pkexec`.
- Le backend Windows pilote le point d'accès mobile via WinRT et lance un
  correcteur TTL basé sur WinDivert 2.2.2 (appelé par `ctypes`).
- L'exe Windows est construit par GitHub Actions.

**Tech Stack :** Python 3.11+, tkinter/ttk, pytest, paquets `winrt-*`
(pywinrt, Windows uniquement), WinDivert 2.2.2, PyInstaller, GitHub Actions,
bash (`connectiy.sh`).

**Spec :** `docs/superpowers/specs/2026-12-09-reshare-gui-design.md`

## Global Constraints

- Python ≥ 3.11. Aucune dépendance runtime côté Linux, hors bibliothèque
  standard.
- Dépendances Windows : `winrt-runtime`, `winrt-Windows.Foundation`,
  `winrt-Windows.Foundation.Collections`,
  `winrt-Windows.Networking.NetworkOperators`,
  `winrt-Windows.Networking.Connectivity`, `winrt-Windows.Networking`
  (marqueur `sys_platform == "win32"`).
- WinDivert **2.2.2**, archive
  `https://github.com/basil00/WinDivert/releases/download/v2.2.2/WinDivert-2.2.2-A.zip`,
  SHA-256 `63cb41763bb4b20f600b6de04e991a9c2be73279e317d4d82f237b150c5f3f15`.
  Fichiers utilisés : `x64/WinDivert.dll` et `x64/WinDivert64.sys`.
- Le TTL est remis à **64**. Seuls les paquets IPv4 entrants sur l'interface
  internet sont concernés.
- Nom du réseau : 1 à 32 octets UTF-8. Mot de passe : 8 à 63 caractères
  ASCII imprimables.
- Réglages par défaut : SSID `Reshare-AP`, mot de passe aléatoire de 12
  caractères alphanumériques au premier lancement, `fix_ttl=True`.
- Fichier de réglages : `%APPDATA%\Reshare\settings.json` sous Windows,
  `$XDG_CONFIG_HOME/reshare/settings.json` (sinon
  `~/.config/reshare/settings.json`) sous Linux.
- Textes visibles par l'utilisateur en **français**.
- Rafraîchissement de l'état toutes les **2,5 s**, jamais dans le thread Tk.
- La logique réseau de `connectiy.sh` (iptables, hostapd, dnsmasq) ne change
  pas.

## Review Focus

1. **Nom du réseau ou mot de passe avec `"`, `$`, `` ` ``, espace ou `'`
   (Linux).** La config est *sourcée* par bash et exécutée en root : ces
   valeurs doivent arriver intactes, sans qu'aucune commande soit exécutée.
   → Test dans la tâche 3.
2. **L'utilisateur annule la demande d'autorisation** (pkexec code 126/127 ;
   UAC refusé, donc pas d'exe lancé). On attend le message « Autorisation
   refusée. », un état qui reste inactif et pas de traceback.
   → Test dans la tâche 3.
3. **Aucune connexion internet au démarrage** (pas de route par défaut, ou
   pas de profil internet sous Windows). On attend un message clair, pas de
   crash. → Tests dans les tâches 3 et 5.
4. **Carte incapable de partager son propre Wi-Fi** (sonde AP+STA en échec ;
   `TetheringCapability` ≠ `ENABLED`). On attend un message qui propose un
   câble ou une 2e clé Wi-Fi. → Tests dans les tâches 3 et 5.
5. **Fermeture de la fenêtre pendant un partage, ou erreur pendant un
   démarrage à moitié fait sous Windows.** Le point d'accès est arrêté, le
   correcteur TTL fermé, et il ne reste rien d'actif que l'appli aurait
   démarré. → Tests dans les tâches 5 et 6.

---

### Task 1: Squelette du projet et réglages

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `reshare/__init__.py`,
  `reshare/settings.py`, `tests/test_settings.py`

**Interfaces:**
- Produces :
  - `@dataclass Settings(ssid: str = "Reshare-AP", password: str = "", fix_ttl: bool = True)`
  - `validate(s: Settings) -> list[str]` : messages d'erreur en français ;
    liste vide si tout est valide.
  - `generate_password(length: int = 12) -> str` : utilise `secrets`.
  - `config_dir() -> pathlib.Path`
  - `class SettingsStore(path: Path)` avec `load() -> Settings` et
    `save(s: Settings) -> None`.
    - `load()` sur un fichier absent ou corrompu renvoie les valeurs par
      défaut avec un mot de passe généré, puis sauvegarde.
    - `save()` crée le dossier. Sous POSIX, le fichier est en mode `0o600`.

- [ ] **Step 1 : `git init`**, puis `.gitignore` (`__pycache__/`, `dist/`,
  `build/`, `*.egg-info/`, `packaging/windivert/`).
  `pyproject.toml` contient : nom `reshare`, `requires-python >=3.11`, les
  dépendances Windows avec marqueur, l'extra `dev = ["pytest",
  "pyinstaller"]`, et `[tool.pytest.ini_options] testpaths=["tests"]`.
- [ ] **Step 2 : tests qui échouent**

```python
def test_validate_accepts_defaults_with_password():
    assert validate(Settings(password="abcdefgh")) == []

@pytest.mark.parametrize("ssid", ["", "x" * 33, "é" * 17])   # 34 octets
def test_validate_rejects_bad_ssid(ssid):
    assert validate(Settings(ssid=ssid, password="abcdefgh"))

@pytest.mark.parametrize("pw", ["short", "x" * 64, "motdepassé1", "tab\there1"])
def test_validate_rejects_bad_password(pw):
    assert validate(Settings(password=pw))

def test_generate_password_valid_and_random():
    a, b = generate_password(), generate_password()
    assert len(a) == 12 and a.isalnum() and a != b

def test_store_roundtrip_and_defaults(tmp_path):
    st = SettingsStore(tmp_path / "sub" / "settings.json")
    s = st.load()
    assert s.ssid == "Reshare-AP" and s.fix_ttl and validate(s) == []
    s.ssid = 'Mon "AP" $HOME'
    st.save(s)
    assert SettingsStore(st.path).load() == s

def test_store_corrupt_file_falls_back(tmp_path):
    p = tmp_path / "settings.json"; p.write_text("{pas du json")
    assert validate(SettingsStore(p).load()) == []
```

- [ ] **Step 3 :** `pytest tests/test_settings.py -v` doit échouer
  (ImportError).
- [ ] **Step 4 : implémenter `reshare/settings.py`.**
- [ ] **Step 5 :** `pip install -e .[dev] && pytest -v` doit passer
  (PASS).
- [ ] **Step 6 : commit** `feat: squelette du projet et réglages`

---

### Task 2: Retouches de `connectiy.sh`

**Files:**
- Modify : `connectiy.sh`
  - recherche du fichier de config (lignes 17-26)
  - `RUN_DIR` (l. 31)
  - `build_dnsmasq_conf`
  - `cmd_status`
  - le `case` final
- Test : `tests/test_connectiy_sh.py`

**Interfaces:**
- Produces (consommé par la tâche 3) :
  - `connectiy.sh [-c CONFIG] {start|stop|status [--machine]|check}`. Le
    fichier de config est cherché dans cet ordre : `-c`, puis
    `$CONNECTIY_CONF`, puis les emplacements actuels.
  - `RUN_DIR="${CONNECTIY_RUN_DIR:-/run/connectiy}"`. Cette variable sert
    uniquement aux tests.
  - dnsmasq écrit ses baux dans `dhcp-leasefile=$RUN_DIR/leases`.
  - `status --machine` n'exige pas root et sort avec le code 0. Il écrit
    sur stdout, une entrée par ligne :
    - `STATE=active` ou `STATE=inactive`
    - `WAN=<iface>` (si actif)
    - zéro ou plusieurs `CLIENT=<mac> <ip|-> <nom|->`
  - Les clients sont les MAC de `iw dev $AP_INTERFACE station dump`
    (lignes `Station <mac>`), enrichies par `$RUN_DIR/leases` (format
    dnsmasq : `expiry mac ip hostname clientid` ; `*` comme nom donne `-`).

- [ ] **Step 1 : tests qui échouent** (pytest qui lance `bash`, ignorés si
  bash est absent).
  - Ils créent un dossier temporaire contenant une config et un `RUN_DIR`
    simulé avec un `state` et des `leases`.
  - Ils placent dans `PATH` un faux `iw` qui affiche deux lignes
    `Station aa:bb:cc:dd:ee:01 (on wlan_ap)` et `Station
    aa:bb:cc:dd:ee:02 (on wlan_ap)`.

```python
def test_status_machine_inactive(env):          # pas de fichier state
    assert run(env, "status", "--machine").stdout.splitlines() == ["STATE=inactive"]

def test_status_machine_active_lists_clients(env_active):
    lines = run(env_active, "status", "--machine").stdout.splitlines()
    assert lines[:2] == ["STATE=active", "WAN=wlp2s0"]
    assert "CLIENT=aa:bb:cc:dd:ee:01 10.42.0.12 Pixel-7" in lines
    assert "CLIENT=aa:bb:cc:dd:ee:02 - -" in lines      # pas de bail

def test_dash_c_selects_config(env):
    # config avec AP_INTERFACE=testap ; le status humain affiche ce nom
    assert "inactif" in run(env, "-c", env.conf, "status").stdout
```

- [ ] **Step 2 :** `pytest tests/test_connectiy_sh.py -v` doit échouer
  (FAIL).
- [ ] **Step 3 : implémenter.**
  - Parser `-c` avant le `case`.
  - Ajouter `dhcp-leasefile`.
  - Ajouter `cmd_status_machine`.
  - Garder `cmd_status` inchangé pour un humain.
- [ ] **Step 4 :** `pytest -v` doit passer, et `shellcheck connectiy.sh`
  (s'il est installé) ne doit signaler aucun nouvel avertissement.
- [ ] **Step 5 : commit** `feat(connectiy): option -c, baux DHCP, status --machine`

---

### Task 3: Interface `Backend` et backend Linux

**Files:**
- Create :
  - `reshare/backend/__init__.py`
  - `reshare/backend/base.py`
  - `reshare/backend/linux.py`
  - `tests/test_backend_linux.py`

**Interfaces:**
- Consumes : la CLI de la tâche 2, et `Settings` de la tâche 1.
- Produces :
  - Dans `base.py` :
    - `@dataclass Client(mac: str, ip: str | None, name: str | None)`
    - `@dataclass Status(active: bool, wan: str | None, clients: list[Client])`
    - `class BackendError(Exception)` : son message est en français, prêt
      à afficher.
    - `class Backend(ABC)` avec :
      - `check() -> list[str]` : avertissements bloquants, liste vide si
        tout est OK.
      - `start(s: Settings) -> None`
      - `stop() -> None`
      - `status() -> Status`
  - Dans `__init__.py` : `get_backend() -> Backend`, qui renvoie
    `WindowsBackend` si `sys.platform == "win32"`, `LinuxBackend` si
    `sys.platform.startswith("linux")`, et lève `BackendError` sinon.
  - Dans `linux.py` :
    - `LinuxBackend(script: Path | None = None, conf_path: Path | None = None, runner=subprocess.run)`.
      Par défaut, `script` vaut `connectiy.sh` à la racine du dépôt et
      `conf_path` vaut `config_dir()/connectiy.conf`.
    - `render_conf(s: Settings, template: str) -> str` : remplace les lignes
      `SSID=`, `WPA_PASSPHRASE=` et `FIX_TTL=` du `connectiy.conf` livré,
      avec des valeurs passées par `shlex.quote`.
    - `parse_machine_status(text: str) -> Status`

- [ ] **Step 1 : tests qui échouent.** `runner` est un faux qui enregistre
  l'argv et renvoie un `CompletedProcess`.

```python
def test_render_conf_is_injection_safe(tmp_path):
    s = Settings(ssid='a"b$(touch X)`id`', password="p'w $HOME x", fix_ttl=False)
    conf = tmp_path / "c.conf"; conf.write_text(render_conf(s, TEMPLATE))
    out = subprocess.run(["bash", "-c", f'. "{conf}"; printf "%s\\n%s\\n%s" "$SSID" "$WPA_PASSPHRASE" "$FIX_TTL"'],
                         cwd=tmp_path, capture_output=True, text=True).stdout
    assert out.splitlines() == [s.ssid, s.password, "no"]
    assert not (tmp_path / "X").exists()

def test_parse_machine_status():
    st = parse_machine_status("STATE=active\nWAN=wlp2s0\nCLIENT=aa:bb:cc:dd:ee:01 10.42.0.12 Pixel-7\nCLIENT=aa:bb:cc:dd:ee:02 - -\n")
    assert st == Status(True, "wlp2s0", [Client("aa:bb:cc:dd:ee:01", "10.42.0.12", "Pixel-7"),
                                          Client("aa:bb:cc:dd:ee:02", None, None)])

def test_start_uses_pkexec_with_conf(fake_runner, backend):
    backend.start(Settings(password="abcdefgh"))
    assert fake_runner.argv[0][:1] == ["pkexec"] and fake_runner.argv[0][-3:] == ["-c", str(backend.conf_path), "start"]

@pytest.mark.parametrize("code", [126, 127])
def test_start_auth_cancelled(code, backend_returning):
    with pytest.raises(BackendError, match="Autorisation refusée"):
        backend_returning(code, "").start(Settings(password="abcdefgh"))

def test_start_script_error_is_cleaned(backend_returning):
    err = "\x1b[1;31mErreur : Aucune route par defaut : la machine est-elle connectee a internet ?\x1b[0m\n"
    with pytest.raises(BackendError) as e:
        backend_returning(1, err).start(Settings(password="abcdefgh"))
    assert str(e.value) == "Aucune route par defaut : la machine est-elle connectee a internet ?"

def test_start_ap_sta_unsupported_hint(backend_returning):
    err = "Erreur : Echec de la creation de l'interface AP sur phy0. ...\n"
    with pytest.raises(BackendError, match="câble ou une seconde clé Wi-Fi"):
        backend_returning(1, err).start(Settings(password="abcdefgh"))
```

- [ ] **Step 2 :** `pytest tests/test_backend_linux.py -v` doit échouer
  (FAIL).
- [ ] **Step 3 : implémenter.**
  - `start` : écrire la config avec `render_conf` (mode 600), puis lancer
    `pkexec <script> -c <conf> start`.
  - `stop` : `pkexec <script> -c <conf> stop`.
  - `status` : lance `bash <script> -c <conf> status --machine` sans pkexec.
  - `check` : vérifie seulement que `pkexec`, `iw`, `hostapd`, `dnsmasq` et
    `iptables` sont présents (`shutil.which`, en cherchant aussi dans
    `/usr/sbin` et `/sbin`). La sonde matérielle, elle, a lieu dans `start`.
  - Erreurs :
    - on retire les codes ANSI et le préfixe `Erreur : `, puis on lève
      `BackendError` avec la dernière ligne `Erreur` de stderr ;
    - si cette ligne contient `AP+STA` ou `interface AP`, on ajoute :
      « Votre carte ne permet pas de partager son propre Wi-Fi : branchez un
      câble ou une seconde clé Wi-Fi. »
- [ ] **Step 4 :** `pytest -v` doit passer (PASS).
- [ ] **Step 5 : commit** `feat: interface Backend et backend Linux`

---

### Task 4: Correcteur TTL (Windows)

**Files:**
- Create :
  - `reshare/backend/ttl.py` (logique pure, multiplateforme)
  - `reshare/backend/ttlfix_windows.py` (ctypes WinDivert)
  - `tests/test_ttl.py`

**Interfaces:**
- Produces :
  - Dans `ttl.py` :
    - `ipv4_checksum(header: bytes) -> int` : calculé avec le champ
      checksum mis à zéro.
    - `rewrite_ttl(packet: bytearray, ttl: int = 64) -> bool` : modifie le
      paquet en place et recalcule le checksum de l'en-tête IP. Renvoie
      False sans rien toucher si ce n'est pas de l'IPv4 (version ≠ 4), si
      la longueur est inférieure à IHL×4, ou si TTL ≥ `ttl`.
  - Dans `ttlfix_windows.py` :
    - `wan_interface_index() -> int` : `iphlpapi.GetBestInterface` vers
      `8.8.8.8`, lève `BackendError` en cas d'échec.
    - `class TtlFixer(if_index: int, dll_path: Path)` avec `start()` (thread
      daemon) et `stop()` (`WinDivertShutdown(h, 3)`, join 2 s, puis
      `WinDivertClose`).
    - Filtre :
      `f"inbound and ip and ifIdx == {if_index} and ip.TTL < 64"`,
      couche `0` (NETWORK), priorité `0`, drapeaux `0`.
    - Adresse WinDivert : buffer opaque de **80 octets**, renvoyé tel quel
      à `WinDivertSend`.
    - Buffer paquet : 65535 octets.
    - `WinDivertOpen` renvoie `INVALID_HANDLE_VALUE` (-1) en cas d'échec :
      on lève `BackendError("Impossible de charger le pilote WinDivert
      (droits administrateur requis).")`.
    - `dll_path` par défaut : `Path(getattr(sys, "_MEIPASS", <dossier du
      module>)) / "WinDivert.dll"`.

- [ ] **Step 1 : tests qui échouent**

```python
# en-tête IPv4 réel (20 octets) + 4 octets de charge, TTL=1, checksum correct
PKT = bytes.fromhex("4500001800004000" "0111" "0000" "c0a80001" "0a2a000c" "deadbeef")

def fixed(p): b = bytearray(p); b[10:12] = ipv4_checksum(b[:20]).to_bytes(2, "big"); return b

def test_rewrite_sets_ttl_and_valid_checksum():
    b = fixed(PKT); assert rewrite_ttl(b)
    assert b[8] == 64 and ipv4_checksum(b[:20]) == int.from_bytes(b[10:12], "big")
    assert b[20:] == PKT[20:]

def test_rewrite_ignores_high_ttl_ipv6_and_truncated():
    hi = fixed(PKT); hi[8] = 64; assert not rewrite_ttl(hi)
    v6 = bytearray(b"\x60" + bytes(39)); assert not rewrite_ttl(v6)
    assert not rewrite_ttl(bytearray(PKT[:10]))

def test_rewrite_handles_ip_options():   # IHL=6
    b = bytearray.fromhex("4600001c00004000" "0111" "0000" "c0a80001" "0a2a000c" "01010101" "deadbeef")
    b[10:12] = ipv4_checksum(b[:24]).to_bytes(2, "big")
    assert rewrite_ttl(b) and ipv4_checksum(b[:24]) == int.from_bytes(b[10:12], "big")
```

- [ ] **Step 2 :** `pytest tests/test_ttl.py -v` doit échouer (FAIL).
- [ ] **Step 3 : implémenter `ttl.py`, puis `ttlfix_windows.py`.**
  `ttlfix_windows.py` n'importe `ctypes.windll` qu'à l'appel, pour que
  l'import du module reste possible sous Linux. La boucle fait Recv, puis
  `rewrite_ttl`, puis Send. Elle s'arrête quand Recv échoue après
  `Shutdown`.
- [ ] **Step 4 :** `pytest -v` doit passer, et
  `python -c "import reshare.backend.ttlfix_windows"` ne doit pas échouer
  sous Linux.
- [ ] **Step 5 : commit** `feat: correcteur TTL (réécriture IPv4 + WinDivert)`

---

### Task 5: Backend Windows (point d'accès mobile)

**Files:**
- Create : `reshare/backend/windows.py`, `tests/test_backend_windows.py`

**Interfaces:**
- Consumes :
  - `Backend`, `Status`, `Client` et `BackendError` (tâche 3)
  - `TtlFixer` et `wan_interface_index` (tâche 4)
- Produces :
  - `WindowsBackend(api: HotspotApi | None = None, fixer_factory=None)`
  - `class HotspotApi` : une fine couche au-dessus de WinRT, la seule partie
    non testée sous Linux. Méthodes :
    - `capability() -> str` (`"enabled"` ou un autre nom en minuscules,
      `"no_internet"` s'il n'y a pas de profil internet)
    - `is_on() -> bool`
    - `configure(ssid, password)`
    - `start() -> tuple[bool, str]`
    - `stop() -> tuple[bool, str]`
    - `clients() -> list[Client]`
    - `wan_name() -> str | None`
  - Le vrai `HotspotApi` repose sur :
    - `NetworkInformation.get_internet_connection_profile()`
    - `NetworkOperatorTetheringManager.get_tethering_capability_from_connection_profile`
    - `NetworkOperatorTetheringManager.create_from_connection_profile`
    - `get_current_access_point_configuration()` (`.ssid`, `.passphrase`)
      puis `configure_access_point_async`
    - `start_tethering_async()` / `stop_tethering_async()`, avec un
      résultat dont on lit `.status` et `.additional_error_message`
    - `get_tethering_clients()` (`.mac_address`,
      `.host_names[0].display_name`)
    - `tethering_operational_state`

    Les appels async passent par `asyncio.run`. `wan_name` vient de
    `profile.profile_name`.

- [ ] **Step 1 : tests qui échouent**, avec un `FakeApi` et un faux fixer
  qui enregistre les appels.

```python
def test_check_reports_no_internet():
    assert "Aucune connexion internet" in WindowsBackend(FakeApi(capability="no_internet")).check()[0]

def test_check_reports_unsupported_adapter():
    msg = WindowsBackend(FakeApi(capability="disabled_by_hardware_limitation")).check()[0]
    assert "câble ou une seconde clé Wi-Fi" in msg

def test_start_order_fixer_then_hotspot(calls):
    WindowsBackend(FakeApi(), fixer_factory=calls.factory).start(Settings(password="abcdefgh"))
    assert calls.log == ["fixer.start", "configure", "hotspot.start"]

def test_start_without_fix_ttl_skips_fixer(calls):
    WindowsBackend(FakeApi(), fixer_factory=calls.factory).start(Settings(password="abcdefgh", fix_ttl=False))
    assert "fixer.start" not in calls.log

def test_failed_hotspot_start_rolls_back(calls):
    api = FakeApi(start_result=(False, "Wi-Fi désactivé"))
    with pytest.raises(BackendError, match="Wi-Fi désactivé"):
        WindowsBackend(api, fixer_factory=calls.factory).start(Settings(password="abcdefgh"))
    assert calls.log[-1] == "fixer.stop" and not api.is_on()

def test_stop_order_hotspot_then_fixer(calls):
    b = WindowsBackend(FakeApi(), fixer_factory=calls.factory)
    b.start(Settings(password="abcdefgh")); b.stop()
    assert calls.log[-2:] == ["hotspot.stop", "fixer.stop"]

def test_status_maps_clients():
    st = WindowsBackend(FakeApi(on=True, clients=[Client("aa:..:01", None, "iPad")], wan="Wi-Fi Ecole")).status()
    assert st == Status(True, "Wi-Fi Ecole", [Client("aa:..:01", None, "iPad")])
```

- [ ] **Step 2 :** `pytest tests/test_backend_windows.py -v` doit échouer
  (FAIL).
- [ ] **Step 3 : implémenter.**
  - `check()` renvoie :
    - pour `no_internet` : « Aucune connexion internet à partager. »
    - pour toute autre capacité que `enabled` : « Votre carte ne permet pas
      de partager son propre Wi-Fi : branchez un câble ou une seconde clé
      Wi-Fi. (raison : <cap>) »
  - `start()` appelle `check()` et lève `BackendError` au premier message.
  - Le vrai `HotspotApi` importe `winrt` dans `__init__`, pour que le
    module reste importable sous Linux.
- [ ] **Step 4 :** `pytest -v` doit passer (PASS).
- [ ] **Step 5 : commit** `feat: backend Windows (hotspot WinRT + TTL)`

---

### Task 6: Contrôleur et fenêtre

**Files:**
- Create :
  - `reshare/controller.py`
  - `reshare/gui.py`
  - `reshare/__main__.py`
  - `tests/test_controller.py`

**Interfaces:**
- Consumes : `Backend`, `get_backend`, `BackendError`, `Status` (tâche 3),
  et `Settings`, `SettingsStore`, `validate`, `config_dir` (tâche 1).
- Produces :
  - `AppController(backend: Backend, store: SettingsStore)` avec :
    - `settings: Settings`
    - `start(s: Settings) -> None` : valide (`BackendError` avec les
      messages joints par `\n`), sauvegarde, appelle `backend.start` et
      note `started_by_us = True`.
    - `stop() -> None`
    - `refresh() -> Status` : en cas d'échec, renvoie le dernier état
      connu.
    - `on_close() -> bool` : vrai si un arrêt est nécessaire avant de
      quitter, c'est-à-dire si le partage est actif et a été démarré par
      l'appli.
  - `gui.run(controller: AppController) -> None`
  - `python -m reshare`

- [ ] **Step 1 : tests qui échouent** (avec un `FakeBackend`)

```python
def test_start_invalid_settings_never_calls_backend(ctrl, fake):
    with pytest.raises(BackendError, match="8 à 63"):
        ctrl.start(Settings(password="court"))
    assert fake.calls == []

def test_start_saves_settings(ctrl, store):
    ctrl.start(Settings(ssid="Maison", password="abcdefgh"))
    assert store.load().ssid == "Maison"

def test_on_close_requires_stop_only_if_we_started(ctrl, fake):
    fake.active = True;  assert ctrl.on_close() is False     # partage préexistant
    ctrl.start(Settings(password="abcdefgh")); assert ctrl.on_close() is True

def test_refresh_survives_backend_error(ctrl, fake):
    first = ctrl.refresh(); fake.fail_status = True
    assert ctrl.refresh() == first
```

- [ ] **Step 2 :** `pytest tests/test_controller.py -v` doit échouer
  (FAIL).
- [ ] **Step 3 : implémenter le contrôleur, puis `gui.py`** selon la
  maquette de la spec.
  - Champs : nom du réseau, mot de passe avec bouton 👁, case « Corriger le
    TTL (réseau bloquant) », bouton Démarrer/Arrêter, ligne d'état,
    `ttk.Treeview` des clients, journal repliable.
  - Les appels backend passent par `threading.Thread`, et les résultats
    reviennent par `root.after`.
  - Le bouton est désactivé pendant une opération.
  - Les erreurs s'affichent avec `messagebox.showerror("Reshare", str(e))`.
  - À la fermeture : si `on_close()` est vrai, on pose la question
    « Arrêter le partage ? », puis on appelle `stop()` avant
    `root.destroy()`.
  - Au démarrage, `check()` est lancé et ses avertissements s'affichent
    dans la ligne d'état.
  - Dans `__main__` : `AppController(get_backend(),
    SettingsStore(config_dir()/"settings.json"))`, puis `gui.run`.
- [ ] **Step 4 :** `pytest -v` doit passer. Ensuite, test manuel Linux :
  `python -m reshare` ouvre la fenêtre, Démarrer demande le mot de passe
  pkexec, un téléphone se connecte et apparaît dans la liste en moins de
  5 s, et Arrêter remet `ip link` / `iptables -S` dans l'état initial.
- [ ] **Step 5 : commit** `feat: fenêtre tkinter et contrôleur`

---

### Task 7: Packaging, CI et README

**Files:**
- Create :
  - `packaging/reshare.spec`
  - `packaging/fetch_windivert.py`
  - `.github/workflows/build.yml`
  - `packaging/reshare.desktop`
  - `README.md`

**Interfaces:**
- Consumes : `python -m reshare` (tâche 6), et `dll_path` via `_MEIPASS`
  (tâche 4).

- [ ] **Step 1 : `packaging/fetch_windivert.py <dest>`.**
  - Télécharge l'archive des Global Constraints et vérifie son SHA-256 (sort
    avec le code 1 s'il ne correspond pas).
  - Extrait `x64/WinDivert.dll` et `x64/WinDivert64.sys` dans `<dest>`.
  - Test : `tests/test_fetch_windivert.py` vérifie la fonction
    `verify_sha256(path, expected) -> bool` sur un fichier temporaire.
- [ ] **Step 2 : `packaging/reshare.spec`.**
  - Exe en un seul fichier, fenêtré, nom `Reshare`.
  - `uac_admin=True`.
  - `binaries` : les deux fichiers WinDivert à la racine `.`.
  - `hiddenimports` : les modules `winrt.windows.*` utilisés.
- [ ] **Step 3 : `.github/workflows/build.yml`.**
  - Déclencheurs : `push`, `pull_request`, et les tags `v*`.
  - Job `test` en matrice `ubuntu-latest` + `windows-latest`, Python 3.11 :
    `pip install -e .[dev]` puis `pytest -v`.
  - Job `build-windows` (dépend de `test`) sur `windows-latest` :
    - `python packaging/fetch_windivert.py packaging/windivert`
    - `pyinstaller packaging/reshare.spec`
    - `actions/upload-artifact@v4` avec `dist/Reshare.exe`
    - sur un tag : `softprops/action-gh-release@v2` avec le même fichier.
- [ ] **Step 4 : `packaging/reshare.desktop`** (`Exec=python3 -m
  reshare`, `Terminal=false`, `Categories=Network;`) et **`README.md`**
  (en français).
  - Ce que fait l'outil.
  - Installation Linux (`apt install hostapd dnsmasq iw iptables`, puis
    `python -m reshare`).
  - Récupérer l'exe depuis l'onglet Actions ou Releases.
  - **Checklist de test Windows** :
    1. L'UAC s'affiche.
    2. La fenêtre indique la connexion partagée.
    3. Démarrer active le point d'accès.
    4. Un téléphone se connecte **et** navigue (le test clé sur le réseau
       bloquant).
    5. Décocher « Corriger le TTL » puis redémarrer : le téléphone n'a plus
       internet, ce qui confirme le diagnostic.
    6. Fermer la fenêtre arrête le point d'accès.
    7. Tuer le processus via le Gestionnaire des tâches : la navigation du
       PC reste normale.
  - Licence de WinDivert (LGPLv3 / GPLv2).
- [ ] **Step 5 : vérifier** localement que `python
  packaging/fetch_windivert.py /tmp/wd` télécharge l'archive et que
  l'empreinte correspond. Vérifier aussi que `pytest -v` passe.
- [ ] **Step 6 : commit** `build: exe Windows via GitHub Actions, README`.
  Créer le dépôt GitHub et pousser **uniquement avec l'accord de
  l'utilisateur**.
