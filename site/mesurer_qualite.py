"""Mesure la qualité de la base et les performances du site.

Ce que le script mesure :
  1. la qualité de chaque fiche (vue v_qualite_lieu) : complétude, confiance, traçabilité, exactitude ;
  2. la fiabilité et la rapidité de chaque collecteur (vue v_qualite_etape) ;
  3. le géocodage d'une liste fixe de saisies : part des demandes satisfaites et temps de réponse ;
  4. le temps de réponse de la base (requêtes sur les vues) et des pages du site.

Usage :
  .venv\\Scripts\\python.exe mesurer_qualite.py              mesure la base telle qu'elle est
  .venv\\Scripts\\python.exe mesurer_qualite.py --collecter  relance d'abord la collecte publique de chaque lieu

Le résultat est affiché et enregistré dans donnees/qualite_<date>.json.
"""
import json
import statistics
import sys
import time
from datetime import datetime

import collecteurs
import db

# Saisies d'essai pour le géocodage, avec la ou les communes attendues. Des lieux réels de formes
# variées (commune, adresse, quartier, zone d'activités), plus deux saisies qui ne désignent aucun
# lieu : on attend alors une réponse vide (None), pas un lieu au hasard.
SAISIES_GEOCODAGE = [
    ("Fos-sur-Mer", ["Fos-sur-Mer"]), ("Saint-Vulbas", ["Saint-Vulbas"]), ("Marcoussis", ["Marcoussis"]),
    ("Wissous", ["Wissous"]), ("Les Pennes-Mirabeau", ["Les Pennes-Mirabeau"]), ("Bouc-Bel-Air", ["Bouc-Bel-Air"]),
    ("12 rue de l'Industrie 59000 Lille", ["Lille"]), ("Lyon Gerland", ["Lyon 7e Arrondissement"]),
    ("zone industrielle de Dunkerque", ["Dunkerque"]), ("Paris La Défense", ["Puteaux", "Courbevoie", "La Garenne-Colombes"]),
    ("qsdfghjklm", None), ("", None),
]
SEUIL_SCORE = 0.6       # sous ce score de l'IGN, le site signale un géocodage incertain

VUES = ["v_fiche_lieu", "v_etat_collecte", "v_acceptabilite", "v_motifs_acceptabilite",
        "v_taxonomie", "v_qualite_lieu", "v_qualite_etape"]


def _chrono(fonction, repetitions: int) -> dict:
    """Temps médian et maximal d'une fonction, en millisecondes."""
    temps = []
    for _ in range(repetitions):
        debut = time.perf_counter()
        fonction()
        temps.append((time.perf_counter() - debut) * 1000)
    return {"mediane_ms": round(statistics.median(temps), 2), "max_ms": round(max(temps), 2),
            "repetitions": repetitions}


def relancer_collectes() -> None:
    """Relance la collecte publique de chaque lieu, sans effacer les données (nouveau passage)."""
    for lieu in db.lire("SELECT * FROM lieu ORDER BY id"):
        passage = db.nouveau_passage(lieu["id"])
        print(f"Collecte du lieu {lieu['id']} ({lieu['commune']}), passage {passage}…", flush=True)
        db.journal(lieu["id"], f"Collecte de mesure de la qualité (passage {passage})")
        collecteurs.collecter_sources_officielles(lieu, passage)


def mesurer_geocodage() -> dict:
    lignes = []
    for saisie, attendues in SAISIES_GEOCODAGE:
        debut = time.perf_counter()
        try:
            g = collecteurs.geocoder(saisie) if saisie else None
            erreur = None
        except Exception as e:
            g, erreur = None, str(e)[:120]
        duree = round((time.perf_counter() - debut) * 1000)
        commune = g["commune"] if g else None
        score = round(g["score"], 2) if g and g.get("score") is not None else None
        # Satisfaite = bonne commune trouvée, ou aucune réponse quand la saisie ne désigne rien.
        juste = (commune in attendues) if attendues else (g is None)
        lignes.append({"saisie": saisie, "attendu": attendues, "commune": commune, "score": score,
                       "satisfaite": juste, "signalee_incertaine": score is not None and score < SEUIL_SCORE,
                       "duree_ms": duree, "erreur": erreur})
    satisfaites = sum(1 for l in lignes if l["satisfaite"])
    fausses = [l for l in lignes if not l["satisfaite"]]
    return {"demandes": len(lignes), "satisfaites": satisfaites,
            "taux_pct": round(100 * satisfaites / len(lignes), 1),
            "fausses_signalees": sum(1 for l in fausses if l["signalee_incertaine"]), "fausses": len(fausses),
            "duree_mediane_ms": statistics.median(l["duree_ms"] for l in lignes), "detail": lignes}


def mesurer_base() -> dict:
    return {v: _chrono(lambda v=v: db.lire(f"SELECT * FROM {v}"), 20) for v in VUES}


def mesurer_pages() -> dict:
    import app                                   # importé ici : crée l'application Flask
    client = app.app.test_client()
    lieu = db.lire("SELECT MAX(id) AS id FROM lieu")[0]["id"] or 1
    pages = {"accueil /": "/", f"fiche /lieux/{lieu}": f"/lieux/{lieu}",
             f"export JSON /lieux/{lieu}/export.json": f"/lieux/{lieu}/export.json",
             f"export CSV /lieux/{lieu}/export.csv": f"/lieux/{lieu}/export.csv"}
    resultat = {}
    for nom, url in pages.items():
        assert client.get(url).status_code == 200, url
        resultat[nom] = _chrono(lambda url=url: client.get(url), 10)
    return resultat


def main() -> None:
    db.initialiser()
    if "--collecter" in sys.argv:
        relancer_collectes()
    rapport = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "qualite_lieux": db.lire("SELECT * FROM v_qualite_lieu ORDER BY lieu_id"),
        "qualite_etapes": db.lire("SELECT * FROM v_qualite_etape ORDER BY etape"),
        "geocodage": mesurer_geocodage(),
        "temps_base": mesurer_base(),
        "temps_pages": mesurer_pages(),
        "taille_base_ko": round(db.BASE.stat().st_size / 1024),
    }
    sortie = db.BASE.parent / f"qualite_{datetime.now():%Y-%m-%d}.json"
    sortie.write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in rapport.items() if k != "geocodage"} |
                     {"geocodage": {k: v for k, v in rapport["geocodage"].items() if k != "detail"}},
                     ensure_ascii=False, indent=1, default=str))
    print(f"\nRapport complet : {sortie}")


if __name__ == "__main__":
    main()
