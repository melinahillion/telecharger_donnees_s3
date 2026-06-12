# Télécharger un dossier S3 du SSPCloud avec Python et `uv`

Ce projet fournit un script Python autonome permettant de télécharger récursivement le contenu d’un dossier — appelé **préfixe** dans S3 — depuis un bucket S3/MinIO accessible sur le SSPCloud.

Le script est conçu pour être exécuté dans un service **VSCode Python du SSPCloud**. Les fichiers sont d’abord copiés dans le système de fichiers du service distant, puis regroupés dans une archive ZIP afin de pouvoir être téléchargés sur un ordinateur personnel.

## Sommaire

1. [Fonctionnalités](#fonctionnalités)
2. [Principe de fonctionnement](#principe-de-fonctionnement)
3. [Prérequis](#prérequis)
4. [Démarrage rapide](#démarrage-rapide)
5. [Comprendre une URI S3](#comprendre-une-uri-s3)
6. [Utiliser le script avec n’importe quel bucket](#utiliser-le-script-avec-nimporte-quel-bucket)
7. [Exclure des sous-dossiers](#exclure-des-sous-dossiers)
8. [Toutes les options disponibles](#toutes-les-options-disponibles)
9. [Rendre le script directement exécutable](#rendre-le-script-directement-exécutable)
10. [Fichiers produits](#fichiers-produits)
11. [Comportement détaillé](#comportement-détaillé)
12. [Espace disque nécessaire](#espace-disque-nécessaire)
13. [Codes de retour](#codes-de-retour)
14. [Résolution des problèmes](#résolution-des-problèmes)
15. [Sécurité et bonnes pratiques](#sécurité-et-bonnes-pratiques)
16. [Reproductibilité avec uv](#reproductibilité-avec-uv)
17. [Références](#références)

---

## Fonctionnalités

Le script :

- télécharge tous les fichiers situés sous un préfixe S3 ;
- conserve l’arborescence des sous-dossiers ;
- utilise l’endpoint et les identifiants S3 présents dans l’environnement SSPCloud ;
- fonctionne avec les identifiants temporaires injectés dans un service SSPCloud ;
- télécharge plusieurs fichiers en parallèle ;
- affiche une barre de progression globale ;
- permet d’exclure un ou plusieurs sous-dossiers ;
- écrase les fichiers locaux existants ;
- continue les autres téléchargements lorsqu’un fichier échoue ;
- utilise des fichiers temporaires `.part` pour éviter de laisser un fichier final incomplet ;
- vérifie la taille des fichiers téléchargés ;
- produit un journal texte détaillé ;
- produit un rapport JSON récapitulatif ;
- crée automatiquement une archive ZIP ;
- accepte les archives ZIP de grande taille grâce au format ZIP64 ;
- estime l’espace disque nécessaire avant le téléchargement.

---

## Principe de fonctionnement

Le téléchargement se déroule en deux étapes :

```text
Bucket S3 / MinIO
        |
        | téléchargement
        v
Service VSCode SSPCloud
./telechargements/mon_dossier/
        |
        | création d'une archive
        v
./telechargements/mon_dossier.zip
        |
        | téléchargement depuis l'explorateur VSCode
        v
Ordinateur personnel
```

Le mot « local » désigne donc d’abord le système de fichiers du service VSCode distant. Le script ne peut pas écrire directement sur le disque de l’ordinateur personnel depuis le SSPCloud.

---

## Prérequis

### Service SSPCloud

Il faut disposer :

- d’un compte SSPCloud ;
- d’un service VSCode Python en cours d’exécution ;
- d’un accès en lecture au bucket concerné ;
- d’identifiants MinIO/S3 valides injectés dans le service ;
- d’un espace disque suffisant dans le service ;
- de `uv` disponible dans le terminal.

Les services SSPCloud configurent normalement les identifiants d’accès MinIO dans des variables d’environnement. Le script ne demande pas de copier les clés dans le code.

### Fichiers du projet

Placez ces deux fichiers dans le même dossier :

```text
mon-projet/
├── README_telechargement_S3_SSPCloud.md
└── telecharger_dossier_s3_sspcloud_uv.py
```

### Vérifier que `uv` est disponible

Dans le terminal VSCode :

```bash
uv --version
```

Une version doit être affichée.

Le script déclare directement ses dépendances :

```python
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "boto3>=1.34,<2",
#     "tqdm>=4.66,<5",
# ]
# ///
```

Lors de la première exécution, `uv` crée un environnement isolé et installe automatiquement les dépendances nécessaires. Il n’est pas nécessaire de lancer `pip install`.

### Vérifier la présence de la configuration S3 sans afficher les secrets

Pour vérifier uniquement les noms des variables AWS disponibles :

```bash
env | grep '^AWS_' | cut -d= -f1 | sort
```

Ne lancez pas une commande qui afficherait la valeur de `AWS_SECRET_ACCESS_KEY` ou de `AWS_SESSION_TOKEN` dans un terminal partagé, une capture d’écran ou un journal.

---

## Démarrage rapide

### 1. Ouvrir le terminal

Dans VSCode, ouvrez :

```text
Terminal > New Terminal
```

Placez-vous dans le dossier contenant le script :

```bash
cd /chemin/vers/mon-projet
```

### 2. Afficher l’aide

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py --help
```

### 3. Lancer un téléchargement

Exemple générique :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://nom-du-bucket/chemin/du/dossier/" \
    --destination "./telechargements/mon_dossier"
```

Exemple configuré initialement dans le script :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py
```

La configuration par défaut est :

```text
Source      : s3://projet-production-ecrits-depp/production_ecrite_2024/
Destination : ./telechargements/production_ecrite_2024
Archive     : ./telechargements/production_ecrite_2024.zip
```

Pour une utilisation partagée, il est recommandé de fournir explicitement `--source` et `--destination` afin d’éviter toute ambiguïté.

### 4. Télécharger l’archive sur son ordinateur

À la fin du traitement :

1. ouvrez l’explorateur de fichiers de VSCode ;
2. trouvez le fichier `.zip` créé ;
3. utilisez le menu contextuel du fichier ;
4. choisissez l’action de téléchargement ;
5. enregistrez l’archive sur votre ordinateur.

Avant de supprimer le service SSPCloud, vérifiez que l’archive a bien été récupérée ou enregistrée dans un espace persistant.

---

## Comprendre une URI S3

Une source S3 suit cette forme :

```text
s3://nom-du-bucket/chemin/du/dossier/
```

Exemple :

```text
s3://projet-production-ecrits-depp/production_ecrite_2024/
```

Cette URI contient :

```text
Bucket  : projet-production-ecrits-depp
Préfixe : production_ecrite_2024/
```

Dans S3, les « dossiers » ne sont pas de véritables répertoires. Il s’agit de préfixes communs dans les clés des objets. Le script reproduit cette organisation sous forme de dossiers locaux.

### Télécharger tout un bucket

Pour télécharger tous les objets accessibles dans un bucket :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://nom-du-bucket/" \
    --destination "./telechargements/nom-du-bucket"
```

### Importance du slash final

Les deux formes sont acceptées :

```text
s3://mon-bucket/mon-dossier
s3://mon-bucket/mon-dossier/
```

Le script normalise automatiquement le préfixe avec un slash final pour éviter qu’un préfixe comme `mon-dossier` récupère également des objets commençant par `mon-dossier-bis`.

---

## Utiliser le script avec n’importe quel bucket

Le script peut être réutilisé sans modifier son code.

### Exemple simple

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/2026/" \
    --destination "./telechargements/donnees_2026"
```

### Changer le nombre de téléchargements parallèles

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/2026/" \
    --destination "./telechargements/donnees_2026" \
    --workers 12
```

La valeur par défaut est `8`.

Repères pratiques :

- `4` : prudent, adapté à un service modeste ;
- `8` : valeur par défaut équilibrée ;
- `12` à `16` : utile pour un grand nombre de petits fichiers ;
- une valeur très élevée peut surcharger le service ou le serveur S3.

### Choisir le chemin de l’archive ZIP

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/2026/" \
    --destination "./telechargements/donnees_2026" \
    --zip-path "./exports/donnees_2026.zip"
```

L’archive doit être située **à l’extérieur du dossier téléchargé**. Cela évite qu’elle soit incluse dans elle-même.

### Ne pas créer de ZIP

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/2026/" \
    --destination "./telechargements/donnees_2026" \
    --no-zip
```

Cette option réduit l’espace disque nécessaire, mais les fichiers devront être récupérés autrement depuis le service.

### Fournir manuellement l’endpoint

Normalement, le script utilise automatiquement `AWS_S3_ENDPOINT`.

Pour imposer un endpoint :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/" \
    --destination "./telechargements/donnees" \
    --endpoint "https://endpoint-s3.exemple.fr"
```

Le script accepte également un endpoint sans protocole et ajoute alors `https://`.

---

## Exclure des sous-dossiers

L’option `--exclude` peut être répétée.

Exemple :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/projet/" \
    --destination "./telechargements/projet" \
    --exclude "archives" \
    --exclude "donnees_temporaires/brutes" \
    --exclude "resultats/intermediaires"
```

Si la source est :

```text
s3://mon-bucket/projet/
```

alors :

```text
--exclude "archives"
```

exclut :

```text
s3://mon-bucket/projet/archives/
s3://mon-bucket/projet/archives/2024/fichier.csv
s3://mon-bucket/projet/archives/2025/fichier.csv
```

### Règles des exclusions

Les exclusions :

- sont relatives au préfixe fourni dans `--source` ;
- ne doivent pas commencer par `s3://` ;
- peuvent être écrites avec ou sans slash final ;
- excluent le chemin indiqué et tous ses descendants ;
- sont sensibles à la casse ;
- n’acceptent pas les motifs glob tels que `*`, `?` ou `**` ;
- n’acceptent pas le segment `..`.

Correct :

```bash
--exclude "archives/2024"
```

Incorrect :

```bash
--exclude "s3://mon-bucket/projet/archives/2024/"
--exclude "../autre-dossier"
--exclude "archives/**"
```

### Définir des exclusions par défaut dans le script

Au début du fichier Python :

```python
DEFAULT_EXCLUDES = [
    "archives",
    "donnees_temporaires/brutes",
]
```

Attention : lorsqu’au moins une option `--exclude` est fournie sur la ligne de commande, elle remplace la liste `DEFAULT_EXCLUDES` pour cette exécution.

---

## Toutes les options disponibles

Afficher l’aide :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py --help
```

| Option | Rôle | Valeur par défaut |
|---|---|---|
| `--source URI` | URI S3 du bucket ou du préfixe à télécharger | Valeur définie dans le script |
| `--destination CHEMIN` | Dossier local dans le service VSCode | `./telechargements/production_ecrite_2024` |
| `--endpoint URL` | Endpoint S3 explicite | Variable `AWS_S3_ENDPOINT` |
| `--exclude CHEMIN` | Sous-dossier relatif à ignorer ; répétable | Aucune exclusion |
| `--workers N` | Nombre de fichiers téléchargés en parallèle | `8` |
| `--zip-path CHEMIN` | Emplacement de l’archive ZIP | `<destination>.zip` |
| `--no-zip` | Désactive la création du ZIP | ZIP activé |
| `-h`, `--help` | Affiche l’aide | — |

### Exemple complet

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/projet/donnees/" \
    --destination "./telechargements/projet_donnees" \
    --exclude "archives" \
    --exclude "temp/brut" \
    --workers 12 \
    --zip-path "./exports/projet_donnees.zip"
```

---

## Rendre le script directement exécutable

La méthode la plus simple reste :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py
```

Il est également possible d’ajouter le droit d’exécution :

```bash
chmod +x telecharger_dossier_s3_sspcloud_uv.py
```

Puis de lancer :

```bash
./telecharger_dossier_s3_sspcloud_uv.py
```

`chmod +x` ajoute le droit d’exécuter le fichier comme une commande.

Cela fonctionne grâce à la première ligne du script :

```python
#!/usr/bin/env -S uv run --script
```

Le système utilise alors automatiquement `uv run --script` pour exécuter le fichier.

Les options restent disponibles :

```bash
./telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/" \
    --destination "./telechargements/donnees"
```

---

## Fichiers produits

Pour une destination :

```text
./telechargements/donnees_2026
```

le résultat ressemble à :

```text
telechargements/
├── donnees_2026/
│   ├── fichier_1.csv
│   ├── fichier_2.parquet
│   └── sous_dossier/
│       └── fichier_3.json
├── donnees_2026.zip
├── journal_telechargement_20260611_143000.log
└── rapport_telechargement_20260611_143000.json
```

### Dossier téléchargé

Il contient les fichiers S3 en conservant leur arborescence relative.

### Archive ZIP

Par défaut :

```text
<destination>.zip
```

Exemple :

```text
Destination : ./telechargements/donnees_2026
Archive     : ./telechargements/donnees_2026.zip
```

L’archive ne contient que les fichiers téléchargés avec succès.

### Journal `.log`

Le journal contient notamment :

- la source S3 ;
- la destination ;
- les exclusions ;
- chaque fichier téléchargé ;
- chaque fichier exclu ;
- le détail des erreurs ;
- le résultat de la création de l’archive.

### Rapport `.json`

Le rapport JSON contient notamment :

```json
{
  "source": "s3://mon-bucket/donnees/2026/",
  "destination": "/home/onyxia/work/telechargements/donnees_2026",
  "files_selected": 1250,
  "bytes_selected": 987654321,
  "files_downloaded": 1248,
  "files_failed": 2,
  "zip_requested": true,
  "zip_created": true
}
```

La section `failures` donne le détail des objets en échec.

---

## Comportement détaillé

### 1. Inventaire du préfixe

Le script liste toutes les pages de résultats renvoyées par S3. Il ne se limite donc pas à la première page.

Les objets dont la clé se termine par `/` sont considérés comme des marqueurs de dossier et ne sont pas téléchargés comme fichiers.

### 2. Application des exclusions

Les exclusions sont testées sur le chemin relatif à la source.

### 3. Estimation du volume

Le script additionne la taille déclarée de tous les objets retenus.

Il affiche :

- le nombre de fichiers retenus ;
- le nombre de fichiers exclus ;
- le volume total ;
- un avertissement lorsque l’espace libre semble insuffisant.

### 4. Téléchargement parallèle

Plusieurs fichiers sont téléchargés simultanément avec un pool de threads.

La barre de progression correspond au nombre total d’octets transférés.

### 5. Écriture atomique

Chaque objet est d’abord écrit dans un fichier temporaire :

```text
nom_du_fichier.ext.part
```

Après un téléchargement réussi et une vérification de taille, le fichier temporaire remplace le fichier final.

Cette méthode évite de présenter comme complet un fichier interrompu.

### 6. Écrasement des fichiers existants

Le script retélécharge tous les objets sélectionnés et écrase les fichiers locaux portant le même nom.

Il ne compare pas les dates, les ETag ou les sommes de contrôle. Ce n’est pas un outil de synchronisation incrémentale.

### 7. Gestion des erreurs

L’échec d’un fichier n’arrête pas les autres téléchargements.

Le script :

- retire le fichier temporaire incomplet ;
- écrit l’erreur dans le journal ;
- ajoute l’erreur au rapport JSON ;
- continue le traitement ;
- crée le ZIP avec les fichiers réussis.

### 8. Tentatives automatiques

Le client Boto3 est configuré avec plusieurs tentatives pour les erreurs transitoires de connexion ou de service.

### 9. Création du ZIP

La compression utilise un niveau rapide. Pour des formats déjà compressés comme ZIP, GZIP, Parquet, JPEG ou MP4, la taille de l’archive peut rester proche du volume d’origine.

---

## Espace disque nécessaire

### Sans archive ZIP

Prévoir au minimum :

```text
volume des fichiers téléchargés
```

### Avec archive ZIP

Prévoir prudemment jusqu’à :

```text
volume des fichiers téléchargés
+ volume de l’archive
```

Soit environ deux fois le volume S3 dans le cas défavorable.

Exemple :

```text
Volume S3        : 20 Gio
Dossier local    : environ 20 Gio
Archive ZIP      : jusqu'à environ 20 Gio
Espace conseillé : au moins 40 Gio, avec une marge supplémentaire
```

Le script affiche un avertissement si l’espace libre est inférieur à cette estimation, mais ne bloque pas automatiquement le traitement.

Pour réduire l’espace nécessaire :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/" \
    --destination "./telechargements/donnees" \
    --no-zip
```

---

## Codes de retour

Le script renvoie un code utilisable dans un terminal ou un traitement automatisé.

| Code | Signification |
|---:|---|
| `0` | Téléchargement terminé sans erreur, ou aucun fichier à télécharger |
| `1` | Erreur de configuration, d’authentification, d’accès S3 ou d’entrée |
| `2` | Traitement terminé, mais au moins un fichier ou le ZIP a échoué |
| `130` | Interruption manuelle, généralement avec `Ctrl+C` |

Afficher le code de la dernière commande :

```bash
echo $?
```

---

## Résolution des problèmes

### `uv: command not found`

Vérifiez :

```bash
uv --version
```

Si la commande n’existe pas, utilisez un service ou une image SSPCloud fournissant `uv`, ou installez `uv` selon la documentation officielle d’Astral.

### `Endpoint S3 introuvable`

Message possible :

```text
Endpoint S3 introuvable. La variable AWS_S3_ENDPOINT n'est pas définie.
```

Solutions :

1. vérifier que le service a été lancé avec une configuration MinIO valide ;
2. recréer un service SSPCloud récent ;
3. fournir explicitement l’endpoint :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --endpoint "https://endpoint-s3.exemple.fr" \
    --source "s3://mon-bucket/donnees/" \
    --destination "./telechargements/donnees"
```

### Aucun identifiant S3 trouvé

Message possible :

```text
aucun identifiant S3 n'a été trouvé dans l'environnement
```

Le service ne contient pas les variables d’authentification attendues, ou celles-ci ne sont plus valides.

Ne placez pas les secrets directement dans le script. Relancez plutôt un service avec des accès MinIO valides ou utilisez le mécanisme de secrets prévu sur la plateforme.

### `ExpiredToken`, `InvalidToken` ou jeton expiré

Les accès interactifs SSPCloud reposent généralement sur un jeton temporaire. Un service ancien peut conserver un jeton expiré.

Solutions possibles :

- ouvrir un nouveau service SSPCloud ;
- renouveler les identifiants du service courant selon la procédure SSPCloud ;
- utiliser un compte de service pour un besoin durable et autorisé.

### `AccessDenied`

Le compte utilisé n’a pas les droits nécessaires.

Le script a besoin au minimum de pouvoir :

- lister les objets sous le préfixe demandé ;
- lire les objets correspondants.

Vérifiez :

- le nom du bucket ;
- le préfixe ;
- les droits du compte ;
- la politique du bucket ;
- la présence éventuelle des données dans un espace partagé autorisé.

### `NoSuchBucket`

Le nom du bucket est incorrect ou le bucket n’existe pas.

Vérifiez l’URI :

```text
s3://nom-exact-du-bucket/chemin/
```

Le nom du bucket est la partie immédiatement après `s3://`.

### Aucun fichier à télécharger

Causes possibles :

- préfixe incorrect ;
- dossier vide ;
- tous les fichiers ont été exclus ;
- droits de lecture insuffisants ;
- différence de majuscules/minuscules.

Essayez avec un préfixe plus haut :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/" \
    --destination "./telechargements/test_bucket"
```

Attention : cette commande peut sélectionner tout le bucket.

### Espace disque insuffisant

Symptômes possibles :

```text
No space left on device
```

Solutions :

- supprimer les fichiers inutiles du service ;
- utiliser un volume de stockage plus grand ;
- désactiver le ZIP avec `--no-zip` ;
- télécharger un préfixe plus restreint ;
- procéder en plusieurs lots ;
- supprimer une archive précédente avant de relancer.

### Échec de création du ZIP

Vérifiez :

- l’espace disque ;
- les droits d’écriture ;
- que `--zip-path` ne se trouve pas dans le dossier téléchargé ;
- que le chemin parent existe ou peut être créé.

Exemple valide :

```text
Destination : ./telechargements/donnees
ZIP         : ./exports/donnees.zip
```

Exemple invalide :

```text
Destination : ./telechargements/donnees
ZIP         : ./telechargements/donnees/archive.zip
```

### Certains fichiers ont échoué

Le programme termine avec le code `2`.

Consultez :

```text
journal_telechargement_*.log
rapport_telechargement_*.json
```

Après avoir corrigé la cause, relancez la même commande. Les fichiers déjà présents seront retéléchargés et écrasés.

### Connexion lente ou instable

Réduisez le parallélisme :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/donnees/" \
    --destination "./telechargements/donnees" \
    --workers 4
```

### Interrompre proprement

Utilisez :

```text
Ctrl+C
```

Les fichiers complètement téléchargés restent présents. Un éventuel fichier `.part` peut être supprimé manuellement avant une nouvelle exécution.

---

## Sécurité et bonnes pratiques

### Ne jamais écrire les secrets dans le script

Ne remplacez pas la configuration par :

```python
AWS_ACCESS_KEY_ID = "..."
AWS_SECRET_ACCESS_KEY = "..."
AWS_SESSION_TOKEN = "..."
```

Le script s’appuie sur la chaîne d’identification de Boto3 et les variables d’environnement injectées dans le service.

### Ne pas publier les journaux sans vérification

Le journal ne doit normalement pas contenir les secrets, mais il contient :

- les noms des buckets ;
- les clés S3 ;
- les chemins locaux ;
- les messages d’erreur.

Vérifiez son contenu avant de le partager.

### Ne pas afficher les valeurs des variables sensibles

Évitez :

```bash
env
echo "$AWS_SECRET_ACCESS_KEY"
echo "$AWS_SESSION_TOKEN"
```

Préférez l’affichage des noms seulement :

```bash
env | grep '^AWS_' | cut -d= -f1 | sort
```

### Respecter les règles du SSPCloud

N’utilisez le script que pour des buckets et données auxquels vous êtes autorisé à accéder. La documentation SSPCloud précise également les catégories de données pouvant être stockées sur la plateforme.

### Utiliser un compte de service seulement lorsque nécessaire

Pour une exécution interactive ponctuelle, les identifiants temporaires sont adaptés.

Pour un traitement durable, périodique ou automatisé, un compte de service peut être plus approprié, avec une politique limitée au strict nécessaire.

---

## Reproductibilité avec uv

### Dépendances inline

Les dépendances sont déclarées dans le fichier. `uv run` crée automatiquement un environnement isolé pour ce script.

Commande normale :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py --help
```

### Créer un fichier de verrouillage

Pour figer précisément les versions résolues :

```bash
uv lock --script telecharger_dossier_s3_sspcloud_uv.py
```

Cette commande crée un fichier adjacent, généralement :

```text
telecharger_dossier_s3_sspcloud_uv.py.lock
```

Conservez ensemble :

```text
telecharger_dossier_s3_sspcloud_uv.py
telecharger_dossier_s3_sspcloud_uv.py.lock
README_telechargement_S3_SSPCloud.md
```

### Première exécution

Lors de la première exécution, `uv` peut avoir besoin d’accéder à un index de paquets pour récupérer `boto3`, `botocore`, `tqdm` et leurs dépendances. Les exécutions suivantes peuvent réutiliser le cache de `uv`.

---

## Modifier les valeurs par défaut

Les valeurs sont définies au début du script :

```python
DEFAULT_SOURCE_S3_URI = (
    "s3://projet-production-ecrits-depp/production_ecrite_2024/"
)

DEFAULT_DESTINATION = Path("./telechargements/production_ecrite_2024")

DEFAULT_EXCLUDES: list[str] = []

DEFAULT_MAX_WORKERS = 8
DEFAULT_CREATE_ZIP = True
```

Il est possible de les modifier, mais les options de ligne de commande sont préférables pour conserver un script générique et réutilisable.

Exemple :

```bash
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://autre-bucket/autre-prefixe/" \
    --destination "./telechargements/autre-prefixe"
```

---

## Exemple de procédure complète

```bash
# 1. Vérifier uv
uv --version

# 2. Se placer dans le dossier du script
cd /chemin/vers/mon-projet

# 3. Vérifier uniquement les noms des variables AWS
env | grep '^AWS_' | cut -d= -f1 | sort

# 4. Afficher l'aide
uv run telecharger_dossier_s3_sspcloud_uv.py --help

# 5. Lancer le téléchargement
uv run telecharger_dossier_s3_sspcloud_uv.py \
    --source "s3://mon-bucket/mon-prefixe/" \
    --destination "./telechargements/mon-prefixe" \
    --exclude "archives" \
    --workers 8

# 6. Contrôler le code de retour
echo $?

# 7. Examiner les résultats
ls -lh ./telechargements
```

À la fin, récupérez le fichier ZIP depuis l’explorateur de fichiers VSCode.

---

## Références

- Documentation SSPCloud — stockage de données et MinIO :  
  https://docs.sspcloud.fr/content/storage.html

- Documentation uv — exécution de scripts, dépendances inline et shebang :  
  https://docs.astral.sh/uv/guides/scripts/

- Documentation Boto3 — téléchargement d’un objet S3 :  
  https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3/client/download_file.html

- Documentation Boto3 — pagination de `ListObjectsV2` :  
  https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3/paginator/ListObjectsV2.html
