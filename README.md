# SUpCleaner

Nettoyeur et optimiseur pour Windows 11, gratuit et sans publicité, écrit en Python avec PySide6
(Qt pour Python). Tout est en français, et rien n'est supprimé sans que tu l'aies demandé.

- **Nettoyage** de Windows, des navigateurs et des applications, avec une analyse qui montre tout avant de supprimer
- **Bilan de santé** : sécurité, mises à jour, intégrité de Windows, disque, matériel, note sur 100
- **Confidentialité** : diagnostics facultatifs, recommandations, publicité, Recall, avec retour en arrière
- **Démarrage, extensions, désinstalleur** et restes de logiciels (Corbeille, sauvegarde du registre)
- **Doublons, analyse du disque, mise en veille des programmes, mode jeu**
- **Mises à jour** des logiciels (winget) et des pilotes (Windows Update)

> **À lire avant usage.** SUpCleaner supprime des fichiers et modifie des réglages de Windows. Lis le
> résultat de l'analyse avant de nettoyer et crée un point de restauration. Logiciel fourni sans garantie (licence MIT).
> Projet indépendant, sans lien avec CCleaner, Piriform ou Gen Digital.

## Installer (sans Python)

1. Télécharge `SUpCleaner-<version>-windows.zip` dans la page « Releases » du dépôt.
2. Décompresse-le où tu veux et garde le dossier entier : `SUpCleaner.exe` a besoin des fichiers à côté de lui.
3. Lance `SUpCleaner.exe`. Windows peut afficher « Windows a protégé votre ordinateur », car l'exe n'est pas
   signé : « Informations complémentaires » puis « Exécuter quand même ».

Prévu pour Windows 11. Windows 10 (1809 ou plus récent) devrait convenir mais n'est pas testé.

**Mise à jour.** Quand une version plus récente existe, un bouton apparaît en haut à gauche. Il télécharge le zip,
contrôle son empreinte, vérifie que la nouvelle version démarre, puis remplace le dossier et rouvre SUpCleaner. En cas
d'échec, l'ancienne version reste en place. Ne range pas d'autres fichiers dans le dossier de SUpCleaner : la mise à
jour automatique serait refusée pour ne pas les déplacer.

**Vie privée.** SUpCleaner n'envoie aucune donnée de ton PC à son auteur. Une fois par jour au plus, il demande à
GitHub le numéro de la dernière version (GitHub voit ton adresse IP, comme pour toute visite) et affiche un bouton
s'il y en a une plus récente. Rien n'est installé sans ton clic, et la vérification se désactive dans Paramètres. Les
pages de mises à jour utilisent winget et Windows Update, qui interrogent les serveurs de Microsoft.

## Lancer depuis les sources (Python 3.12 à 3.14)

```powershell
git clone https://github.com/Solal-urien/SUpCleaner.git
cd SUpCleaner
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m supcleaner --admin
```

Puis Paramètres > Outils > « Créer un raccourci sur le Bureau ».

## Créer l'exécutable

```powershell
.venv\Scripts\python.exe tools\build_exe.py
```

PyInstaller copie dans un dossier un Python complet, les bibliothèques et SUpCleaner, plus un petit
`SUpCleaner.exe` qui démarre l'ensemble. Le script lance ensuite l'exécutable en autotest, puis crée le zip
et son empreinte SHA-256 dans `dist\`. La recette est dans `SUpCleaner.spec`.

## Publier une version

Le numéro est dans `supcleaner/__init__.py`. Une étiquette Git (un nom fixe donné à une version du code) lance
les vérifications sur GitHub, puis dépose le zip dans une « release » en brouillon, à relire et publier à la main :

```powershell
git tag v1.4.0; git push origin v1.4.0
```

## Mise à jour vers une nouvelle version

Décompresse l'archive dans le dossier PARENT de ton dossier `supcleaner` : les fichiers sont
remplacés et ton `.venv` est conservé.

```powershell
tar -xf $HOME\Downloads\SUpCleaner-0.x.zip -C $HOME\Documents; cd $HOME\Documents\supcleaner; .venv\Scripts\python.exe tools\check.py --clean
```

`tar` ne supprime jamais les fichiers retirés d'une version à l'autre : `--clean` efface ceux
qui ne figurent plus dans `tools/files.txt`, puis lance toutes les vérifications.

## Lancement

Le plus simple : Paramètres > « Créer un raccourci sur le Bureau » (une fois), puis double-clic.

```powershell
.venv\Scripts\python.exe -m supcleaner            # mode utilisateur
.venv\Scripts\python.exe -m supcleaner --admin    # demande l'élévation UAC (règles système)
```

Ou bien double-clique sur `SUpCleaner.bat`, qui lance l'appli en administrateur.

**« Analyser » ne supprime jamais rien** : l'analyse affiche ce qui peut être libéré. Décoche ce que tu veux
garder, puis « Nettoyer » supprime après confirmation.

## Vérification du code

```powershell
.venv\Scripts\python.exe tools\check.py                 # pyflakes, vulture, bandit, mypy, pytest (< 1 min)
.venv\Scripts\python.exe tools\mutation.py              # test de mutation, à part car long (20 à 40 min par module)
.venv\Scripts\python.exe tools\mutation.py duplicates   # un seul module
.venv\Scripts\python.exe tools\cover.py                 # couverture : lignes jamais exécutées par les tests
```

- **pyflakes** : erreurs simples (imports inutilisés, noms inconnus)
- **vulture** : code mort ; faux positifs justifiés dans `tools/vulture_whitelist.py`
- **bandit** : sécurité ; chaque exception est commentée (`# Sécurité (Bxxx) : ...`) juste au-dessus
- **mypy** : cohérence des types (configuration dans `mypy.ini`, analysé comme sous Windows)
- **Hypothesis** : tests par propriétés dans `tests/test_properties.py`, en mode déterministe par défaut ;
  pour chercher de nouveaux cas au hasard : `$env:HYPOTHESIS_PROFILE = "explorer"` puis pytest
- **frcheck** (`tools/frcheck.py`, dans check.py) : pièges du français : fichiers en UTF-8 sans BOM, accents
  composés (NFC), texte abîmé par un mauvais encodage (un « é » devenu deux caractères), caractères invisibles, tirets cadratins, accents dans les noms,
  `open()` / `read_text()` / `subprocess` sans `encoding="utf-8"`. Les tests tournent aussi avec
  `-X warn_default_encoding` : un encodage implicite dans SUpCleaner y devient une erreur.
- **coverage** : part du code exécutée par les tests, page détaillée dans `coverage-html/index.html`. Une ligne
  couverte est exécutée, pas forcément vérifiée : c'est le test de mutation qui dit si une erreur serait vue
- **cosmic-ray** : test de mutation sur `uninstaller.py`, `duplicates.py` et `updater.py` (un fichier `tools/cosmic-ray*.toml` par module) ;
  mesure si les tests détectent des erreurs introduites exprès. Affiche une progression et un score
  (tués / (tués + survivants)) ; le détail des survivants est écrit dans `mutation-report.md`.
  Le code source est restauré même si on interrompt avec Ctrl+C.

## Où sont les données

`%LOCALAPPDATA%\SUpCleaner\` :
- `settings.json` : paramètres et cases cochées
- `history.db` : historique des nettoyages (SQLite)
- `backups\` : copie des bases des navigateurs avant chaque modification (5 dernières)
- `supcleaner.log` : journal (erreurs, avertissements Qt), repris anonymisé dans le diagnostic
- `winapp2.ini` : règles communautaires (Paramètres > Télécharger / mettre à jour)
- `custom_rules.yaml` (facultatif) : tes propres règles, au format de `supcleaner/cleaning/rules/apps.yaml`

## Architecture

```
supcleaner/
  core/         socle : modèles, config, historique, admin, opérations fichiers
  startup/      démarrage (9)
  extensions.py extensions des navigateurs (10)
  uninstaller.py désinstalleur (15)
  privacy.py    confidentialité
  health/       bilan de santé (6, 7) et réparation de Windows (DISM puis SFC)
  cleaning/     moteur de nettoyage
    rules/      règles YAML (Windows, applications)
    browsers.py Chromium + Firefox, liste blanche de cookies
    engine.py   analyse / nettoyage / historique
  gui/          interface PySide6 (une page par module)
tests/
```

Chaque futur module (démarrage, doublons, etc.) aura son dossier à côté de `cleaning/`
et sa page dans `gui/`, sur le même modèle.

## Fonctionnalités livrées

| N° | Fonction | État |
|---|---|---|
| 1 | Nettoyage Windows (temp, WER, dumps, cache shaders, Windows Update, corbeille, DNS...) | ✅ |
| 2 | Navigateurs : Chrome, Edge, Brave, Vivaldi, Opera, Firefox | ✅ |
| 3 | Applications tierces (Discord, Spotify, Steam, Teams, VS Code...) + règles perso | ✅ |
| 4 | Liste blanche de cookies (+ choix parmi les cookies existants) | ✅ |
| 20 | Suppression sécurisée 1/3/7 passes | ✅ |
| 27 | Interface sombre/claire | ✅ |
| 28 | Historique + graphique | ✅ |
| 29 | Mode simulation (remplacé par l'analyse en 1.4.0) | ✅ |
| 3+ | Règles communautaires winapp2.ini (fichiers ; registre à venir) | ✅ 0.2 |
| | Rapport d'analyse anonymisé (bouton « Exporter le rapport ») | ✅ 0.2 |
| 9 | Démarrage : registre, dossiers, tâches planifiées, services (activer, désactiver, supprimer, restaurer) | ✅ 0.3 |
| 10 | Extensions des navigateurs : inventaire et niveau d'accès estimé | ✅ 0.3 |
| 15 | Désinstalleur : programmes, applications du Store, restes (Corbeille + sauvegarde .reg) | ✅ 0.3 |
| | Restes : tâches planifiées, démarrage et associations de fichiers du programme | ✅ 0.4 |
| | Rapport de diagnostic global, journal `supcleaner.log`, logo, raccourci Bureau | ✅ 0.4 |
| | Nom SCleaner, sécurité winapp2 (programmes ouverts, règles sensibles), restes d'un programme déjà désinstallé, analyse de code | ✅ 0.5 |
| 16 | Analyse du disque : dossiers, types de fichiers, plus gros fichiers (Corbeille) | ✅ 0.6 |
| 17 | Doublons : taille > 0, empreinte partielle puis complète, liens physiques, OneDrive, un exemplaire toujours gardé | ✅ 0.6 |
| | Sélection recommandée, détail réel et durée par règle dans le rapport | ✅ 0.6 |
| 16 | Carte en boîtes cliquables (treemap) synchronisée avec l'arborescence | ✅ 0.7 |
| 17 | Doublons de dossiers entiers ; chemins complets et panneau de comparaison | ✅ 0.7 |
| | Nettoyage : étapes Analyser puis Nettoyer indiquées ; test de mutation séparé (`tools/mutation.py`) | ✅ 0.7.1 |
| 18 | Points de restauration : liste, création (sans la limite de 24 h), suppression (le plus récent gardé) | ✅ 0.8 |
| 19 | Effacement de l'espace libre (`cipher /w`, 3 passes), déconseillé et signalé sur SSD | ✅ 0.8 |
| 25 | Matériel : processeur, mémoire, carte graphique, disques (SMART : usure, température), batterie | ✅ 0.8 |
| 26 | Optimisation des disques : TRIM (SSD) ou défragmentation (HDD) via `Optimize-Volume` | ✅ 0.8 |
| | Chemins de plus de 260 caractères (Windows Update) ; explication de chaque élément matériel ; batterie via powercfg | ✅ 0.8.1 |
| 8 | Mise en veille des programmes : démarrage, tâches, services et processus d'arrière-plan coupés, réveil exact | ✅ 0.9 |
| 11 | Mode jeu : suspension des programmes cochés, mode d'alimentation performances, reprise garantie | ✅ 0.9 |
| | Recherche dans la page Nettoyage (sans tenir compte des accents) | ✅ 0.10 |
| 15+ | Restes de logiciels : tous les dossiers orphelins et raccourcis cassés, sans connaître le nom du logiciel | ✅ 0.10 |
| 12 | Mises à jour des logiciels avec winget (choix, logiciels ignorés, journal) | ✅ 0.10 |
| 13 | Pilotes : mises à jour de Windows Update, périphériques en erreur, inventaire et âge | ✅ 0.10 |
| 12 | Onglet Windows Update (sécurité, .NET) dans les mises à jour des logiciels | ✅ 0.10.1 |
| | Restes : jonctions (« Menu Démarrer », « Fichiers communs ») exclues ; winget : version x86 demandée pour les paquets 32 bits | ✅ 0.10.2 |
| | Mises à jour de Windows confiées à la page Windows Update | ✅ 0.10.3 |
| | Contrôle des pièges du français (`tools/frcheck.py`) dans check.py ; dossier de données de SUpCleaner exclu des restes | ✅ 0.10.4 |
| | Une seule icône dans la barre des tâches (identité SUpCleaner dans les raccourcis) ; détection et suppression des fichiers d'anciennes versions (`tools/stale.py`, `check.py --clean`) | ✅ 0.10.5 |
| 6, 7 | Bilan de santé : note sur 100, une trentaine de vérifications (sécurité, mises à jour, intégrité de Windows, stockage, performances, matériel) selon les verdicts de Windows et les critères de Microsoft ; bouton « Réparer Windows » (DISM puis SFC) ; affichage de la clé de récupération BitLocker | ✅ 0.11.0 |
| | Restes : composants partagés (CEF, notifications), noms génériques et effets audio des fabricants exclus ; code dédoublonné (une seule page à chargement différé, une seule écriture JSON atomique) | ✅ 0.11.1 |
| | Réparer Windows : erreur DISM 0x800F0915 expliquée, renvoi vers « Résoudre les problèmes à l'aide de Windows Update » ; journal DISM/SFC sans lignes coupées | ✅ 0.11.2 |
| | Relecture complète du code, un test par défaut corrigé (`tests/test_v0113.py`) : suppressions plus prudentes, sauvegardes écrites avant toute suppression, anonymisation des chemins avec espaces ; rapport : état des vérifications de sécurité, alertes des anciennes versions masquées | ✅ 0.11.3 |
| | Tests indépendants des programmes ouverts sur le PC | ✅ 0.11.4 |
| | Recherche commune à toutes les pages (Ctrl+F), pages sans choix à faire chargées seules (F5 pour relire), pilotes facultatifs dans le bilan, désinstalleur disparu géré, exécutable Windows, licence MIT, tests automatiques GitHub | ✅ 0.12.0 |
| | Nouveau nom : SUpCleaner (SCleaner jusqu'à la 0.12, déjà pris par un autre logiciel) ; réglages, historique et sauvegardes repris au premier lancement | ✅ 0.13.0 |
| | Sans droits administrateur : plus de faux « TPM absente » ni « protection désactivée », bilan signalé comme partiel ; versions des bibliothèques lues dans l'exécutable | ✅ 0.13.1 |
| | L'exécutable demande les droits administrateur dès le double-clic (refus : mode limité) ; fermeture immédiate même pendant un bilan ; création de l'exe : message clair si l'ancien est encore ouvert | ✅ 0.13.2 |
| | Tests isolés du PC : ils ne lisent ni ne suppriment jamais les vrais dossiers ou le vrai registre (échec vu sur GitHub Actions) | ✅ 0.13.3 |
| | Avertissement au premier lancement ; annonce des nouvelles versions (GitHub, une fois par jour, désactivable) | ✅ 0.14.0 |
| | Barre d'activité commune à toutes les pages ; page Démarrage de nouveau utilisable après une erreur de lecture | ✅ 0.15.0 |
| | Mise à jour de l'exécutable en un clic : empreinte contrôlée, nouvelle version essayée avant l'échange, retour arrière en cas d'échec | ✅ 0.16.0 |
| | Exceptions de sécurité (bandit) placées exactement sur la ligne concernée | ✅ 0.16.1 |
| | La fenêtre ne s'élargit plus quand « Annuler » apparaît ; bouton « Mettre à jour vers la version… » ; mesure de la couverture des tests ; rapport anonymisé et règles spéciales testés | ✅ 0.16.2 |
| | Historique : espace libéré par outil et dans le temps ; réouverture plus robuste après une mise à jour | ✅ 0.16.3 |
| | Test de mutation dans une copie temporaire : le projet n'est plus modifié pendant qu'il tourne | ✅ 0.16.4 |
| | Test de mutation : score juste sous Windows (accents) ; mise à jour testée plus à fond (limites de taille, place libre, lancement réel) | ✅ 0.16.5 |
| | Redémarrage conseillé au moins une fois par semaine (source : NSA, 2023) ; SolidDocuments n'est plus proposé comme reste | ✅ 0.16.6 |
| | Fenêtre en plein écran au premier lancement, puis comme elle a été laissée ; bouton de mise à jour en haut à gauche ; boutons « Oui », « Non » et « Annuler » en français | ✅ 0.17.0 |
| | **Première version stable** : nettoyage, Corbeille, démarrage, réparation de Windows et mise à jour en un clic essayés sur deux PC | ✅ 1.0.0 |
| | Test des règles communautaires exécuté sur tous les PC (il était ignoré faute de fichier) | ✅ 1.0.1 |
| | Page Confidentialité (diagnostics facultatifs, publicité, recommandations, Recall, Copilot) avec retour exact à la valeur d'origine ; bilan : démarrage rapide (modifiable) et restauration à un instant donné (état, place occupée) | ✅ 1.1.0 |
| | Confidentialité : neuf réglages de plus (Bing, Edge, suggestions, voix) et alerte quand Windows réactive un réglage coupé ; désinstalleur : avis sur les applications du Store ; démarrage rapide modifiable depuis la page Démarrage | ✅ 1.2.0 |
| | Règles communautaires du Bloc-notes, de l'Horloge et du stockage des sites : confirmation demandée avant tout nettoyage (notes non enregistrées, alarmes) | ✅ 1.2.1 |
| | Paramètres : « Ajouter à la barre des tâches » ; bilan : redémarrage direct dans le BIOS pour activer le démarrage sécurisé ; mises à jour : signale les applications Microsoft 365 Companion, abandonnées | ✅ 1.3.0 |
| | Extensions : les modules internes des versions récentes de Firefox ne sont plus affichés comme « Hors store » | ✅ 1.3.1 |
| | Nettoyage en trois étapes (choisir, analyser, nettoyer), sans mode simulation ; restes : services de Windows, signature des programmes et modules audio pris en compte ; Corbeille et historiques décochés par défaut ; confirmation avant les règles Clipchamp et Ableton Live | ✅ 1.4.0 |

## Sauvegardes et retours en arrière

- Démarrage : onglet « Éléments supprimés » > Restaurer (entrées, raccourcis, tâches, réglages de services)
- Restes de désinstallation : dossiers dans la Corbeille Windows ; clés de registre exportées dans
  `%LOCALAPPDATA%\SUpCleaner\backups\registry` (double-clic sur le .reg pour les réimporter)
- Confidentialité : « Rétablir » remet la valeur d'origine, notée dans `%LOCALAPPDATA%\SUpCleaner\privacy.json`
- Bases des navigateurs : `%LOCALAPPDATA%\SUpCleaner\backups\<navigateur>`

## Rapport d'analyse

Après une analyse, « Exporter le rapport » enregistre un fichier `.md` et le copie dans le
presse-papiers. Il ne contient que des statistiques : totaux, détail par règle, ancienneté,
tailles et extensions des fichiers. Aucun chemin, nom de fichier, nom d'utilisateur, nom de PC
ni domaine de cookie. Les noms des logiciels détectés (règles) y figurent.

## Licence et crédits

Code sous licence MIT (fichier `LICENSE`). Bibliothèques : Qt et PySide6 (LGPL v3, fichiers séparés et
remplaçables dans `_internal`), psutil (BSD), PyYAML (MIT).

Avis sur les applications du Store (`supcleaner/assets/storeapps.json`) : d'après
[Win11Debloat](https://github.com/Raphire/Win11Debloat), licence MIT (texte dans `storeapps-LICENSE.txt`).

Règles winapp2.ini : projet [Winapp2](https://github.com/MoscaDotTo/Winapp2) et contributeurs,
licence CC BY-SA 4.0.
