# Reshare : interface graphique de partage de connexion (Windows + Linux)

Date : 2026-12-09
Statut : validé

## Intention

Un petit logiciel graphique qui repartage la connexion internet d'un PC en
point d'accès Wi-Fi, auquel se connectent tablettes, téléphones et autres PC.
Il doit fonctionner sur un réseau qui bloque le partage.

Le blocage connu : le réseau amont envoie ses paquets avec **TTL=1**. Le PC
les reçoit normalement, mais dès qu'il doit les relayer vers un client, le
système les jette, car le TTL passerait à 0. Résultat : les clients se
connectent au point d'accès mais n'ont pas internet.

- **Linux** : c'est résolu par `connectiy.sh` (règle iptables `mangle
  PREROUTING -j TTL --ttl-set 64`).
- **Windows** : le point d'accès mobile intégré échoue sur ce réseau.
  Connectify passe, parce qu'il gère lui-même le relais des paquets.

## Objectifs

- Une seule appli graphique, avec la même interface sous Windows et Linux.
- Démarrer et arrêter un point d'accès Wi-Fi qui partage la connexion active.
- Contourner le blocage TTL=1 sur les deux systèmes.
- Sous Windows : un `.exe` autonome, que l'utilisateur teste sur sa machine.
- Arrêt propre : à la fermeture, le réseau revient exactement à son état
  initial. C'est déjà le cas du script Linux, et Windows doit faire pareil.

## Hors périmètre

- Android, iPad et macOS comme machine qui partage. Ils restent des clients.
- Les autres blocages : portail captif, détection du partage par analyse du
  trafic, isolation des clients. À reprendre plus tard, éventuellement avec
  l'option 2 ci-dessous.
- IPv6 : le partage de Windows (ICS) est IPv4, et le script Linux aussi.

## Ce qui serait un échec

- L'appli laisse le réseau du PC cassé après un arrêt ou un plantage, par
  exemple avec le TTL modifié en permanence, le partage resté actif ou une
  interface fantôme.
- Il faut ouvrir un terminal ou éditer un fichier pour l'usage courant.

## Approches envisagées

1. **Point d'accès intégré + correctif TTL** *(choisie)*. Sous Windows, on
   pilote le « Point d'accès mobile » via l'API WinRT
   `NetworkOperatorTetheringManager`. En parallèle, un module WinDivert remet
   à 64 le TTL des paquets IPv4 entrants sur l'interface internet, avant que
   Windows ne les relaie. C'est l'équivalent exact de la règle iptables.
   Sous Linux, on réutilise `connectiy.sh`. Peu de code, même logique des
   deux côtés.
2. **Relais maison à la Connectify.** Le point d'accès Windows ne sert que
   pour la radio, et l'appli capture le trafic des clients puis le
   ré-émet elle-même. C'est plus robuste face à une détection avancée, mais
   c'est un vrai routeur à écrire (plusieurs semaines). C'est la piste
   d'évolution si l'option 1 ne suffit plus.
3. **Proxy HTTP/SOCKS.** Chaque client doit configurer le proxy à la main.
   C'est pénible, et certaines applis l'ignorent.

L'option 1 a été choisie parce qu'elle règle le blocage réellement rencontré
avec le moins de pièces possible.

## Conception

### Architecture

```
reshare/
  connectiy.sh, connectiy.conf     # existant, moteur Linux (petites retouches)
  reshare/
    __main__.py                    # point d'entrée
    gui.py                         # fenêtre (tkinter/ttk)
    settings.py                    # réglages utilisateur (JSON)
    backend/
      base.py                      # interface commune Backend
      linux.py                     # pilote connectiy.sh via pkexec
      windows.py                   # hotspot WinRT + TTL fixer
      ttlfix_windows.py            # boucle WinDivert
  packaging/                       # spec PyInstaller, manifeste UAC
  tests/
```

Interface commune (`Backend`) :

- `check() -> rapport` : matériel compatible, droits suffisants, interface
  internet détectée.
- `start(ssid, password, fix_ttl)` et `stop()`.
- `status() -> état` : actif/inactif, interface internet, liste des clients
  (MAC, nom, IP si connue).

La fenêtre ne connaît que cette interface.

### Fenêtre

```
┌ Reshare ─────────────────────────────┐
│ Connexion partagée : Wi-Fi (wlp2s0)  │
│ Nom du réseau : [Reshare-AP       ]  │
│ Mot de passe  : [••••••••    ] (👁)  │
│ [x] Corriger le TTL (réseau bloquant)│
│                                      │
│        [ Démarrer le partage ]       │
│                                      │
│ État : actif, 2 appareils connectés  │
│  • Pixel-7       a4:..:3c 10.42.0.12 │
│  • iPad          f0:..:91 10.42.0.15 │
│ ▸ Journal                            │
└──────────────────────────────────────┘
```

- Mot de passe : 8 à 63 caractères, validé avant le démarrage.
- L'état est rafraîchi toutes les 2 à 3 s, sans bloquer l'interface :
  les opérations tournent dans un thread.
- Les erreurs s'affichent en clair, avec l'action à faire. Par exemple :
  « Votre carte ne permet pas de partager son propre Wi-Fi : branchez un
  câble ou une seconde clé Wi-Fi ».
- Fermer la fenêtre pendant un partage : on demande « Arrêter le partage ? »,
  et on arrête proprement.

### Moteur Linux

- L'appli tourne en tant qu'utilisateur et appelle `connectiy.sh` via
  `pkexec`, qui affiche une demande de mot de passe graphique.
- Retouches au script :
  - Pouvoir passer un fichier de config (`-c chemin`, ou la variable
    `CONNECTIY_CONF`), pour que l'appli fournisse le nom du réseau, le mot de
    passe et le TTL sans toucher au fichier livré.
  - `dhcp-leasefile=/run/connectiy/leases` dans la config dnsmasq.
  - Une commande `status --machine` (clé=valeur) qui donne les clients à
    partir de `iw dev <ap> station dump` et des baux DHCP.
- La logique réseau du script ne change pas.

### Moteur Windows

- **Point d'accès** : via WinRT (`winrt-Windows.Networking.NetworkOperators`,
  `winrt-Windows.Networking.Connectivity`).
  - On récupère le profil de connexion internet, puis on crée le gestionnaire
    `CreateFromConnectionProfile`.
  - On configure le réseau avec `ConfigureAccessPointAsync` (nom, mot de
    passe), puis on lance `StartTetheringAsync` / `StopTetheringAsync`.
  - Les clients viennent de `GetTetheringClients()`.
- **Correctif TTL** : WinDivert 2.x, filtre `inbound and ip and ifIdx == <WAN>
  and ip.TTL < 64`. On met TTL=64, on recalcule le checksum et on réinjecte.
  - Il tourne dans un thread dédié, démarré avant le point d'accès et arrêté
    après lui.
  - Si le processus meurt, la poignée WinDivert se ferme et le trafic
    redevient normal tout seul. Le réseau du PC ne peut donc pas rester cassé.
- **Droits** : l'exe demande les droits administrateur au lancement
  (manifeste UAC), car WinDivert l'exige.
- **Arrêt propre** : on arrête le point d'accès s'il a été démarré par l'appli,
  puis on ferme WinDivert. Au démarrage, si le point d'accès est déjà actif,
  on l'indique et on propose de le reprendre en main.

### Réglages

Fichier JSON dans le dossier de config utilisateur (`%APPDATA%\Reshare` ou
`~/.config/reshare`) : nom du réseau, mot de passe, correctif TTL (activé par
défaut). Mot de passe par défaut : généré aléatoirement au premier lancement.
Plus de `changemoi123`.

### Construction

- Python 3.11+, tkinter/ttk (inclus dans Python, donc un exe léger).
- Exe Windows en un seul fichier avec PyInstaller, qui embarque
  `WinDivert.dll` et `WinDivert64.sys` (pilote officiel signé).
- L'exe est construit par **GitHub Actions** (runner `windows-latest`), à
  chaque push et à chaque tag. Il est publié comme artefact du workflow, et
  joint à une release sur les tags. Les tests unitaires tournent sur Linux et
  sur Windows dans le même workflow.
- Linux : lancement par `python -m reshare`, et éventuellement un `.desktop`.

### Tests

- Tests unitaires de la logique pure : validation des réglages, lecture de la
  sortie de `status --machine`, réécriture TTL + checksum sur des paquets
  bruts.
- Tests manuels : sous Linux sur la machine de dev, sous Windows par
  l'utilisateur avec l'exe, sur le réseau bloquant. Les points à vérifier
  sont listés dans le README.

## Décisions de l'auteur (à vérifier)

- Nom de l'appli : « Reshare », comme le dossier.
- Interface en tkinter plutôt qu'en Qt : exe plus petit et aucune dépendance
  graphique. En contrepartie, le style est plus sobre.
- WinDivert 2.x appelé par `ctypes`, plutôt que `pydivert`. pydivert embarque
  WinDivert 1.3, plus maintenu, dont le pilote risque d'être refusé sur un
  Windows 11 récent.
- Le correctif TTL est activé par défaut, avec une case pour le désactiver.

## Laissé au développeur

- Détail du parsing et des messages d'erreur.
- Choix exact du thread ou de l'async pour WinRT dans tkinter.
