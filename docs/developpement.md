# Développement

## Préparer le dossier

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Pour passer à une nouvelle archive des sources, décompresse-la dans le dossier PARENT de `supcleaner` : les fichiers
sont remplacés, `.venv` est conservé, et `--clean` efface les fichiers retirés depuis l'ancienne version.

```powershell
tar -xf $HOME\Downloads\SUpCleaner-x.y.z.zip -C $HOME\Documents; cd $HOME\Documents\supcleaner; .venv\Scripts\python.exe tools\check.py --clean
```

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

## Créer l'exécutable

```powershell
.venv\Scripts\python.exe tools\build_exe.py
```

PyInstaller copie dans un dossier un Python complet, les bibliothèques et SUpCleaner, plus un petit `SUpCleaner.exe`
qui démarre l'ensemble. Le script lance ensuite l'exécutable en autotest, puis crée le zip et son empreinte SHA-256
dans `dist\`. La recette est dans `SUpCleaner.spec`.

## Publier une version

Une seule fois, créer la clé de signature. La clé privée va dans `%USERPROFILE%\.supcleaner-release`, protégée par un
mot de passe ; en garder une copie sur une clé USB. La clé publique (`supcleaner/assets/release-keys.txt`) est à
envoyer sur GitHub.

```powershell
.venv\Scripts\python.exe tools\release.py --new-key
```

À chaque version (numéro dans `supcleaner/__init__.py`), une fois GitHub Actions au vert :

```powershell
git tag v1.6.2; git push origin v1.6.2; .venv\Scripts\python.exe tools\release.py
```

L'étiquette Git (`tag`) donne un nom fixe à cette version du code. `release.py` crée l'exécutable et signe le zip, puis
dépose un brouillon de release sur GitHub avec trois fichiers : `.zip`, `.zip.sig` (signature) et `.zip.sha256`
(empreinte, encore lue par les versions 1.4.0 et antérieures). Les notes viennent de `CHANGELOG.md`. Un brouillon n'est
visible que par l'auteur : le relire, cliquer sur le crayon (modifier), puis « Publish release ».

Le dépôt passe par `gh`, l'outil en ligne de commande de GitHub, à installer et à connecter une fois. Sans lui,
`release.py` affiche l'adresse où déposer les fichiers à la main.

```powershell
winget install --id GitHub.cli --exact
gh auth login
```

## Où sont les données

`%LOCALAPPDATA%\SUpCleaner\` :
- `settings.json` : paramètres et cases cochées
- `history.db` : historique des nettoyages (SQLite)
- `backups\` : copie des bases des navigateurs avant chaque modification (5 dernières)
- `supcleaner.log` : journal (erreurs, avertissements Qt), repris anonymisé dans le diagnostic
- `winapp2.ini` : règles communautaires (mises à jour une fois par semaine, réglable dans Paramètres)
- `custom_rules.yaml` (facultatif) : tes propres règles, au format de `supcleaner/cleaning/rules/apps.yaml`

## Sauvegardes et retours en arrière

- Démarrage et services : onglet « Éléments supprimés » > Restaurer (entrées, raccourcis, tâches, réglages de services)
- Restes de désinstallation : dossiers dans la Corbeille Windows ; clés de registre exportées dans
  `%LOCALAPPDATA%\SUpCleaner\backups\registry` (double-clic sur le .reg pour les réimporter)
- Confidentialité : « Rétablir » remet la valeur d'origine, notée dans `%LOCALAPPDATA%\SUpCleaner\privacy.json`
- Bases des navigateurs : `%LOCALAPPDATA%\SUpCleaner\backups\<navigateur>`

## Architecture

```
supcleaner/
  core/         socle : modèles, config, historique, admin, opérations fichiers
  startup/      démarrage
  extensions.py extensions des navigateurs
  uninstaller.py désinstalleur
  privacy.py    confidentialité
  health/       bilan de santé et réparation de Windows (DISM puis SFC)
  cleaning/     moteur de nettoyage
    rules/      règles YAML (Windows, applications)
    browsers.py Chromium + Firefox, cookies à conserver
    winapp2.py  règles communautaires : téléchargement, contrôle, lecture
    guard.py    ce qu'une règle communautaire ne peut jamais supprimer
    engine.py   analyse / nettoyage / historique
  gui/          interface PySide6 (une page par module)
tests/          un fichier par fonction (test_updater.py, test_privacy.py...)
```
