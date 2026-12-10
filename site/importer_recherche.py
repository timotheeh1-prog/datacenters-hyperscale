"""Importe dans la base une recherche web faite à la main (ou par Claude dans une session).

Le fichier JSON a exactement la forme de l'outil `enregistrer_collecte` de l'agent IA :
{"mesures": [...], "projets_voisins": [...], "evenements": [...]}
Les données passent par le même code que l'agent : mêmes contrôles, même calcul de confiance,
puis comptage de T5 à T8.

Usage :  .venv\\Scripts\\python.exe importer_recherche.py <lieu_id> <fichier.json>
"""
import json
import sys
import time
from datetime import date

import agent_ia
import collecteurs
import db


def importer(lieu_id: int, chemin: str) -> None:
    if not db.lire("SELECT id FROM lieu WHERE id = ?", (lieu_id,)):
        sys.exit(f"Lieu {lieu_id} introuvable")
    with open(chemin, encoding="utf-8") as f:
        donnees = json.load(f)
    codes = {c["code"] for c in db.lire("SELECT code FROM critere")} - set(agent_ia.CRITERES_COMPTES)
    avant, debut = db.nb_mesures(lieu_id), time.perf_counter()
    collecteurs._remettre_compteurs()          # le géocodage des projets voisins fait des requêtes
    # Une nouvelle recherche remplace la précédente pour l'acceptabilité.
    db.ecrire("DELETE FROM evenement_acceptabilite WHERE lieu_id = ?", (lieu_id,))
    db.ecrire("DELETE FROM projet_voisin WHERE lieu_id = ?", (lieu_id,))
    db.journal(lieu_id, "Import d'une recherche web faite dans une session Claude")
    agent_ia._ranger(lieu_id, date.today().year, donnees, codes)
    agent_ia.compter_acceptabilite(lieu_id)
    s = collecteurs.STATS
    db.enregistrer_execution(lieu_id, db.passage_courant(lieu_id), "Import de recherche web", None,
                             round((time.perf_counter() - debut) * 1000), "ok", s["tentatives"],
                             s["requetes"], s["cache"], db.nb_mesures(lieu_id) - avant, chemin)
    print(db.lire("SELECT * FROM v_etat_collecte WHERE lieu_id = ?", (lieu_id,))[0])


if __name__ == "__main__":
    importer(int(sys.argv[1]), sys.argv[2])
