# WebVidDL (appli-yt-dlp)

FR

Une interface graphique dédiée à yt-dlp pour simplifier le téléchargement de contenu et ajouter la possibilités d'anonymiser les connexions en passant par le 
réseau Tor.
Reste à gérer certains cas d'erreurs, et d'afficher le message dans l'interface.
Elle offre les fonctionnalités suivantes :

- **Choix des options de téléchargement**  
    Choix des options via une interface graphique (url de la vidéo, audio seulement
    ou audio et vidéo, qualité, connexion via tor,...).
    On pourrait ajouter des options comme téléchargement de playlist, de postprocess : conversion, réencodage, etc et 
    faire une liste de téléchargements dans une interface à part qui peut être affichée ou cachée en 
    cliquant sur un bouton.
    Il faut aussi gérer le dossier de destination pour les téléchargements.

- **Connexion via Tor**  
    Possibilité d'utiliser Tor pour anonymiser les connexions (si Tor est installé, 
    et que l'option est cochée, démarre automatiquement Tor en tâche de fond via Stem
    ou autre et envoie les connexions sur le proxy 9050 où Tor écoute).

- **Mise à jour automatique**  
    Un updater est fourni : il vérifie sur GitHub (dans le fichier settings.json) s'il existe une nouvelle version et met à jour l'application en conséquence. Se lance 
    automatiquement au démarrage (avec possiblité de mettre un bouton dans le GUI 
    pour que l'utilisateur lance une vérification lui-même).
    (A faire.)

- **Exécutable autonome**  
    Distribué sous forme d'exécutable Windows (ou autre, à ajouter) grâce à PyInstaller, sans nécessiter d'installations supplémentaires côté utilisateur.
    (A faire.)


EN

A dedicated graphical interface for yt-dlp to simplify content downloading and add the ability to anonymize connections via the Tor network.
It remains to manage certain error cases, and to display the message in the interface.
It offers the following features:

- **Choosing downloading options**  
    Choose options via a graphical interface (video URL, audio only or audio and video, quality, connection via Tor, etc.).
    We could add options like playlist download, postprocessing: conversion, re-encoding, etc and
    create a download list in a separate interface that can be displayed or hidden with the click of a button.
    Also need to manage the destination folder for downloads.

- **Connexion via Tor**  
    Ability to use Tor to anonymize connections (if Tor is installed,
    and the option is checked, Tor automatically starts in the background via Stem
    or other and forwards connections to the 9050 proxy where Tor listens).

- **Automatic update**  
    An updater is provided: it checks GitHub (in the settings.json file) for a new version and updates the application accordingly. It launches automatically at startup (with the option to add a button in the GUI so the user can initiate a check themselves).
    (Not done yet.)

- **Standalone executable** 
    Distributed as a Windows executable (or other, to be added) using PyInstaller, without requiring additional user-side installations.
    (Not done yet.)
