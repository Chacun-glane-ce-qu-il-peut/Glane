# WebVidDL (appli-yt-dlp)

![WebVidDL](docs/screenshot.png)

## FR

Une interface graphique dédiée à [yt-dlp](https://github.com/yt-dlp/yt-dlp) pour simplifier le
téléchargement de vidéos et de musique, avec la possibilité d'anonymiser les connexions en passant
par le réseau Tor.

### Fonctionnalités

- **Recherche** : colle un lien (vidéo ou playlist), l'appli affiche le titre, l'auteur, la durée,
  la miniature et la taille estimée. Les erreurs s'affichent directement dans l'interface.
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
  (lent) sera nécessaire, par exemple MP4 en 4K sur YouTube.
- **Liste de téléchargements** : panneau affiché / caché par le bouton « Téléchargements ». Les
  téléchargements s'enchaînent (1 à 3 en même temps), avec progression, débit et temps restant.
- **Pause / reprise / annulation** : par élément ou pour toute la file. La reprise repart de l'octet
  où le téléchargement s'était arrêté. La file est enregistrée : si l'appli est fermée en plein
  téléchargement, il suffit de cliquer sur « Tout reprendre » au prochain lancement. Un téléchargement
  en erreur (coupure réseau…) se relance de la même façon.
- **Playlists** : coche « Playlist entière », choisis un format, toutes les vidéos sont ajoutées à la file.
- **Miniature et métadonnées** intégrées au fichier (pochette, titre, auteur, chapitres).
- **Dossier de destination** modifiable ; un fichier existant n'est jamais écrasé (`Titre (2).mp4`).
- **Connexion via Tor** : l'interrupteur démarre Tor en tâche de fond, affiche la progression de la
  connexion puis l'adresse IP de sortie. Tout passe alors par Tor (recherche, miniatures,
  téléchargements, DNS). Un téléchargement demandé via Tor ne repasse jamais en connexion directe.
- **Mises à jour** : au démarrage, l'appli vérifie s'il existe une nouvelle release sur GitHub
  (dépôt indiqué dans `config/settings.json`) et propose de la télécharger. Elle met aussi à jour
  **yt-dlp** tout seul (téléchargé depuis PyPI, empreinte vérifiée), ce qui évite de reconstruire
  l'exécutable à chaque fois qu'un site change.
- Thème clair / sombre, interface en français ou en anglais.

### Installation (depuis les sources)

Python 3.10 ou plus récent.

```bash
pip install -r requirements.txt
```

```bash
python main.py
```

Programmes externes (cherchés dans un dossier `bin/` à côté de l'appli, puis dans le `PATH`).
Sous Windows, `python fetch_binaries.py` télécharge ffmpeg et Deno dans `bin/` :

| Programme        | Rôle                                                                                   |
|------------------|----------------------------------------------------------------------------------------|
| **ffmpeg** (+ ffprobe) | Fusion audio + vidéo, conversions, réencodage. Sans lui, seul le fichier « Original » est proposé. Builds conseillés : [yt-dlp/FFmpeg-Builds](https://github.com/yt-dlp/FFmpeg-Builds) |
| **Deno** (ou Node) | Runtime JavaScript dont yt-dlp a besoin pour YouTube ([détails](https://github.com/yt-dlp/yt-dlp/wiki/EJS)) |
| **Tor**          | Sous Windows, le `tor.exe` du dossier `tor bundle/` est utilisé. Ailleurs : `tor` installé sur le système |

La fenêtre des réglages indique lesquels ont été trouvés.

### Exécutable autonome

```bash
python fetch_binaries.py
```

```bash
python build.py
```

`fetch_binaries.py` télécharge dans `bin/` les programmes Windows dont l'appli a besoin : **ffmpeg**
et **ffprobe** ([yt-dlp/FFmpeg-Builds](https://github.com/yt-dlp/FFmpeg-Builds)) et **Deno**
([denoland/deno](https://github.com/denoland/deno)), en vérifiant l'empreinte SHA-256 publiée avec
chaque release. `build.py` crée ensuite `dist/WebVidDL/` avec PyInstaller (`--onefile` pour un
fichier unique, plus lent à démarrer) et copie `bin/` à côté de l'exécutable : avec le `tor.exe`
déjà embarqué, l'utilisateur final n'a rien à installer. Ces programmes pèsent lourd (plus de
100 Mo) : c'est le prix d'un exécutable vraiment autonome.

`bin/` sert aussi quand on lance l'appli depuis les sources, et n'est pas versionné.
ffmpeg est distribué sous licence GPL (sa licence est copiée dans `bin/ffmpeg-LICENSE.txt`),
Deno sous licence MIT.

Le workflow GitHub Actions `.github/workflows/build.yml` lance les tests, télécharge ffmpeg et Deno,
puis construit l'exécutable Windows ; pousser un tag `v1.2.3` publie le zip dans une release (pense
à mettre le même numéro dans `config/settings.json`, c'est lui que l'updater compare).

### Tests

```bash
python -m pytest tests
```

Les tests de téléchargement génèrent de petites vidéos avec ffmpeg et les servent depuis un serveur
HTTP local : ils vérifient fusion, conversions, pause / reprise et coupures réseau sans Internet.

### Organisation du code

| Fichier                | Rôle                                                                        |
|------------------------|-----------------------------------------------------------------------------|
| `main.py`              | Point d'entrée                                                              |
| `app/gui.py`, `gui_queue.py`, `gui_settings.py` | Interface (customtkinter)                          |
| `app/controller.py`    | Lien entre l'interface et le reste                                          |
| `app/downloader.py`    | Encapsule yt-dlp : recherche, téléchargement, post-traitements ffmpeg       |
| `app/presets.py`       | Traduit « type / format / qualité » en options yt-dlp                       |
| `app/formatter.py`     | Mise en forme des infos et arbre des options (anytree)                      |
| `app/queue_manager.py` | File d'attente : enchaînement, pause, reprise, sauvegarde                   |
| `app/tor_proxy.py`     | Démarrage / arrêt de Tor                                                    |
| `app/updater.py`       | Mises à jour de l'appli et de yt-dlp                                        |
| `app/settings.py`, `i18n.py`, `paths.py`, `net.py`, `theme.py`, `icons.py` | Réglages, textes, chemins, réseau, couleurs, icônes |

Les réglages, la file et le journal (`webviddl.log`) sont dans `%APPDATA%\WebVidDL` (Windows),
`~/Library/Application Support/WebVidDL` (macOS) ou `~/.config/WebVidDL` (Linux).

---

## EN

A dedicated graphical interface for [yt-dlp](https://github.com/yt-dlp/yt-dlp) to simplify
downloading videos and music, with the ability to anonymize connections through the Tor network.

### Features

- **Search**: paste a link (video or playlist) to see the title, uploader, duration, thumbnail and
  estimated size. Errors are shown in the interface.
- **Format choice in 3 lists** (type → format → quality): MP4 (H.264 + AAC, plays everywhere,
  re-encoded with ffmpeg only when needed), MKV (best streams, no re-encoding), WebM, MP3
  (320 / 256 / 192 / 128 kbps), M4A, Opus, FLAC, WAV or the original audio track.
- **Download list** in a panel that can be shown or hidden, downloads run one after another
  (1 to 3 at once) with progress, speed and remaining time.
- **Pause / resume / cancel** per item or for the whole queue. Resuming continues from the byte
  where the download stopped; the queue is saved, so it also survives closing the app.
- **Playlists**, embedded **thumbnail and metadata**, configurable **download folder**; existing
  files are never overwritten.
- **Tor**: the switch starts Tor in the background and shows the exit IP. Everything then goes
  through Tor (search, thumbnails, downloads, DNS), and a download requested through Tor never
  falls back to a direct connection.
- **Updates**: the app checks GitHub releases at startup and keeps **yt-dlp** itself up to date
  (downloaded from PyPI, checksum verified) without rebuilding the executable.
- Light / dark theme, French or English interface.

### Install and run

Python 3.10+.

```bash
pip install -r requirements.txt
```

```bash
python main.py
```

External programs, looked up in a `bin/` folder next to the app and then in the `PATH`:
**ffmpeg** + ffprobe (merging, conversion, re-encoding), **Deno** or Node (JavaScript runtime
yt-dlp needs for YouTube) and **Tor** (the bundled `tor.exe` is used on Windows).

### Standalone executable

```bash
python fetch_binaries.py
```

```bash
python build.py
```

`fetch_binaries.py` downloads the Windows programs the app needs into `bin/` (**ffmpeg**, ffprobe
and **Deno**, SHA-256 verified); `build.py` then builds `dist/WebVidDL/` with PyInstaller
(`--onefile` for a single file) and copies `bin/` next to the executable, so end users have nothing
to install. The GitHub Actions workflow runs the tests, fetches the binaries and builds the Windows
executable; pushing a `v1.2.3` tag publishes it as a release.

### Tests

```bash
python -m pytest tests
```
