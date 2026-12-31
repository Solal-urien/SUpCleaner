# Sécurité

SUpCleaner est lancé en administrateur : il peut supprimer des fichiers et modifier Windows. Ce document dit contre
quoi il protège, comment, et ce qu'il ne peut pas empêcher.

## Signaler une faille

Utilise « Report a vulnerability » dans l'onglet *Security* du dépôt : le message reste privé jusqu'à la correction.
N'ouvre pas d'« issue » publique pour une faille. Indique la version, les étapes et l'effet constaté, sans joindre de
données personnelles. Projet personnel : réponse dès que possible, sans délai garanti. Seule la dernière version est
corrigée.

*Please report vulnerabilities privately through the repository's Security tab. English is fine.*

## Modèle de menace

### Ce qu'on protège

- Les fichiers personnels et le bon fonctionnement de Windows
- Les droits administrateur accordés à SUpCleaner, qui ne doivent pas servir à un autre programme
- La vie privée : rien d'identifiant dans les rapports, rien d'envoyé à l'auteur

### À qui on fait confiance

Windows et ses outils, le PC de l'auteur et sa clé de signature, les bibliothèques citées dans `requirements.txt`.
GitHub sert à distribuer : son contenu est vérifié avant une mise à jour, pas cru sur parole.

### Menaces et réponses

| Menace | Réponse |
|---|---|
| Compte GitHub piraté, faux zip publié | Signature Ed25519 vérifiée avant d'ouvrir le zip. La clé privée est chiffrée sur le PC de l'auteur, jamais sur GitHub |
| Ancienne version, authentique mais vulnérable, présentée comme récente | Le numéro de version fait partie du texte signé |
| Zip modifié pendant sa fabrication sur GitHub | L'exécutable publié est créé et signé sur le PC de l'auteur ; GitHub Actions n'a que le droit de lire |
| Zip piégé qui écrit ailleurs | Chaque nom est contrôlé, tailles limitées, un seul dossier accepté |
| Faux outil Windows placé dans le PATH | Outils de Windows appelés par leur chemin complet |
| Règle de nettoyage communautaire dangereuse ou falsifiée | Fichier contrôlé avant de remplacer l'ancien ; programmes de Windows, documents personnels et clés protégés quoi que demande la règle ; adresses réseau refusées ; règles décochées par défaut, analyse affichée, confirmation des règles sensibles |
| Désinstalleur falsifié dans le registre | Commande et signature affichées avant de lancer |
| Erreur de SUpCleaner ou de l'utilisateur | Analyse sans suppression, confirmation sur « Annuler », Corbeille, sauvegarde du registre, retour en arrière |

### Ce qui n'est pas couvert

- **Le premier téléchargement.** La clé publique arrive avec l'application : si le compte est piraté le jour où tu
  installes SUpCleaner pour la première fois, rien ne permet à l'application de le voir. Même chose pour les
  versions 1.4.0 et antérieures, qui ne vérifient qu'une empreinte.
- **Le code source.** Lancé avec `git clone` ou `git pull`, SUpCleaner n'est pas vérifié par cette signature.
- **Un virus déjà actif sur ton compte Windows.** Il peut modifier les réglages de SUpCleaner, ou le programme
  lui-même s'il est rangé dans un dossier modifiable (Téléchargements, Bureau, Documents). `C:\Program Files` évite ce
  second cas.
- **Le PC de l'auteur ou une bibliothèque compromis** avant la signature : la version serait signée quand même.
- **Un pirate qui bloque les mises à jour.** Il peut cacher une nouvelle version, pas en imposer une fausse.
- **L'auteur d'une règle communautaire.** Le projet Winapp2 ne signe pas son fichier : SUpCleaner vérifie qu'il est
  cohérent et limite ce qu'une règle peut supprimer (`supcleaner/cleaning/guard.py`), mais ne peut pas prouver qui l'a
  écrit. Une règle cochée puis falsifiée pourrait encore effacer les réglages ou les données d'un logiciel : lis
  l'analyse avant de nettoyer.
- **Les récupérations de données.** Une suppression sécurisée n'est pas garantie sur un SSD.

## Vérifier une version

La clé publique se trouve dans `supcleaner/assets/release-keys.txt`. Le texte signé tient en trois
lignes : `SUpCleaner`, le numéro de version, l'empreinte SHA-256 du zip. Le fichier `.sig` contient la signature
(64 octets en base64). Le code de vérification est dans `supcleaner/core/signature.py`.

Si la clé privée est perdue ou volée, une nouvelle clé sera ajoutée et annoncée ici : il faudra alors télécharger une
fois la version suivante à la main.
