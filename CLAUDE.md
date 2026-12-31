# Glane — notes pour Claude

Appli de bureau (Python, customtkinter) autour de yt-dlp : file de téléchargements avec
pause / reprise, presets de formats (ffmpeg), connexion anonyme (Tor intégré par défaut, ponts
Tor, ou proxy de l'utilisateur), mises à jour automatiques (l'appli par son installeur Inno
Setup, yt-dlp depuis PyPI). Ancien nom : WebVidDL (les données sont migrées automatiquement).
Interface et commentaires en français ; commits et PR en anglais. L'utilisateur écrit en
français : lui répondre en français, simplement.

## Règles GitHub (à respecter absolument)
En novembre 2026, GitHub a bloqué l'organisation (rouverte en décembre après une demande au
support), très probablement à cause de tests qui lançaient Tor sur ses machines et de
diagnostics qui ouvraient YouTube via Tor depuis celles-ci. Depuis :
- Ne jamais lancer le workflow, relancer une exécution ou pousser un tag sans que
  l'utilisateur le demande. Le workflow ne sert qu'à publier une version : une exécution
  teste, construit et publie. Aucun diagnostic sur les machines de GitHub.
- Jamais de Tor sur les machines de GitHub : pas de paquet `tor`, ni `tor.exe` ni `lyrebird.exe`
  lancés. Tor y est seulement téléchargé (et vérifié) pour être livré dans l'installeur. Les
  tests avec le vrai Tor sont sautés quand `GITHUB_ACTIONS=true` ; `tests/test_ci.py` y veille.
- Jamais d'Internet dans les tests : tout est simulé sur la machine (127.0.0.1) ;
  `tests/conftest.py` bloque toute connexion vers l'extérieur.
- Jamais de vrai site (YouTube...) depuis les machines de GitHub. Les vérifications réelles
  (Tor, ponts, YouTube) se font sur le PC de l'utilisateur.
- Envoyer une branche ou ouvrir une PR ne lance rien : le workflow ne démarre qu'avec
  « Run workflow » ou un tag `v*` poussé.

## Choix faits
- On garde customtkinter pour l'instant (PySide6 envisagé plus tard, pas décidé).
- Tor reste le mode par défaut, mais ne démarre que quand l'utilisateur active l'interrupteur ;
  le proxy perso est dans Réglages → Connexion.
- Via Tor : un nouveau circuit par essai, 12 essais max (YouTube refuse des sorties Tor). Un
  lien faux ou une vidéo inexistante est reconnu sans faire les 12 essais.
- Mode strict : une option, désactivée par défaut, qui explique ce qu'elle implique avant
  d'être activée (rien ne se connecte sans Tor ou le proxy, mises à jour comprises).
- Peu d'options : n'en ajouter que si c'est vraiment utile, trop d'options gênent l'utilisateur.
- ffmpeg ignore les proxys SOCKS : Glane lui impose `-http_proxy` (tunnel HTTP de Tor, proxy
  http de l'utilisateur, ou une impasse). ffmpeg ne doit jamais se connecter en direct quand
  Tor ou un proxy est actif.
- Les protocoles qui ignorent les proxys (ftp, rtmp...) sont refusés avec Tor ou un proxy.
- `app/ydl.py` contient tout ce qui change l'intérieur de yt-dlp. Ce qui protège l'adresse IP doit
  réussir, sinon Glane revient au yt-dlp livré avec lui ; le reste (`_fix_...`) est facultatif, pour ne
  pas bloquer les mises à jour de yt-dlp.
- Après une coupure réseau, on attend et on réessaie. Un morceau de vidéo manquant n'est jamais
  ignoré en silence. Une qualité absente est redemandée une fois, puis affichée telle qu'elle est.
- Un direct arrêté, en pause ou coupé par la fermeture de Glane est terminé et gardé (pas de reprise
  possible).
- Mises à jour de l'appli : installeur `Glane-setup.exe` de la release GitHub, empreinte
  SHA-256 vérifiée, installé en `/SILENT` à la fermeture de Glane.
- Ne jamais affaiblir les vérifications : empreintes des téléchargements, signature GPG de Tor,
  dépendances figées avec empreintes dans `requirements-lock.txt` (sauf yt-dlp).
- Dépôt public dans l'organisation Chacun-glane-ce-qu-il-peut (ancien : Synthettikk/appli-yt-dlp).
- Versions : MAJEUR.MINEUR.CORRECTIF ; `config/settings.json` et le tag `vX.Y.Z` identiques ;
  ne jamais réutiliser une version publiée.

## Pièges de Windows
- Un fichier ouvert ne peut être ni renommé ni effacé, et l'antivirus en garde parfois un ouvert un
  instant : tout fermer, et passer par `paths.replace` (qui insiste).
- `tor.exe` ne lit que l'alphabet du système : lui donner les chemins par `paths.ascii_path`.
- La taille d'écran donnée par Tk est fausse avec la mise à l'échelle : utiliser `app/screen.py`.
- Noms réservés (Con, Nul...) et chemins de 259 caractères au plus : voir `output_template`.

## Façon de travailler
- L'utilisateur teste sous Windows ; ici, on teste sous Linux.
- Chaque changement vient avec ses tests. Quand ils passent, ouvrir la PR sans demander
  (souhait de l'utilisateur) ; il fusionne et publie lui-même.
- Textes de l'interface dans `app/i18n.py` (français et anglais).

## Publier une version
1. Mettre la nouvelle version dans `config/settings.json` et l'amener sur `main` (PR).
2. L'utilisateur : Actions → Build → Run workflow → `main` → cocher « Publier la release ».

## À faire
- Traces locales : plan proposé, en attente de l'accord de l'utilisateur (journal sans liens,
  titres ni identifiants de vidéos, recommencé à chaque lancement ; téléchargements terminés
  oubliés à la fermeture ; bouton « Effacer les traces » ; pas de nouvelle option).
- Version Linux ; signature de l'exécutable (SignPath, il faut d'abord choisir une licence).

## Commandes
- Lancer : `python main.py` ; tests : `python -m pytest tests`
- Installeur : `python fetch_binaries.py` puis `python build.py --installer`
