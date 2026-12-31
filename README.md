# Glane

![Glane](docs/screenshot.png)

## FR

Une interface graphique dédiée à [yt-dlp](https://github.com/yt-dlp/yt-dlp) pour simplifier le
téléchargement de vidéos et de musique, avec la possibilité d'anonymiser les connexions en passant
par le réseau Tor.

### Fonctionnalités

- **Recherche** : colle un lien (vidéo ou playlist), l'appli affiche le titre, l'auteur, la durée,
  la miniature et la taille estimée. Les erreurs s'affichent directement dans l'interface.
  Pendant la recherche, le bouton devient « Annuler » (ou touche Échap).
- **Choix du format en 3 listes** (type → format → qualité) :

  | Type  | Format             | Ce que ça fait                                                              |
  |-------|--------------------|-----------------------------------------------------------------------------|
  | Vidéo | MP4 (compatible)   | H.264 + AAC, lisible partout. Réencodé avec ffmpeg seulement si nécessaire  |
  | Vidéo | MKV (qualité max)  | Meilleurs flux disponibles (AV1 / VP9 + Opus), sans réencodage              |
  | Vidéo | WebM               | VP9 / AV1 + Opus, sans réencodage (proposé si le site en fournit)           |
  | Audio | MP3                | Conversion en 320 / 256 / 192 / 128 kbps                                    |
  | Audio | M4A (AAC), Opus    | Copie sans perte si la source est déjà dans ce codec, conversion sinon      |
  | Audio | FLAC, WAV          | Sans perte (montage, DJ…)                                                   |
  | Audio | Original           | La piste audio telle quelle                                                 |

  La qualité liste les résolutions réellement disponibles ; l'appli prévient quand un réencodage
  (lent) sera nécessaire, par exemple MP4 en 4K sur YouTube. Si le site ne propose plus la qualité
  choisie au moment du téléchargement, la liste l'indique (« 720p au lieu de 1080p »).
- **Liste de téléchargements** : panneau affiché / caché par le bouton « Téléchargements ». Les
  téléchargements s'enchaînent (1 à 3 en même temps), avec progression, débit et temps restant.
- **Pause / reprise / annulation** : par élément ou pour toute la file. La reprise repart de l'octet
  où le téléchargement s'était arrêté. La file est enregistrée : si l'appli est fermée en plein
  téléchargement, il suffit de cliquer sur « Tout reprendre » au prochain lancement. Après une coupure
  réseau, Glane attend et réessaie tout seul ; un téléchargement en erreur se relance de la même façon.
- **Directs** : un direct s'enregistre jusqu'à ce qu'on l'arrête (ou qu'on ferme Glane) ; le fichier est
  alors terminé et gardé.
- **Playlists** : coche « Playlist entière », choisis un format, toutes les vidéos sont ajoutées à la file.
- **Miniature et métadonnées** intégrées au fichier (pochette, titre, auteur, chapitres).
- **Dossier de destination** modifiable ; un fichier existant n'est jamais écrasé (`Titre (2).mp4`).
- **Connexion anonyme** : par défaut, l'interrupteur démarre Tor en tâche de fond, affiche la
  progression de la connexion puis l'adresse IP de sortie. Tout passe alors par Tor (recherche,
  miniatures, téléchargements, DNS). Comme YouTube refuse certaines sorties Tor, chaque essai passe
  par un nouveau circuit, jusqu'à 12 avant d'abandonner (mais pas pour un lien faux ou une vidéo
  qui n'existe pas : Glane le reconnaît et s'arrête tout de suite).
- **Ponts Tor** : là où Tor est bloqué (certains pays, réseaux d'école ou d'entreprise), ou pour
  cacher à son fournisseur d'accès qu'on utilise Tor, Réglages → Connexion → « Pont Tor » :
  **Snowflake** (passe par des volontaires, comme un appel vidéo : rien à configurer), **obfs4** ou
  **meek** (ponts publics du Tor Project, livrés avec Tor et mis à jour à chaque release), ou
  **Mes ponts** (ponts privés obtenus sur [bridges.torproject.org](https://bridges.torproject.org/options),
  à coller). Un pont ne change que l'entrée dans le réseau Tor : il est plus lent, et les sites
  voient toujours une sortie Tor. Si Tor n'arrive pas à se connecter, Glane propose d'essayer un pont.
- **Mode strict** (Réglages → Connexion, désactivé par défaut) : Glane ne se connecte à rien sans
  Tor ou le proxy, ni recherche, ni téléchargement, ni miniature, ni mise à jour. La vérification
  des mises à jour attend que Tor (ou le proxy) soit connecté : sans connexion régulière, les
  corrections de sécurité et les adaptations aux changements de YouTube arrivent en retard. Une
  confirmation l'explique à l'activation.
- **Proxy / VPN** : dans les réglages (onglet Connexion), on peut choisir **Mon proxy / VPN** à la place de Tor : il suffit
  de coller l'adresse SOCKS5 ou HTTP fournie par son service VPN ou son serveur
  (`serveur:1080`, `socks5://utilisateur:motdepasse@serveur:1080`…) et de la tester. L'interrupteur
  s'appelle alors « Proxy ». Dans les deux cas, un téléchargement demandé via Tor ou le proxy ne
  repasse jamais en connexion directe. L'adresse du proxy (mot de passe compris) est enregistrée en
  clair dans les réglages de l'utilisateur.
- **Mises à jour automatiques** : au démarrage, l'appli vérifie s'il existe une nouvelle release sur
  GitHub (dépôt indiqué dans `config/settings.json`). Installée avec `Glane-setup.exe`, elle
  télécharge la nouvelle version en arrière-plan (empreinte SHA-256 vérifiée), puis l'installe
  quand on clique sur « redémarrer » dans la barre d'état, ou à la fermeture. ffmpeg, Deno et Tor
  sont mis à jour en même temps, puisqu'ils sont livrés avec l'appli. La version portable (zip)
  et les sources se contentent d'ouvrir la page de la release. L'appli met aussi à jour **yt-dlp**
  tout seul (téléchargé depuis PyPI, empreinte vérifiée), ce qui évite de sortir une nouvelle
  version à chaque fois qu'un site change.
- **Une seule fenêtre** : relancer Glane alors qu'il est déjà ouvert ramène sa fenêtre au premier plan.
- Thème clair / sombre, interface en français ou en anglais.

### Installation (Windows)

1. Télécharger [`Glane-setup.exe`](https://github.com/Chacun-glane-ce-qu-il-peut/Glane/releases/latest/download/Glane-setup.exe)
   (dernière version). Si le navigateur indique que le fichier « n'est pas couramment
   téléchargé », choisir **Conserver**.
2. Le lancer. L'exécutable n'est pas signé : Windows affiche « Windows a protégé votre
   ordinateur ». Cliquer sur **Informations complémentaires** puis **Exécuter quand même**.
3. Suivre l'assistant. Pas besoin de droits administrateur : Glane s'installe dans
   `%LOCALAPPDATA%\Programs\Glane`, avec un raccourci dans le menu Démarrer. Il se désinstalle
   depuis **Paramètres → Applications**.

Ensuite, les nouvelles versions s'installent toutes seules. Si tu avais une ancienne version
(zip décompressé, ou WebVidDL), tes réglages et ta file sont repris ; tu peux supprimer l'ancien
dossier. Une version portable sans installation (`Glane-windows.zip`) est aussi publiée avec
chaque release, mais elle ne se met pas à jour toute seule.

### Installation (depuis les sources)

Python 3.10 ou plus récent.

```bash
pip install -r requirements.txt
```

```bash
python main.py
```

Programmes externes (cherchés dans un dossier `bin/` à côté de l'appli, puis dans le `PATH`).
Sous Windows, `python fetch_binaries.py` télécharge ffmpeg, Deno et Tor dans `bin/` :

| Programme        | Rôle                                                                                   |
|------------------|----------------------------------------------------------------------------------------|
| **ffmpeg** (+ ffprobe) | Fusion audio + vidéo, conversions, réencodage. Sans lui, seul le fichier « Original » est proposé. Builds conseillés : [yt-dlp/FFmpeg-Builds](https://github.com/yt-dlp/FFmpeg-Builds) |
| **Deno** (ou Node) | Runtime JavaScript dont yt-dlp a besoin pour YouTube ([détails](https://github.com/yt-dlp/yt-dlp/wiki/EJS)) |
| **Tor**          | Connexion anonyme. Sous Windows : `bin/tor.exe` ([Tor Expert Bundle](https://www.torproject.org/download/tor/)). Ailleurs : `tor` installé sur le système |
| **lyrebird**     | Ponts Tor (obfs4, Snowflake, meek, WebTunnel). Sous Windows : `bin/lyrebird.exe` et les ponts intégrés `bin/pt_config.json`, du même Tor Expert Bundle. Ailleurs : paquet `lyrebird` (ponts intégrés indisponibles, « Mes ponts » fonctionne) |

La fenêtre des réglages indique lesquels ont été trouvés.

### Exécutable et installeur

```bash
python fetch_binaries.py
```

```bash
python build.py --installer
```

`fetch_binaries.py` télécharge dans `bin/` la dernière version des programmes Windows dont l'appli
a besoin : **ffmpeg** et **ffprobe** ([yt-dlp/FFmpeg-Builds](https://github.com/yt-dlp/FFmpeg-Builds)),
**Deno** ([denoland/deno](https://github.com/denoland/deno)) et **Tor**
([Tor Expert Bundle](https://www.torproject.org/download/tor/)), en vérifiant l'empreinte SHA-256
publiée avec chacun, et pour Tor sa signature GPG par le Tor Project (avec `gpgv`, livré avec Git
pour Windows ; `--require-signature` la rend obligatoire, ce que fait le workflow). `build.py` crée ensuite `dist/Glane/` avec PyInstaller et copie `bin/` à
côté de l'exécutable : l'utilisateur final n'a rien à installer. Avec `--installer`, il construit
aussi `dist/Glane-setup.exe` avec [Inno Setup 6](https://jrsoftware.org/isinfo.php) (script :
`installer/glane.iss`). Sans `--installer`, `--onefile` donne un fichier unique, plus lent à
démarrer. Ces programmes pèsent lourd (plus de 100 Mo) : c'est le prix d'une appli vraiment autonome.

`bin/` sert aussi quand on lance l'appli depuis les sources, et n'est pas versionné.
ffmpeg est distribué sous licence GPL (sa licence est copiée dans `bin/ffmpeg-LICENSE.txt`),
Deno sous licence MIT, Tor sous licence BSD (`bin/tor-LICENSE.txt`).

Le workflow GitHub Actions `.github/workflows/build.yml` lance les tests, télécharge ffmpeg, Deno et
Tor, construit l'appli et son installeur, puis vérifie sur Windows que l'installeur installe,
que l'appli installée démarre (`Glane.exe --self-test`), qu'une réinstallation par-dessus
fonctionne et que la désinstallation nettoie. Pour publier une version :

1. mettre le nouveau numéro dans `config/settings.json` (c'est lui que l'updater compare) et
   l'amener sur `main` ;
2. sur GitHub, onglet **Actions → Build → Run workflow**, branche `main`, cocher **Publier la
   release**. Le workflow crée le tag (`v1.3.0`...), puis publie `Glane-setup.exe` et
   `Glane-windows.zip` dans une release. Il refuse une version déjà publiée.
   (Pousser soi-même le tag `v1.3.0` marche aussi ; un tag différent de `config/settings.json`
   est refusé.)

Les appli déjà installées la détectent au démarrage suivant et se mettent à jour.

Le workflow installe les bibliothèques Python depuis `requirements-lock.txt` (versions exactes,
empreintes vérifiées) : une nouvelle version de PyInstaller, customtkinter ou Pillow ne peut
pas casser une release sans prévenir. Seul yt-dlp suit la dernière version, puisque l'appli le
met de toute façon à jour toute seule. Pour passer aux dernières versions des bibliothèques,
régénérer ce fichier (commande en tête de `requirements.txt`) et vérifier que le workflow passe.

### Tests

```bash
python -m pytest tests
```

Les tests de téléchargement génèrent de petites vidéos avec ffmpeg et les servent depuis un serveur
HTTP local : ils vérifient fusion, conversions, pause / reprise et coupures réseau sans Internet.
Aucun test n'utilise Internet : `tests/conftest.py` bloque toute connexion vers l'extérieur et fait
échouer le test qui l'a tentée.

Les tests qui lancent le vrai Tor (sans jamais contacter le réseau Tor) ne tournent qu'en local, si
Tor est installé : le workflow ne lance jamais Tor sur les machines de GitHub, il le télécharge
seulement pour le livrer dans l'installeur (`tests/test_ci.py` y veille).

### Organisation du code

| Fichier                | Rôle                                                                        |
|------------------------|-----------------------------------------------------------------------------|
| `main.py`              | Point d'entrée                                                              |
| `app/gui.py`, `gui_queue.py`, `gui_settings.py` | Interface (customtkinter)                          |
| `app/controller.py`    | Lien entre l'interface et le reste                                          |
| `app/downloader.py`    | Encapsule yt-dlp : recherche, téléchargement, post-traitements ffmpeg       |
| `app/ydl.py`           | Ce qui est changé à l'intérieur de yt-dlp (proxy toujours respecté, reprises) |
| `app/presets.py`       | Traduit « type / format / qualité » en options yt-dlp                       |
| `app/formatter.py`     | Mise en forme des infos et arbre des options (anytree)                      |
| `app/queue_manager.py` | File d'attente : enchaînement, pause, reprise, sauvegarde                   |
| `app/network.py`       | Connexion choisie (directe, Tor ou proxy) et circuits Tor                   |
| `app/tor_proxy.py`     | Démarrage / arrêt de Tor                                                    |
| `app/bridges.py`       | Ponts Tor : ponts intégrés, ponts collés, options de lyrebird               |
| `app/updater.py`       | Mises à jour de l'appli (via l'installeur) et de yt-dlp                     |
| `app/single_instance.py` | Une seule fenêtre : relancer Glane ramène celle déjà ouverte              |
| `installer/glane.iss`  | Installeur Windows (Inno Setup) : installation et mises à jour              |
| `app/settings.py`, `i18n.py`, `paths.py`, `net.py`, `theme.py`, `icons.py`, `screen.py` | Réglages, textes, chemins, requêtes web, couleurs, icônes, place sur l'écran |

Les réglages, la file et le journal (`glane.log`) sont dans `%APPDATA%\Glane` (Windows),
`~/Library/Application Support/Glane` (macOS) ou `~/.config/Glane` (Linux). L'appli s'appelait
WebVidDL : au premier lancement, le dossier `WebVidDL` est repris automatiquement.

---

## EN

A dedicated graphical interface for [yt-dlp](https://github.com/yt-dlp/yt-dlp) to simplify
downloading videos and music, with the ability to anonymize connections through the Tor network.

### Features

- **Search**: paste a link (video or playlist) to see the title, uploader, duration, thumbnail and
  estimated size. Errors are shown in the interface. While searching, the button becomes
  "Cancel" (or press Escape).
- **Format choice in 3 lists** (type → format → quality): MP4 (H.264 + AAC, plays everywhere,
  re-encoded with ffmpeg only when needed), MKV (best streams, no re-encoding), WebM, MP3
  (320 / 256 / 192 / 128 kbps), M4A, Opus, FLAC, WAV or the original audio track.
- **Download list** in a panel that can be shown or hidden, downloads run one after another
  (1 to 3 at once) with progress, speed and remaining time. If the site no longer offers the chosen
  quality, the list says so ("720p instead of 1080p").
- **Pause / resume / cancel** per item or for the whole queue. Resuming continues from the byte
  where the download stopped; the queue is saved, so it also survives closing the app. After a
  network cut, Glane waits and tries again by itself.
- **Live streams** are recorded until you stop them (or close Glane); the file is then finished and kept.
- **Playlists**, embedded **thumbnail and metadata**, configurable **download folder**; existing
  files are never overwritten.
- **Anonymous connection**: by default the switch starts Tor in the background and shows the exit
  IP. Everything then goes through Tor (search, thumbnails, downloads, DNS); each attempt uses a new
  circuit, up to 12, since YouTube refuses some Tor exits (but not for a wrong link or a video that
  does not exist: Glane recognises it and stops at once). **Tor bridges** (Settings → Connection),
  where Tor is blocked or to hide Tor use from one's provider: **Snowflake** (volunteers, like a
  video call, nothing to set up), built-in **obfs4** or **meek** bridges (from the Tor Project,
  updated with each release), or **My bridges** (private bridges from
  [bridges.torproject.org](https://bridges.torproject.org/options)). A bridge only changes the entry
  into Tor: it is slower, and sites still see a Tor exit. **Strict mode** (Settings → Connection, off
  by default): nothing connects without Tor or the proxy, updates included, which are checked once
  Tor or the proxy is connected. In the settings (Connection tab), users
  can also pick **My proxy / VPN** instead and paste the SOCKS5 or HTTP address given by their VPN
  service or server. A download requested through Tor or the proxy never falls back to a direct
  connection.
- **Automatic updates**: the app checks GitHub releases at startup. When installed with
  `Glane-setup.exe`, it downloads the new version in the background (SHA-256 verified) and
  installs it when you click "restart" in the status bar, or when you close the app. ffmpeg, Deno
  and Tor are updated along with it. The portable zip and the sources just open the release page.
  The app also keeps **yt-dlp** itself up to date (downloaded from PyPI, checksum verified).
- Light / dark theme, French or English interface.

### Install (Windows)

1. Download [`Glane-setup.exe`](https://github.com/Chacun-glane-ce-qu-il-peut/Glane/releases/latest/download/Glane-setup.exe)
   (latest version). If the browser says the file "isn't commonly downloaded", choose **Keep**.
2. Run it. The executable is not signed, so Windows shows "Windows protected your PC": click
   **More info**, then **Run anyway**.
3. Follow the wizard. No administrator rights needed: Glane installs into
   `%LOCALAPPDATA%\Programs\Glane` with a Start menu shortcut, and can be uninstalled from
   **Settings → Apps**.

New versions then install themselves. Settings and the download queue of an older version
(unzipped folder, or WebVidDL) are kept; the old folder can be deleted. A portable
`Glane-windows.zip` is also published with each release, but it does not update itself.

### Run from source

Python 3.10+.

```bash
pip install -r requirements.txt
```

```bash
python main.py
```

External programs, looked up in a `bin/` folder next to the app and then in the `PATH`:
**ffmpeg** + ffprobe (merging, conversion, re-encoding), **Deno** or Node (JavaScript runtime
yt-dlp needs for YouTube) and **Tor** (`bin/tor.exe` on Windows).

### Executable and installer

```bash
python fetch_binaries.py
```

```bash
python build.py --installer
```

`fetch_binaries.py` downloads the latest Windows programs the app needs into `bin/` (**ffmpeg**,
ffprobe, **Deno** and **Tor**, SHA-256 verified); `build.py` then builds `dist/Glane/` with
PyInstaller, copies `bin/` next to the executable and, with `--installer`, builds
`dist/Glane-setup.exe` with Inno Setup 6 (`installer/glane.iss`). The GitHub Actions workflow runs
the tests, builds the app and its installer, and checks on Windows that installing, starting the
installed app, reinstalling over it and uninstalling all work. To release: set the version in
`config/settings.json` on `main`, then run the workflow from **Actions → Build → Run workflow** with
**Publier la release** checked (or push the matching tag, e.g. `v1.3.0`); installed apps update
themselves.

### Tests

```bash
python -m pytest tests
```

No test uses the Internet: `tests/conftest.py` blocks any outside connection and fails the test
that tried. Tests that start the real Tor (never contacting the Tor network) only run locally, when Tor is
installed: the workflow never starts Tor on GitHub's machines, it only downloads it to ship it in
the installer (checked by `tests/test_ci.py`).
