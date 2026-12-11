# Graphe de connaissances d’un site

```mermaid
flowchart LR
    S["Site étudié"] -->|possède| M["Mesure"]
    M -->|renseigne| C["Critère"]
    M -->|provient de| P["Source et preuve disponible"]
    C -->|appartient à| T["Catégorie"]
    T -->|est rattachée à| B["Sous-famille"]
    B -->|appartient à| F["Famille"]
    C -->|peut recouper| C2["Autre critère"]
```

Le lieu et les valeurs changent d’une étude à l’autre. La liste de critères, leur classement et leurs relations sont communs. Dans l’application, ouvrir la fiche d’un lieu puis **Graphe de connaissances** pour parcourir ses mesures. Le lien **JSON-LD** donne accès aux mesures retenues, à leur provenance et au classement des critères.
