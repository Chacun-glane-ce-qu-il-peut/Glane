# Textes de l'interface (français / anglais)
import locale

_lang = "en"

STRINGS = {
    # --- général ---
    "app.tagline": ("Colle un lien de vidéo ou de playlist pour commencer",
                    "Paste a video or playlist link to get started"),
    "app.sites": ("YouTube, Vimeo, SoundCloud, Twitch… et plus de 1000 autres sites",
                  "YouTube, Vimeo, SoundCloud, Twitch… and 1000+ other sites"),
    "url.placeholder": ("Lien de la vidéo ou de la playlist", "Video or playlist link"),
    "url.empty": ("Entre d'abord un lien.", "Please enter a link first."),
    "btn.search": ("Rechercher", "Search"),
    "btn.cancel": ("Annuler", "Cancel"),
    "btn.download": ("Télécharger", "Download"),
    "btn.download_all": ("Tout télécharger", "Download all"),
    "btn.downloads": ("Téléchargements", "Downloads"),
    "btn.settings": ("Réglages", "Settings"),
    "btn.change": ("Changer", "Change"),
    "btn.close": ("Fermer", "Close"),
    "btn.browse": ("Parcourir", "Browse"),
    "chk.playlist": ("Playlist entière", "Whole playlist"),
    "search.running": ("Recherche des infos…", "Fetching info…"),
    "search.failed": ("Impossible de récupérer les infos de ce lien.", "Could not get info for this link."),
    "search.no_formats": ("Aucun format téléchargeable trouvé pour ce lien.", "No downloadable format found for this link."),
    "search.empty_playlist": ("Cette playlist ne contient aucune vidéo accessible.", "This playlist has no available video."),

    # --- infos vidéo ---
    "info.uploader": ("Auteur : {v}", "Uploader: {v}"),
    "info.duration": ("Durée : {v}", "Duration: {v}"),
    "info.date": ("Date : {v}", "Date: {v}"),
    "info.size": ("Taille estimée : {v}", "Estimated size: {v}"),
    "info.playlist": ("Playlist · {n} vidéos", "Playlist · {n} videos"),
    "info.unknown": ("inconnue", "unknown"),
    "info.unknown_m": ("inconnu", "unknown"),

    # --- options ---
    "opt.title": ("Options de téléchargement", "Download options"),
    "opt.dest": ("Dossier : {v}", "Folder: {v}"),
    "kind.video": ("Vidéo", "Video"),
    "kind.audio": ("Audio", "Audio"),
    "preset.mp4": ("MP4 (compatible)", "MP4 (compatible)"),
    "preset.mkv": ("MKV (qualité max)", "MKV (best quality)"),
    "preset.webm": ("WebM", "WebM"),
    "preset.direct": ("Original", "Original"),
    "preset.mp3": ("MP3", "MP3"),
    "preset.m4a": ("M4A (AAC)", "M4A (AAC)"),
    "preset.opus": ("Opus", "Opus"),
    "preset.flac": ("FLAC", "FLAC"),
    "preset.wav": ("WAV", "WAV"),
    "preset.original": ("Original", "Original"),
    "desc.mp4": ("H.264 + AAC : lisible partout (TV, téléphone, montage). Réencodé seulement si nécessaire.",
                 "H.264 + AAC: plays everywhere (TV, phone, editing). Re-encoded only when needed."),
    "desc.mkv": ("Meilleurs flux disponibles (AV1 / VP9), sans réencodage. Idéal avec VLC ou mpv.",
                 "Best available streams (AV1 / VP9), no re-encoding. Great with VLC or mpv."),
    "desc.webm": ("VP9 / AV1 + Opus, le format natif du web, sans réencodage.",
                  "VP9 / AV1 + Opus, the web's native format, no re-encoding."),
    "desc.direct": ("Fichier fourni par le site, sans fusion ni conversion (ffmpeg introuvable).",
                    "File as served by the site, no merging or conversion (ffmpeg not found)."),
    "desc.mp3": ("Le format audio universel, converti avec ffmpeg.",
                 "The universal audio format, converted with ffmpeg."),
    "desc.m4a": ("AAC : meilleur que le MP3 à débit égal, lu par tous les appareils récents.",
                 "AAC: better than MP3 at the same bitrate, plays on all recent devices."),
    "desc.opus": ("Le meilleur rapport qualité / taille. Aucun réencodage si la source est en Opus.",
                  "Best quality / size ratio. No re-encoding when the source is Opus."),
    "desc.flac": ("Sans perte : gros fichier, mais aucune qualité gagnée par rapport à la source.",
                  "Lossless: large file, but no quality gained over the source."),
    "desc.wav": ("PCM non compressé, pratique pour le montage audio ou le DJing.",
                 "Uncompressed PCM, handy for audio editing or DJing."),
    "desc.original": ("La piste audio telle quelle, sans aucune conversion.",
                      "The audio track as is, without any conversion."),
    "desc.reencode": ("Pas de H.264 à cette résolution : la vidéo sera réencodée (lent).",
                      "No H.264 at this resolution: the video will be re-encoded (slow)."),
    "q.best": ("Meilleure", "Best"),
    "q.auto": ("Auto", "Auto"),
    "q.lossless": ("Sans perte", "Lossless"),
    "q.source": ("Source (~{v} kbps)", "Source (~{v} kbps)"),
    "q.source_plain": ("Source", "Source"),
    "q.kbps": ("{v} kbps", "{v} kbps"),
    "q.instead": ("{v} au lieu de {w}", "{v} instead of {w}"),

    # --- file de téléchargement ---
    "queue.title": ("Téléchargements", "Downloads"),
    "queue.empty": ("Aucun téléchargement pour l'instant.\nLes vidéos ajoutées apparaîtront ici.",
                    "No downloads yet.\nAdded videos will show up here."),
    "queue.pause_all": ("Tout mettre en pause", "Pause all"),
    "queue.resume_all": ("Tout reprendre", "Resume all"),
    "queue.clear": ("Nettoyer", "Clear done"),
    "queue.added": ("Ajouté à la file", "Added to the queue"),
    "queue.added_n": ("{n} vidéos ajoutées à la file", "{n} videos added to the queue"),
    "queue.summary.active": ("{n} en cours", "{n} active"),
    "queue.summary.queued": ("{n} en attente", "{n} queued"),
    "queue.summary.paused": ("{n} en pause", "{n} paused"),
    "queue.summary.done": ("{n} terminé(s)", "{n} done"),
    "queue.summary.error": ("{n} en erreur", "{n} failed"),
    "queue.idle": ("Aucun téléchargement en cours", "No download in progress"),
    "queue.all_done": ("Tous les téléchargements sont terminés", "All downloads are complete"),
    "state.queued": ("En attente", "Queued"),
    "state.paused": ("En pause", "Paused"),
    "state.paused_at": ("En pause · {v}", "Paused · {v}"),
    "state.done": ("Terminé", "Done"),
    "state.done_size": ("Terminé · {v}", "Done · {v}"),
    "state.error": ("Erreur : {v}", "Error: {v}"),
    "state.pausing": ("Mise en pause…", "Pausing…"),
    "state.finishing": ("Fin de l'enregistrement…", "Ending the recording…"),
    "state.removing": ("Annulation…", "Cancelling…"),
    "state.interrupted": ("Interrompu · {v}", "Interrupted · {v}"),
    "phase.extract": ("Préparation…", "Preparing…"),
    "phase.wait": ("Coupure réseau  ·  reprise dans {v}", "Connection lost  ·  retrying in {v}"),
    "phase.download": ("Téléchargement", "Downloading"),
    "phase.recording": ("Enregistrement du direct", "Recording live"),
    "phase.part": ("fichier {i}/{n}", "file {i}/{n}"),
    "phase.eta": ("reste {v}", "{v} left"),
    "step.merge": ("Fusion audio + vidéo…", "Merging audio + video…"),
    "step.convert": ("Conversion audio…", "Converting audio…"),
    "step.recode": ("Réencodage H.264", "Re-encoding to H.264"),
    "step.remux": ("Changement de conteneur…", "Remuxing…"),
    "step.metadata": ("Ajout des métadonnées…", "Adding metadata…"),
    "step.thumbnail": ("Ajout de la miniature…", "Embedding thumbnail…"),
    "step.finish": ("Finalisation…", "Finishing…"),
    "tip.pause": ("Pause", "Pause"),
    "tip.resume": ("Reprendre", "Resume"),
    "tip.retry": ("Réessayer", "Retry"),
    "tip.remove": ("Retirer", "Remove"),
    "tip.folder": ("Ouvrir le dossier", "Open folder"),

    # --- erreurs de téléchargement ---
    "err.tor_off": ("Tor n'est pas connecté. Active-le puis réessaie : ce qui a commencé par Tor ne continue "
                    "jamais en direct.",
                    "Tor is not connected. Turn it on and retry: what started through Tor never goes on directly."),
    "err.tor_blocked": ("{v} — {n} circuits Tor essayés : ce site bloque probablement les sorties Tor.",
                        "{v} — tried {n} Tor circuits: this site probably blocks Tor exits."),
    "search.tor_retry": ("Nouvel essai par un autre circuit Tor ({i}/{n})…",
                         "Retrying through another Tor circuit ({i}/{n})…"),
    "err.bad_link": ("Ce lien ne mène à aucune vidéo : vérifie qu'il est complet et qu'il pointe bien "
                     "vers une vidéo ou une playlist.",
                     "This link does not lead to any video: check that it is complete and points to a "
                     "video or a playlist."),
    "err.not_found": ("Cette vidéo (ou cette page) n'existe pas ou plus : vérifie le lien.",
                      "This video (or page) does not exist or no longer exists: check the link."),
    "err.tor_youtube_refused": ("La vidéo semble exister, mais YouTube a refusé les {n} sorties Tor essayées. "
                                "Réessaie dans un moment, ou sans Tor.",
                                "The video seems to exist, but YouTube refused the {n} Tor exits tried. "
                                "Try again later, or without Tor."),
    "err.unavailable": ("Vidéo inaccessible : {v}", "Video not accessible: {v}"),
    "err.drm": ("Protégé contre la copie (DRM) : impossible à télécharger.",
                "Copy-protected (DRM): it cannot be downloaded."),
    "err.offline": ("Cette chaîne n'est pas en direct pour le moment : réessaie pendant un direct.",
                    "This channel is not live right now: try again during a live stream."),
    "err.unreachable": ("Site introuvable : vérifie l'adresse du lien, et ta connexion à Internet.",
                        "Site not found: check the link's address, and your Internet connection."),
    "err.network": ("Pas de réponse : connexion ou proxy en panne, ou site indisponible.",
                    "No answer: the connection or the proxy is down, or the site is unavailable."),
    "err.proxy_off": ("Ton proxy n'est pas connecté. Active-le puis réessaie : ce qui a commencé par le proxy ne "
                      "continue jamais en direct.",
                      "Your proxy is not connected. Turn it on and retry: what started through the proxy never goes "
                      "on directly."),
    "err.ffmpeg": ("ffmpeg est introuvable : impossible de fusionner ou convertir.",
                   "ffmpeg not found: cannot merge or convert."),
    "err.encoder": ("Ce ffmpeg ne sait pas encoder en H.264 (libx264 absent).",
                    "This ffmpeg build cannot encode H.264 (libx264 missing)."),
    "err.recode": ("Le réencodage ffmpeg a échoué : {v}", "ffmpeg re-encoding failed: {v}"),
    "err.no_file": ("Le fichier final est introuvable.", "The final file could not be found."),
    "err.disk_full": ("Plus assez de place : libère de l'espace ou change de dossier, puis réessaie. (Certaines clés "
                      "USB refusent aussi les fichiers de plus de 4 Go.)",
                      "Not enough space: free some up or change the folder, then retry. (Some USB sticks also refuse "
                      "files larger than 4 GB.)"),
    "err.folder_missing": ("Dossier introuvable (déplacé, supprimé ou disque débranché ?)",
                           "Folder not found (moved, deleted or drive unplugged?)"),
    "err.page_changed": ("Cette page a changé depuis la recherche : refais une recherche.",
                         "This page has changed since the search: search again."),
    "err.bypasses_proxy": ("Bloqué pour ne pas révéler ton adresse IP : ce lien utilise un protocole (FTP, RTMP…) "
                           "qui ne passe ni par Tor ni par un proxy.",
                           "Blocked so as not to reveal your IP address: this link uses a protocol (FTP, RTMP…) that "
                           "goes neither through Tor nor through a proxy."),
    "err.live_unsupported": ("Glane ne sait pas enregistrer ce type de direct.",
                             "Glane cannot record this kind of live stream."),
    "err.live_cut": ("Le direct a été coupé ({v}). Ce qui était enregistré est gardé : « {f} ». Réessaie pour "
                     "enregistrer la suite.",
                     "The live stream was cut off ({v}). What was recorded is kept: “{f}”. Retry to record what "
                     "follows."),
    "err.live_raw": ("L'enregistrement est gardé tel quel (« {f} »), mais n'a pas pu être converti : {v}",
                     "The recording is kept as is (“{f}”), but could not be converted: {v}"),
    "err.ffmpeg_socks": ("Cette vidéo (un direct, par exemple) doit être téléchargée par ffmpeg, qui ne sait pas "
                         "passer par un proxy SOCKS : le téléchargement a été bloqué pour ne pas révéler ton "
                         "adresse IP. Utilise Tor ou un proxy HTTP pour cette vidéo.",
                         "This video (a live stream, for instance) must be downloaded by ffmpeg, which cannot use "
                         "a SOCKS proxy: the download was blocked so as not to reveal your IP address. Use Tor "
                         "or an HTTP proxy for this video."),
    "err.unknown": ("Erreur inattendue : {v}", "Unexpected error: {v}"),

    # --- Tor ---
    "tor.label": ("Tor", "Tor"),
    "tor.off": ("Tor désactivé — connexion directe", "Tor off — direct connection"),
    "tor.starting": ("Démarrage de Tor…", "Starting Tor…"),
    "tor.bootstrap": ("Connexion au réseau Tor… {v} %", "Connecting to the Tor network… {v}%"),
    "tor.checking": ("Tor démarré, vérification de la connexion…", "Tor started, checking the connection…"),
    "tor.on": ("Connecté via Tor · IP de sortie : {v}", "Connected through Tor · exit IP: {v}"),
    "tor.on_unverified": ("Tor démarré (IP de sortie non vérifiée)", "Tor started (exit IP not verified)"),
    "tor.missing": ("Tor est introuvable. Installe Tor ou place tor dans le dossier bin/.",
                    "Tor not found. Install Tor or put tor in the bin/ folder."),
    "tor.failed": ("Tor n'a pas pu démarrer : {v}", "Tor could not start: {v}"),
    "tor.timeout": ("Tor met trop de temps à se connecter. Si Tor est bloqué sur ce réseau (ou dans ce pays), "
                    "essaie un pont : Réglages → Connexion.",
                    "Tor is taking too long to connect. If Tor is blocked on this network (or in this country), "
                    "try a bridge: Settings → Connection."),
    "tor.timeout_bridge": ("Tor n'arrive pas à se connecter par ce pont. Essaie un autre pont : Réglages → Connexion.",
                           "Tor cannot connect through this bridge. Try another bridge: Settings → Connection."),
    "tor.via_bridge": (" · pont {v}", " · bridge {v}"),

    # --- mode strict ---
    "strict.off": ("Mode strict — rien ne se connecte tant que l'interrupteur est coupé",
                   "Strict mode — nothing connects while the switch is off"),
    "strict.search": ("Mode strict : active Tor (ou ton proxy) pour chercher, rien ne se connecte en direct.",
                      "Strict mode: turn Tor (or your proxy) on to search, nothing connects directly."),
    "strict.download": ("Mode strict : active Tor (ou ton proxy) pour lancer ce téléchargement, il ne se fera "
                        "pas en direct.",
                        "Strict mode: turn Tor (or your proxy) on to start this download, it will not run directly."),
    "strict.updates": ("Mode strict : connecte Tor (ou ton proxy) pour vérifier les mises à jour.",
                       "Strict mode: connect Tor (or your proxy) to check for updates."),

    # --- ponts Tor ---
    "bridge.none": ("Aucun", "None"),
    "bridge.snowflake": ("Snowflake", "Snowflake"),
    "bridge.obfs4": ("obfs4", "obfs4"),
    "bridge.meek": ("meek", "meek"),
    "bridge.custom": ("Mes ponts", "My bridges"),
    "bridge.unknown_transport": ("Type de pont inconnu : {v} (Glane sait utiliser obfs4, WebTunnel, Snowflake et meek).",
                                 "Unknown bridge type: {v} (Glane can use obfs4, WebTunnel, Snowflake and meek)."),
    "bridge.invalid": ("Cette ligne ne ressemble pas à un pont : {v}", "This line does not look like a bridge: {v}"),
    "bridge.custom_empty": ("Aucun pont saisi : colle les lignes obtenues sur bridges.torproject.org "
                            "(Réglages → Connexion).",
                            "No bridge entered: paste the lines from bridges.torproject.org (Settings → Connection)."),
    "bridge.builtin_missing": ("Ponts intégrés introuvables (pt_config.json absent) : choisis « Mes ponts ».",
                               "Built-in bridges not found (no pt_config.json): choose “My bridges”."),
    "bridge.lyrebird_missing": ("lyrebird est introuvable : impossible d'utiliser ce pont. Il est livré avec "
                                "Glane pour Windows ; ailleurs, installe le paquet lyrebird.",
                                "lyrebird cannot be found: this bridge cannot be used. It comes with Glane for "
                                "Windows; elsewhere, install the lyrebird package."),
    "tor.already_running": ("Un Tor lancé par une session précédente de Glane tourne encore. Ferme « tor » dans le "
                            "Gestionnaire des tâches (ou redémarre l'ordinateur), puis réessaie.",
                            "A Tor started by a previous Glane session is still running. Close “tor” in the Task "
                            "Manager (or restart the computer), then try again."),
    "tor.cancelled": ("Connexion à Tor annulée.", "Tor connection cancelled."),
    "tor.stopped": ("Tor s'est arrêté tout seul : connexion directe tant qu'il n'est pas réactivé.",
                    "Tor stopped by itself: direct connection until you turn it back on."),
    "tor.stopped_strict": ("Tor s'est arrêté tout seul : plus rien ne se connecte (mode strict).",
                           "Tor stopped by itself: nothing connects any more (strict mode)."),

    # --- proxy de l'utilisateur ---
    "proxy.label": ("Proxy", "Proxy"),
    "proxy.off": ("Proxy désactivé — connexion directe", "Proxy off — direct connection"),
    "proxy.connecting": ("Connexion au proxy…", "Connecting to the proxy…"),
    "proxy.on": ("Connecté via ton proxy ({p}) · IP de sortie : {v}", "Connected through your proxy ({p}) · exit IP: {v}"),
    "proxy.missing": ("Aucune adresse de proxy : renseigne-la dans les réglages.",
                      "No proxy address: enter it in the settings."),
    "proxy.failed": ("Le proxy ne répond pas : {v}", "The proxy does not respond: {v}"),
    "proxy.err.scheme": ("Type de proxy inconnu « {v} » (attendu : socks5, socks4 ou http).",
                         "Unknown proxy type \"{v}\" (expected: socks5, socks4 or http)."),
    "proxy.err.address": ("Adresse incomplète : il faut un serveur et un port, par exemple serveur:1080.",
                          "Incomplete address: a server and a port are needed, e.g. server:1080."),

    # --- réglages ---
    "set.title": ("Réglages", "Settings"),
    "set.tab.general": ("Général", "General"),
    "set.tab.connection": ("Connexion", "Connection"),
    "set.tab.about": ("À propos", "About"),
    "set.folder": ("Dossier de téléchargement", "Download folder"),
    "set.choose_folder": ("Choisis le dossier de téléchargement", "Choose the download folder"),
    "set.appearance": ("Apparence", "Appearance"),
    "set.appearance.system": ("Système", "System"),
    "set.appearance.light": ("Clair", "Light"),
    "set.appearance.dark": ("Sombre", "Dark"),
    "set.language": ("Langue", "Language"),
    "set.language.auto": ("Auto", "Auto"),
    "set.language.note": ("Le changement de langue s'applique au prochain démarrage.",
                          "The language change applies on next launch."),
    "set.concurrent": ("Téléchargements simultanés", "Simultaneous downloads"),
    "set.thumbnail": ("Intégrer la miniature (pochette)", "Embed thumbnail (cover art)"),
    "set.metadata": ("Intégrer les métadonnées (titre, auteur, chapitres)", "Embed metadata (title, artist, chapters)"),
    "set.anon": ("Connexion anonyme", "Anonymous connection"),
    "set.anon.tor": ("Tor (intégré)", "Tor (built in)"),
    "set.anon.proxy": ("Mon proxy / VPN", "My proxy / VPN"),
    "set.anon.tor_hint": ("Rien à configurer : Tor démarre quand tu actives l'interrupteur de la fenêtre principale.",
                          "Nothing to set up: Tor starts when you turn on the switch in the main window."),
    "set.strict": ("Mode strict : jamais de connexion sans Tor ou proxy", "Strict mode: never connect without Tor or a proxy"),
    "set.strict.hint": ("Tant que l'interrupteur de la fenêtre principale est coupé, Glane ne se connecte à rien : "
                        "ni recherche, ni téléchargement, ni mise à jour. Les mises à jour de Glane et de yt-dlp "
                        "(corrections de sécurité, adaptations aux changements de YouTube…) ne sont vérifiées "
                        "qu'une fois Tor ou ton proxy connecté : connecte-toi régulièrement pour les recevoir. "
                        "Les liens ouverts dans ton navigateur ne sont pas concernés.",
                        "While the switch of the main window is off, Glane connects to nothing: no search, no "
                        "download, no update. Updates of Glane and yt-dlp (security fixes, adjustments to YouTube "
                        "changes…) are only checked once Tor or your proxy is connected: connect regularly to get "
                        "them. Links opened in your browser are not covered."),
    "set.strict.confirm": ("Avec le mode strict, Glane ne se connecte jamais sans Tor ou ton proxy, même pour se "
                           "mettre à jour.\n\nSi tu actives rarement Tor, tu ne recevras plus les mises à jour : "
                           "les corrections de sécurité arriveront en retard, et les téléchargements YouTube peuvent "
                           "cesser de marcher quand YouTube change.\n\nActiver le mode strict ?",
                           "With strict mode, Glane never connects without Tor or your proxy, not even to update "
                           "itself.\n\nIf you rarely turn Tor on, you will stop getting updates: security fixes "
                           "will come late, and YouTube downloads may stop working when YouTube changes.\n\n"
                           "Turn strict mode on?"),
    "set.bridge": ("Pont Tor", "Tor bridge"),
    "set.bridge.hint.none": ("Connexion directe au réseau Tor, la plus rapide. Choisis un pont seulement si Tor "
                             "est bloqué sur ton réseau ou dans ton pays, ou pour cacher à ton fournisseur "
                             "d'accès que tu utilises Tor.",
                             "Direct connection to the Tor network, the fastest. Choose a bridge only if Tor is "
                             "blocked on your network or in your country, or to hide from your provider that "
                             "you use Tor."),
    "set.bridge.hint.snowflake": ("Passe par des volontaires, comme un appel vidéo : rien à configurer, très "
                                  "difficile à bloquer, mais plus lent.",
                                  "Goes through volunteers, like a video call: nothing to set up, very hard to "
                                  "block, but slower."),
    "set.bridge.hint.obfs4": ("Ponts publics du Tor Project, au trafic méconnaissable. S'ils sont bloqués chez "
                              "toi, demande des ponts privés (« Mes ponts »).",
                              "Public bridges from the Tor Project, with unrecognisable traffic. If they are "
                              "blocked where you are, get private bridges (“My bridges”)."),
    "set.bridge.hint.meek": ("Passe par un grand réseau de diffusion : marche presque partout, mais très lent.",
                             "Goes through a large content delivery network: works almost everywhere, but very slow."),
    "set.bridge.hint.custom": ("Colle les ponts obtenus sur bridges.torproject.org, un par ligne (obfs4 ou "
                               "WebTunnel). Des ponts privés sont plus difficiles à bloquer que les ponts publics.",
                               "Paste the bridges from bridges.torproject.org, one per line (obfs4 or WebTunnel). "
                               "Private bridges are harder to block than public ones."),
    "set.bridge.get": ("Obtenir des ponts", "Get bridges"),
    "set.bridge.count": ("{n} pont(s) reconnu(s)", "{n} bridge(s) recognised"),
    "set.anon.changed": ("Connexion modifiée : réactive l'interrupteur pour te connecter.",
                         "Connection changed: turn the switch back on to connect."),
    "set.proxy.placeholder": ("serveur:1080 ou socks5://utilisateur:motdepasse@serveur:1080",
                              "server:1080 or socks5://user:password@server:1080"),
    "set.proxy.hint": ("Colle l'adresse SOCKS5 ou HTTP fournie par ton service VPN ou ton serveur, puis active "
                       "l'interrupteur « Proxy » de la fenêtre principale. Sans préfixe, SOCKS5 est utilisé.",
                       "Paste the SOCKS5 or HTTP address given by your VPN service or server, then turn on the "
                       "\"Proxy\" switch in the main window. Without a prefix, SOCKS5 is used."),
    "set.proxy.test": ("Tester", "Test"),
    "set.proxy.testing": ("Test en cours…", "Testing…"),
    "set.proxy.ok": ("Ça marche · IP de sortie : {v}", "It works · exit IP: {v}"),
    "set.auto_update": ("Vérifier les mises à jour au démarrage", "Check for updates on startup"),
    "set.updates": ("Mises à jour", "Updates"),
    "set.check_now": ("Vérifier maintenant", "Check now"),
    "set.components": ("Composants", "Components"),
    "set.found": ("trouvé", "found"),
    "set.missing": ("introuvable", "not found"),
    "set.versions": ("{app} {v} · yt-dlp {y}", "{app} {v} · yt-dlp {y}"),

    # --- mises à jour ---
    "upd.checking": ("Recherche de mises à jour…", "Checking for updates…"),
    "upd.repo_unreachable": ("le dépôt GitHub {v} est introuvable ou privé, les nouvelles versions ne peuvent pas être détectées",
                             "the GitHub repository {v} cannot be found or is private, new versions cannot be detected"),
    "upd.none": ("Tout est à jour.", "Everything is up to date."),
    "upd.failed": ("Vérification impossible : {v}", "Update check failed: {v}"),
    "upd.app": ("Nouvelle version {v} disponible — clique pour la télécharger",
                "New version {v} available — click to download"),
    "upd.app_downloading": ("Téléchargement de Glane {v}…", "Downloading Glane {v}…"),
    "upd.app_ready": ("Glane {v} est prête — clique pour redémarrer (sinon : à la fermeture)",
                      "Glane {v} is ready — click to restart (otherwise: when you close the app)"),
    "upd.app_installed": ("Glane a été mise à jour : version {v}", "Glane has been updated: version {v}"),
    "upd.restart_confirm": ("Glane va se fermer pour installer la nouvelle version (une fenêtre montre "
                            "la progression), puis se relancer tout seul.\n\n"
                            "Les téléchargements en cours seront mis en pause : il suffira de cliquer "
                            "sur « Tout reprendre ». Continuer ?",
                            "Glane will close to install the new version (a window shows the progress), "
                            "then start again by itself.\n\n"
                            "Downloads in progress will be paused: just click “Resume all” afterwards. "
                            "Continue?"),
    "upd.ytdlp_downloading":("Mise à jour de yt-dlp {v}…", "Updating yt-dlp {v}…"),
    "upd.ytdlp_done": ("yt-dlp {v} installé — redémarre l'appli pour l'utiliser",
                       "yt-dlp {v} installed — restart the app to use it"),

    # --- barre d'état ---
    "status.ffmpeg_missing": ("ffmpeg introuvable : fusion et conversion désactivées",
                              "ffmpeg not found: merging and conversion disabled"),
    "status.js_missing": ("Aucun runtime JavaScript (Deno / Node) : YouTube peut être limité",
                          "No JavaScript runtime (Deno / Node): YouTube may be limited"),
}


def detect_language():
    try:
        code = (locale.getlocale()[0] or "").lower()
    except (ValueError, TypeError):
        code = ""
    return "fr" if code.startswith("fr") else "en"


def set_language(lang):
    global _lang
    _lang = detect_language() if lang not in ("fr", "en") else lang
    return _lang


def get_language():
    return _lang


def t(key, **kwargs):
    entry = STRINGS.get(key)
    if entry is None:
        return key
    text = entry[0 if _lang == "fr" else 1]
    return text.format(**kwargs) if kwargs else text
