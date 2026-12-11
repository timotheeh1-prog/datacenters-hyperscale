# Site « Où installer un centre de données hyperscale ? »

L'utilisateur saisit un lieu. Le site :

1. géocode le lieu (Géoplateforme IGN) ;
2. interroge 12 sources publiques (voir plus bas) et range chaque valeur dans la base, avec sa source, la requête d'origine, l'année de la donnée et un indice de confiance ;
3. lance un agent IA (Claude + recherche web) pour les critères qu'aucune API ne donne : puissance disponible, délai de raccordement, coût, sécheresse, emploi, et toute l'acceptabilité (projets voisins, recours, avis, délibérations, presse) ;
4. renvoie la base de données.

Le site ne rend aucun verdict : c'est l'humain qui juge.

## Lancer le site

Depuis la fiche de toute commune, ouvrir **Graphe de connaissances**, choisir un critère et suivre le lien vers la preuve disponible. L’export **JSON-LD** contient les mesures retenues et les 29 critères classés. Le [schéma général](../schemas/connaissances.md) explique le modèle indépendamment de la commune.

L’entrée **Réglementation** réunit quatre échelles pour étudier un projet en France. Chaque rubrique donne une question d’applicabilité, un point à vérifier et une référence officielle. Depuis une fiche, la rubrique locale permet de retrouver les critères d’urbanisme et de cadre local déjà enregistrés.

Le plus simple : copier `cle_api.exemple.txt` en `cle_api.txt`, y coller sa propre clé API Anthropic (facultatif), puis double-cliquer sur `lancer.bat`. Ne partagez jamais `cle_api.txt` : le fichier `.gitignore` l'exclut du dépôt GitHub, chacun garde sa clé chez lui.

Ou, depuis ce dossier (`ProjetDataCenter_BDD/site`), dans PowerShell :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ANTHROPIC_API_KEY = "votre-clé"      # facultatif : sans clé, seul l'agent IA est désactivé
.\.venv\Scripts\python.exe app.py
```

Puis ouvrir http://127.0.0.1:5000.

## Ce que le site renvoie

| Adresse | Contenu |
|---|---|
| `/lieux/<id>` | La fiche du lieu : 29 critères, journal de collecte, projets et événements d'acceptabilité |
| `/lieux/<id>/export.json` | Tout le lieu en JSON (fiche, toutes les mesures, projets, événements, collectes, qualité, exécutions, journal) |
| `/lieux/<id>/export.csv` | La fiche en CSV (séparateur `;`, s'ouvre dans Excel), avec la taxonomie de chaque critère |
| `/api/lieux/<id>` | Le même JSON, affiché directement (pour un autre programme) |
| `/base.sqlite` | La base complète, tous lieux confondus |
| `/base.sql` | La même base en script SQL |

La base est le fichier `donnees/datacenters.sqlite`. Elle est créée au premier lancement à partir de `../schema_datacenter.sql` (sans l'exemple fictif). Quand le schéma change (`VERSION_SCHEMA` dans `db.py`), le site reconstruit la base au nouveau format et recopie les données ; l'ancienne reste à côté (`datacenters.v<n>.sqlite`). Pour repartir de zéro, supprimer ce fichier.

## Mesurer la qualité de la base

Chaque collecteur trace son exécution (durée, requêtes envoyées et satisfaites, cache, statut) dans la table `execution_collecteur`. Pour calculer les indicateurs de qualité :

```powershell
.\.venv\Scripts\python.exe mesurer_qualite.py              # mesure la base telle qu'elle est
.\.venv\Scripts\python.exe mesurer_qualite.py --collecter  # relance d'abord la collecte publique de chaque lieu
```

Le rapport est enregistré dans `donnees/qualite_<date>.json`. Pour mettre à jour les tableaux du dossier HTML (depuis `ProjetDataCenter_BDD`) : `.\site\.venv\Scripts\python.exe outils\generer_dossier.py`.

## Les sources interrogées

| Critère | Source | Remarque |
|---|---|---|
| E1 poste 225/400 kV | OpenStreetMap (Overpass) | RTE ne publie pas les coordonnées des postes en open data ; Overpass est souvent saturé, l'agent IA prend alors le relais |
| E5 carbone | RTE éCO2mix (ODRE) | Moyenne nationale ; les données définitives ont quelques mois de retard |
| C1, C2, T3 | PeeringDB | France et pays voisins ; gardé 24 h en cache (PeeringDB limite les appels anonymes) |
| C4 câbles | TeleGeography | |
| C5 latence | geo.api.gouv.fr (populations INSEE) | Ville de plus de 200 000 habitants la plus proche, 1 ms ≈ 100 km de fibre |
| F1 friches | Cartofriches (Cerema) | À l'échelle de la commune |
| F2 prix | DVF (Cerema) | Terrains à bâtir ou artificialisés, 5 ans |
| F3 urbanisme | Géoportail de l'urbanisme | Règle simple sur le code de zone : à confirmer dans le règlement |
| F4, F5, F6 risques | Géorisques | |
| F7 refroidissement | Open-Meteo (réanalyse ERA5) | Heures sous 18 °C sur 12 mois |
| T1 chaleur | France Chaleur Urbaine | L'API ne donne la distance qu'à courte portée |
| T2 Seveso | Géorisques (ICPE) | Rayon de 2 km |
| Le reste | Agent IA | Valeurs extraites du web, avec lien et citation |

## Sans clé API : recherche web faite dans une session Claude

Claude Code, couvert par l'abonnement Claude, peut faire la recherche web à la place de l'agent. Il écrit un fichier JSON au format de l'outil `enregistrer_collecte`, gardé dans `recherches/`, puis l'importe :

```powershell
.\.venv\Scripts\python.exe importer_recherche.py 2 recherches\fos-sur-mer_2026-11-19.json
```

L'import passe par le même code que l'agent : mêmes contrôles et même calcul de confiance. « Relancer la collecte » efface ces données : il faut ensuite refaire l'import.

## L'agent IA

`agent_ia.py` appelle le modèle `claude-opus-5-5` avec les outils de recherche et de lecture web d'Anthropic. Le modèle doit finir en appelant l'outil `enregistrer_collecte`, dont le schéma est strict : critères, sources, statuts et motifs sont limités aux listes de la base. Le code, pas le modèle, calcule la confiance. Les comptages T5 à T8 sont faits par la base à partir des événements trouvés.

En cas de refus du modèle, l'API relance automatiquement la demande sur un autre modèle (paramètre `fallbacks="default"`). Le coût d'une collecte avec l'agent n'a pas encore été mesuré : il comprend les jetons du modèle et jusqu'à 30 recherches web (10 $ les 1 000 recherches). Vérifiez-le sur la console Anthropic après le premier essai.
