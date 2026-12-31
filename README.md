# SUpCleaner

Nettoyeur et optimiseur pour Windows 11, gratuit et sans publicité, écrit en Python avec PySide6 (Qt pour Python).
Tout est en français, et rien n'est supprimé sans que tu l'aies demandé.

> **In English.** SUpCleaner is a free, open-source cleaner and health checker for Windows 11, written in Python with
> PySide6. It previews everything before deleting, backs up registry changes, and can undo privacy and startup tweaks.
> No ads, no data sent to the author, and signed updates. The interface is in French only. MIT licence.

![Bilan de santé : note sur 100 et vérifications de sécurité](docs/bilan.png)

| Nettoyage en trois étapes | Confidentialité |
|---|---|
| ![Page Nettoyage](docs/nettoyage.png) | ![Page Confidentialité](docs/confidentialite.png) |

*Captures faites avec des données fictives.*

- **Nettoyage** de Windows, des navigateurs et des applications, avec une analyse qui montre tout avant de supprimer
- **Bilan de santé** : sécurité, mises à jour, intégrité de Windows, disque, matériel, note sur 100
- **Confidentialité** : diagnostics facultatifs, recommandations, publicité, Recall, avec retour en arrière
- **Démarrage et services, extensions, désinstalleur** et restes de logiciels (Corbeille, sauvegarde du registre)
- **Doublons, disque (espace occupé, optimisation, effacement), mise en veille des programmes, mode jeu**
- **Mises à jour** des logiciels (winget) et des pilotes (Windows Update)

> **À lire avant usage.** SUpCleaner supprime des fichiers et modifie des réglages de Windows. Lis le résultat de
> l'analyse avant de nettoyer et crée un point de restauration. Logiciel fourni sans garantie (licence MIT). Projet
> indépendant, sans lien avec CCleaner, Piriform ou Gen Digital.

## Installer

1. Télécharge `SUpCleaner-<version>-windows.zip` dans la page
   [Releases](https://github.com/Solal-urien/SUpCleaner/releases).
2. Décompresse-le et garde le dossier entier : `SUpCleaner.exe` a besoin des fichiers à côté de lui. Le meilleur
   emplacement est `C:\Program Files`, où un programme sans droits administrateur ne peut pas le modifier.
3. Lance `SUpCleaner.exe`. Windows peut afficher « Windows a protégé votre ordinateur », car l'exe n'a pas de
   certificat payant : « Informations complémentaires » puis « Exécuter quand même ».

Prévu pour Windows 11. Windows 10 (1809 ou plus récent) devrait convenir mais n'est pas testé.

Quand une version plus récente existe, un bouton apparaît en haut à gauche. Il télécharge le zip, vérifie sa
signature, essaie la nouvelle version, puis remplace le dossier. En cas d'échec, l'ancienne version reste en place.

## Vie privée et sécurité

SUpCleaner n'envoie aucune donnée de ton PC à son auteur. Une fois par jour au plus, il demande à GitHub le numéro de
la dernière version, et une fois par semaine au plus les règles de nettoyage winapp2 (désactivables au premier lancement
et dans Paramètres). winget et Windows Update interrogent les serveurs de Microsoft.
Les rapports exportés ne contiennent ni chemin, ni nom de fichier, d'utilisateur ou de PC.

Ce qui est protégé, ce qui ne l'est pas, et comment signaler une faille : [SECURITY.md](SECURITY.md).

## Lancer depuis les sources (Python 3.12 à 3.14)

```powershell
git clone https://github.com/Solal-urien/SUpCleaner.git
cd SUpCleaner
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m supcleaner --admin
```

Vérifications, création de l'exécutable, publication, dossiers de données : [docs/developpement.md](docs/developpement.md).
Versions : [CHANGELOG.md](CHANGELOG.md).

## Licence et crédits

Code sous licence MIT (fichier `LICENSE`). Bibliothèques : Qt et PySide6 (LGPL v3, fichiers séparés et remplaçables
dans `_internal`), psutil (BSD), PyYAML (MIT), cryptography (Apache 2.0 ou BSD).

Avis sur les applications du Store (`supcleaner/assets/storeapps.json`) : d'après
[Win11Debloat](https://github.com/Raphire/Win11Debloat), licence MIT (texte dans `storeapps-LICENSE.txt`).
Règles winapp2.ini : projet [Winapp2](https://github.com/MoscaDotTo/Winapp2) et contributeurs, licence CC BY-SA 4.0.
