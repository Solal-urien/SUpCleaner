# Historique des versions

La version la plus récente est en haut. Les versions publiées sont sur la page
[Releases](https://github.com/Solal-urien/SUpCleaner/releases).

## 1.6.2

- Nettoyage : le choix de la suppression sécurisée (nombre de passes) est à l'étape 3, à côté du bouton « Nettoyer », et non
  plus dans Paramètres. Le choix déjà fait est gardé
- Disque > Effacement : la page précise que ses trois passes sont fixées par Windows. Ce choix n'y a jamais servi
- Comprend les corrections de la 1.6.1 : optimisation non proposée sur les clés USB et cartes mémoire en FAT32 ou exFAT

## 1.6.1

- Disque > Optimisation : une clé USB ou une carte mémoire en FAT32 ou exFAT affiche « Aucune (non pris en charge) » et la
  raison, avec le bouton désactivé. Avant, l'optimisation était lancée et échouait, car Windows ne la prévoit pas
- Disque > Optimisation : si Windows refuse un autre lecteur, une phrase claire remplace l'erreur PowerShell

## 1.6.0

- Menu plus court : « Disque » réunit l'analyse de l'espace occupé, l'optimisation et l'effacement de l'espace libre ;
  « Performances » réunit la mise en veille des programmes et le mode jeu
- « Démarrage » devient « Démarrage et services ». « Services inutiles » y est un onglet, et non plus un bouton
- Règles winapp2 : téléchargées au premier lancement, puis mises à jour une fois par semaine au plus (réglable dans la
  fenêtre de bienvenue et dans Paramètres). Elles restent décochées
- Règles winapp2, sécurité : le fichier reçu est contrôlé avant de remplacer l'ancien (adresse, taille, nombre de règles,
  version, chemins). Une règle ne peut plus supprimer les programmes de Windows, le dossier d'un logiciel, des documents
  personnels, des clés ou des coffres de mots de passe. Avant, seuls quelques dossiers entiers étaient protégés
- Cookies : plus aucun site n'est conservé d'office (Google, YouTube, Microsoft, Live et GitHub l'étaient sans raison).
  Une liste que vous aviez modifiée est gardée
- Historique : les simulations des anciennes versions ne sont plus affichées ; le rapport de diagnostic les compte encore

## 1.5.6

- Démarrage > Services : « Services inutiles… » propose douze services de Windows dont un PC personnel peut souvent se passer,
  avec leur rôle et ce que l'on perd. Ceux de Xbox, la télémétrie (DiagTrack) et la gestion par une
  entreprise (dmwappushservice) sont proposés sans être cochés. L'ancien réglage est mémorisé et peut
  être restauré
- Confidentialité : « Résultats Web dans la recherche » précise que la recherche des fichiers du PC n'est pas touchée
- Développement : tests du lancement, des thèmes, des doublons et du bilan de santé

## 1.5.5

- Nettoyage : « Analyser » mesure tous les éléments, cochés ou non ; les cases ne servent plus qu'à choisir ce qui sera
  supprimé. La place totale et celle des éléments cochés sont affichées à part. Un fichier visé par deux règles va
  toujours à celle qui est cochée
- Tailles en couleurs selon la place à libérer (rouge dès 1 Go, orange dès 100 Mo, vert en dessous) : Nettoyage, Restes de
  logiciels, Doublons, restes d'un programme désinstallé et plus gros fichiers
- Un seul rapport : le diagnostic (Paramètres) contient désormais l'analyse complète du nettoyage. Le bouton « Exporter le
  rapport » de la page Nettoyage disparaît, et les quatre boutons d'outils sont sur une seule ligne
- Bilan : aide détaillée pour entrer dans le BIOS (trois méthodes, touches par marque). La fenêtre de redémarrage cite le
  bon réglage : elle parlait du démarrage sécurisé même pour la virtualisation
- Bilan : vérification du lissage des polices, avec un bouton pour le régler
- Mises à jour : une version annoncée par winget mais absente dans la langue installée n'est plus cochée pendant 14 jours
- Règles winapp2 : les clés de registre sont indiquées comme ignorées volontairement
- Développement : tests des pages peu couvertes ; tools/release.py vérifie que l'exécutable précédent est fermé avant de
  demander le mot de passe de la clé

## 1.5.4

- Mises à jour : bouton « Désinstaller ce logiciel », qui ouvre la bonne ligne du Désinstalleur. Chaque logiciel annoncé
  par winget est recherché dans le Désinstalleur : ceux qui y manquent sont signalés et se retirent avec winget
- Désinstalleur : un paquet qui contient plusieurs applications les affiche toutes (Calendar, Files et People de
  Microsoft 365 n'apparaissaient que sous un seul de ces noms)
- Un logiciel abandonné par son éditeur n'est plus coché pour une mise à jour ; le bilan conseille de le désinstaller
- Développement : tests ajoutés sur les suppressions (doublons, restes) après un test de mutation, qui ignore désormais
  les annotations de type

## 1.5.3

- Bilan, intégrité de la mémoire : signale quand la virtualisation est coupée dans le BIOS (Windows peut alors masquer
  le réglage), explique où l'activer et propose de redémarrer dans le BIOS
- Navigateurs désinstallés dont les données sont encore là : signalés dans Nettoyage et Extensions. Le dossier laissé par
  Firefox est proposé dans « Restes de logiciels », avec un avertissement sur les favoris et les mots de passe
- Nettoyage, cache de l'optimisation de distribution : attend la fin de la suppression avant de compter (7 Go supprimés
  juste après la mesure n'étaient pas annoncés), et signale ce qui reste

## 1.5.2

- Bilan, Windows 10 : dit si le PC peut passer à Windows 11, et sinon pourquoi. La note n'est plus plafonnée à 69 quand
  la mise à niveau est impossible ; le programme ESU n'est plus présenté comme payant (gratuit pour les particuliers)
- Bilan : quand la note est plafonnée, la raison est écrite sous le verdict
- Mises à jour : le journal signale une installation annulée, et une version installée plus ancienne que celle annoncée
  (WinRAR en français)
- Développement : `release.py` dépose lui-même les trois fichiers sur GitHub, en brouillon, si `gh` est installé

## 1.5.1

- Tableaux : chaque colonne suit la largeur de son contenu, sur toutes les pages. Les colonnes courtes (« Type »,
  « Taille ») restent étroites, la place en trop va aux textes longs, et la répartition suit la taille de la fenêtre
- Restes proposés après une désinstallation : bouton « Tout cocher », qui devient « Tout décocher »
- Mises à jour : un logiciel dont winget ne lit pas la version n'est plus coché d'office ni compté dans le bilan, et
  s'installe vraiment si on le coche (winget refusait, et le journal affichait à tort « déjà à jour »)

## 1.5.0

- Versions signées : la mise à jour en un clic vérifie une signature Ed25519 faite sur le PC de l'auteur, avec une clé
  absente de GitHub (`SECURITY.md`). GitHub Actions ne publie plus rien et n'a plus que le droit de lire le dépôt
- Désinstalleur : les applications au format du Store installées sans passer par lui (nouvel Outlook) sont listées
- Tableaux : la dernière colonne atteint toujours le bord droit, sur toutes les pages
- Démarrage : « Fichier absent » quand un élément lance un programme qui n'existe plus
- Documentation : README raccourci avec captures, `CHANGELOG.md`, `SECURITY.md`, `docs/developpement.md` ; tests
  rangés par fonction et non plus par version

## 1.4.0

- Nettoyage en trois étapes (choisir, analyser, nettoyer), sans mode simulation ; restes : services de Windows,
  signature des programmes et modules audio pris en compte ; Corbeille et historiques décochés par défaut ;
  confirmation avant les règles Clipchamp et Ableton Live

## 1.3.1

- Extensions : les modules internes des versions récentes de Firefox ne sont plus affichés comme « Hors store »

## 1.3.0

- Paramètres : « Ajouter à la barre des tâches » ; bilan : redémarrage direct dans le BIOS pour activer le démarrage
  sécurisé ; mises à jour : signale les applications Microsoft 365 Companion, abandonnées

## 1.2.1

- Règles communautaires du Bloc-notes, de l'Horloge et du stockage des sites : confirmation demandée avant tout
  nettoyage (notes non enregistrées, alarmes)

## 1.2.0

- Confidentialité : neuf réglages de plus (Bing, Edge, suggestions, voix) et alerte quand Windows réactive un
  réglage coupé ; désinstalleur : avis sur les applications du Store ; démarrage rapide modifiable depuis la page
  Démarrage

## 1.1.0

- Page Confidentialité (diagnostics facultatifs, publicité, recommandations, Recall, Copilot) avec retour exact à la
  valeur d'origine ; bilan : démarrage rapide (modifiable) et restauration à un instant donné (état, place occupée)

## 1.0.1

- Test des règles communautaires exécuté sur tous les PC (il était ignoré faute de fichier)

## 1.0.0

- **Première version stable** : nettoyage, Corbeille, démarrage, réparation de Windows et mise à jour en un clic
  essayés sur deux PC

## 0.17.0

- Fenêtre en plein écran au premier lancement, puis comme elle a été laissée ; bouton de mise à jour en haut à
  gauche ; boutons « Oui », « Non » et « Annuler » en français

## 0.16.6

- Redémarrage conseillé au moins une fois par semaine (source : NSA, 2023) ; SolidDocuments n'est plus proposé comme
  reste

## 0.16.5

- Test de mutation : score juste sous Windows (accents) ; mise à jour testée plus à fond (limites de taille, place
  libre, lancement réel)

## 0.16.4

- Test de mutation dans une copie temporaire : le projet n'est plus modifié pendant qu'il tourne

## 0.16.3

- Historique : espace libéré par outil et dans le temps ; réouverture plus robuste après une mise à jour

## 0.16.2

- La fenêtre ne s'élargit plus quand « Annuler » apparaît ; bouton « Mettre à jour vers la version… » ; mesure de la
  couverture des tests ; rapport anonymisé et règles spéciales testés

## 0.16.1

- Exceptions de sécurité (bandit) placées exactement sur la ligne concernée

## 0.16.0

- Mise à jour de l'exécutable en un clic : empreinte contrôlée, nouvelle version essayée avant l'échange, retour
  arrière en cas d'échec

## 0.15.0

- Barre d'activité commune à toutes les pages ; page Démarrage de nouveau utilisable après une erreur de lecture

## 0.14.0

- Avertissement au premier lancement ; annonce des nouvelles versions (GitHub, une fois par jour, désactivable)

## 0.13.3

- Tests isolés du PC : ils ne lisent ni ne suppriment jamais les vrais dossiers ou le vrai registre (échec vu sur
  GitHub Actions)

## 0.13.2

- L'exécutable demande les droits administrateur dès le double-clic (refus : mode limité) ; fermeture immédiate même
  pendant un bilan ; création de l'exe : message clair si l'ancien est encore ouvert

## 0.13.1

- Sans droits administrateur : plus de faux « TPM absente » ni « protection désactivée », bilan signalé comme
  partiel ; versions des bibliothèques lues dans l'exécutable

## 0.13.0

- Nouveau nom : SUpCleaner (SCleaner jusqu'à la 0.12, déjà pris par un autre logiciel) ; réglages, historique et
  sauvegardes repris au premier lancement

## 0.12.0

- Recherche commune à toutes les pages (Ctrl+F), pages sans choix à faire chargées seules (F5 pour relire), pilotes
  facultatifs dans le bilan, désinstalleur disparu géré, exécutable Windows, licence MIT, tests automatiques GitHub

## 0.11.4

- Tests indépendants des programmes ouverts sur le PC

## 0.11.3

- Relecture complète du code, un test par défaut corrigé : suppressions plus prudentes, sauvegardes écrites avant
  toute suppression, anonymisation des chemins avec espaces ; rapport : état des vérifications de sécurité, alertes
  des anciennes versions masquées

## 0.11.2

- Réparer Windows : erreur DISM 0x800F0915 expliquée, renvoi vers « Résoudre les problèmes à l'aide de Windows
  Update » ; journal DISM/SFC sans lignes coupées

## 0.11.1

- Restes : composants partagés (CEF, notifications), noms génériques et effets audio des fabricants exclus ; code
  dédoublonné (une seule page à chargement différé, une seule écriture JSON atomique)

## 0.11.0

- Bilan de santé : note sur 100, une trentaine de vérifications (sécurité, mises à jour, intégrité de Windows,
  stockage, performances, matériel) selon les verdicts de Windows et les critères de Microsoft ; bouton « Réparer
  Windows » (DISM puis SFC) ; affichage de la clé de récupération BitLocker

## 0.10.5

- Une seule icône dans la barre des tâches (identité SUpCleaner dans les raccourcis) ; détection et suppression des
  fichiers d'anciennes versions (`tools/stale.py`, `check.py --clean`)

## 0.10.4

- Contrôle des pièges du français (`tools/frcheck.py`) dans check.py ; dossier de données de SUpCleaner exclu des
  restes

## 0.10.3

- Mises à jour de Windows confiées à la page Windows Update

## 0.10.2

- Restes : jonctions (« Menu Démarrer », « Fichiers communs ») exclues ; winget : version x86 demandée pour les
  paquets 32 bits

## 0.10.1

- Onglet Windows Update (sécurité, .NET) dans les mises à jour des logiciels

## 0.10

- Recherche dans la page Nettoyage (sans tenir compte des accents)
- Restes de logiciels : tous les dossiers orphelins et raccourcis cassés, sans connaître le nom du logiciel
- Mises à jour des logiciels avec winget (choix, logiciels ignorés, journal)
- Pilotes : mises à jour de Windows Update, périphériques en erreur, inventaire et âge

## 0.9

- Mise en veille des programmes : démarrage, tâches, services et processus d'arrière-plan coupés, réveil exact
- Mode jeu : suspension des programmes cochés, mode d'alimentation performances, reprise garantie

## 0.8.1

- Chemins de plus de 260 caractères (Windows Update) ; explication de chaque élément matériel ; batterie via
  powercfg

## 0.8

- Points de restauration : liste, création (sans la limite de 24 h), suppression (le plus récent gardé)
- Effacement de l'espace libre (`cipher /w`, 3 passes), déconseillé et signalé sur SSD
- Matériel : processeur, mémoire, carte graphique, disques (SMART : usure, température), batterie
- Optimisation des disques : TRIM (SSD) ou défragmentation (HDD) via `Optimize-Volume`

## 0.7.1

- Nettoyage : étapes Analyser puis Nettoyer indiquées ; test de mutation séparé (`tools/mutation.py`)

## 0.7

- Carte en boîtes cliquables (treemap) synchronisée avec l'arborescence
- Doublons de dossiers entiers ; chemins complets et panneau de comparaison

## 0.6

- Analyse du disque : dossiers, types de fichiers, plus gros fichiers (Corbeille)
- Doublons : taille > 0, empreinte partielle puis complète, liens physiques, OneDrive, un exemplaire toujours gardé
- Sélection recommandée, détail réel et durée par règle dans le rapport

## 0.5

- Nom SCleaner, sécurité winapp2 (programmes ouverts, règles sensibles), restes d'un programme déjà désinstallé,
  analyse de code

## 0.4

- Restes : tâches planifiées, démarrage et associations de fichiers du programme
- Rapport de diagnostic global, journal `supcleaner.log`, logo, raccourci Bureau

## 0.3

- Démarrage : registre, dossiers, tâches planifiées, services (activer, désactiver, supprimer, restaurer)
- Extensions des navigateurs : inventaire et niveau d'accès estimé
- Désinstalleur : programmes, applications du Store, restes (Corbeille + sauvegarde .reg)

## 0.2

- Règles communautaires winapp2.ini (fichiers ; registre à venir)
- Rapport d'analyse anonymisé (bouton « Exporter le rapport »)

## 0.1

- Nettoyage Windows (temp, WER, dumps, cache shaders, Windows Update, corbeille, DNS...)
- Navigateurs : Chrome, Edge, Brave, Vivaldi, Opera, Firefox
- Applications tierces (Discord, Spotify, Steam, Teams, VS Code...) + règles perso
- Liste blanche de cookies (+ choix parmi les cookies existants)
- Suppression sécurisée 1/3/7 passes
- Interface sombre/claire
- Historique + graphique
- Mode simulation (remplacé par l'analyse en 1.4.0)
