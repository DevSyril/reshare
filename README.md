# Reshare

Petit logiciel graphique qui **repartage la connexion internet d'un PC** (Windows
ou Linux) sous forme de point d'accès Wi-Fi, auquel se connectent tablettes,
téléphones et autres PC — y compris sur un réseau qui bloque le partage.

Le blocage contourné : certains réseaux envoient leurs paquets avec **TTL=1**.
Le PC les reçoit, mais dès qu'il doit les relayer vers un appareil connecté,
le système les jette. Les appareils se connectent au point d'accès mais n'ont
pas internet. Reshare remet le TTL de ces paquets à 64 avant le relais
(iptables sous Linux, pilote WinDivert sous Windows).

## Windows

1. Récupérer `Reshare.exe` :
   - dernière version publiée : onglet **Releases** du dépôt GitHub ;
   - ou n'importe quel commit : onglet **Actions** → dernier run `build` →
     artefact **Reshare-windows**.
2. Lancer `Reshare.exe` et accepter la demande d'autorisation administrateur
   (nécessaire au correctif TTL).
3. Choisir le nom du réseau et le mot de passe, puis **Démarrer le partage**.

Il faut une carte Wi-Fi capable de faire point d'accès ; pour partager le Wi-Fi
sur la même carte, son pilote doit le permettre (sinon : câble Ethernet ou
seconde clé Wi-Fi).

### Checklist de test sur le réseau bloquant

1. Au lancement, l'autorisation administrateur (UAC) est demandée.
2. La fenêtre affiche « Connexion partagée : <nom de votre réseau> ».
3. **Démarrer le partage** : l'état passe à « actif ».
4. Un téléphone se connecte au point d'accès **et navigue** (le test clé).
   Il apparaît dans la liste des appareils en quelques secondes.
5. Arrêter, **décocher « Corriger le TTL »**, redémarrer : le téléphone se
   connecte mais n'a plus internet. Cela confirme que le blocage est bien le
   TTL. (Recocher ensuite.)
6. Fermer la fenêtre pendant le partage : l'appli propose d'arrêter, le point
   d'accès s'éteint.
7. Pendant un partage, tuer `Reshare.exe` dans le Gestionnaire des tâches :
   la navigation **du PC** reste normale.

En cas d'échec, notez le message affiché et le contenu du **Journal** (en bas
de la fenêtre).

## Linux

### AppImage (le plus simple)

1. Récupérer `Reshare-x86_64.AppImage` : onglet **Releases**, ou onglet
   **Actions** → dernier run `build` → artefact **Reshare-linux**.
2. Installer les outils réseau (ils ne peuvent pas être embarqués, ils tournent
   en root) :

   ```bash
   sudo apt install hostapd dnsmasq iw iptables policykit-1
   ```

3. Rendre le fichier exécutable et le lancer :

   ```bash
   chmod +x Reshare-x86_64.AppImage
   ./Reshare-x86_64.AppImage
   ```

Au premier lancement, l'appli copie son script dans `~/.config/reshare/bin/`
(root ne peut pas lire l'intérieur d'une AppImage), puis le lance via pkexec.

### Depuis les sources

Dépendances :

```bash
sudo apt install hostapd dnsmasq iw iptables policykit-1 python3 python3-tk
pip install --user customtkinter
```

Lancer depuis le dossier du dépôt :

```bash
python3 -m reshare
```

Démarrer/Arrêter demandent le mot de passe administrateur (pkexec). L'appli
pilote le script `connectiy.sh`, qui reste utilisable seul :

```bash
sudo ./connectiy.sh check     # la carte peut-elle partager son propre Wi-Fi ?
sudo ./connectiy.sh start
sudo ./connectiy.sh stop
./connectiy.sh status --machine
```

**Sécurité :** `connectiy.sh` et sa configuration
(`~/.config/reshare/connectiy.conf`) sont exécutés en root via pkexec alors
qu'ils appartiennent à votre utilisateur. C'est le même niveau de confiance que
`sudo ./connectiy.sh`, mais un programme malveillant tournant sous votre compte
pourrait les modifier et obtenir root au prochain « Démarrer ». Sur une machine
partagée, installez le script dans un dossier appartenant à root (par exemple
`/usr/local/lib/reshare/`).

Raccourci dans le menu des applications :

```bash
sed "s|@REPO@|$PWD|" packaging/reshare.desktop > ~/.local/share/applications/reshare.desktop
```

## Développement

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

L'exe Windows est construit par GitHub Actions (`.github/workflows/build.yml`) :
tests sous Linux et Windows, puis `packaging/fetch_windivert.py` (WinDivert
2.2.2, empreinte SHA-256 vérifiée) et PyInstaller (`packaging/reshare.spec`).
L'AppImage Linux est construite sur Ubuntu 22.04 par `packaging/build_appimage.sh`
(PyInstaller + appimagetool). Un tag `v*` publie l'exe et l'AppImage dans une release.

## Licences

- WinDivert est distribué sous double licence LGPLv3 / GPLv2 :
  <https://github.com/basil00/WinDivert>.
