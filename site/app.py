"""Site « Où installer un centre de données hyperscale ? »

L'utilisateur saisit un lieu. Le site géocode le lieu, lance en arrière-plan
les collecteurs des sources publiques puis l'agent IA, et renvoie la base de
données : fiche à l'écran, export JSON ou CSV du lieu, base complète en
SQLite ou en SQL.

Lancement :  python app.py   puis ouvrir http://127.0.0.1:5000
"""
import csv
import io
import json
import os
import sqlite3
import tempfile
import threading
import time
import uuid
from datetime import date

from flask import Flask, Response, abort, redirect, render_template, request, send_file, url_for

import agent_ia
import collecteurs
import db
from referentiel import referentiel

app = Flask(__name__)
app.register_blueprint(referentiel)
db.initialiser()


# --------------------------------------------------------------------------
# Collecte en arrière-plan
# --------------------------------------------------------------------------

def _collecter(lieu_id: int) -> None:
    lieu = db.lire("SELECT * FROM lieu WHERE id = ?", (lieu_id,))[0]
    try:
        db.journal(lieu_id, "Début de la collecte des sources publiques")
        passage = db.nouveau_passage(lieu_id)
        collecteurs.collecter_sources_officielles(lieu, passage)
        if agent_ia.disponible():
            db.journal(lieu_id, "Agent IA : recherche web en cours (quelques minutes)…")
            avant, debut, statut, message = db.nb_mesures(lieu_id), time.perf_counter(), "ok", None
            try:
                agent_ia.rechercher(lieu)
                agent_ia.compter_acceptabilite(lieu_id)
            except Exception as e:
                statut, message = "echec", str(e)[:300]
                db.journal(lieu_id, f"Agent IA : échec ({str(e)[:300]})", "erreur")
            db.enregistrer_execution(lieu_id, passage, "Agent IA", None,
                                     round((time.perf_counter() - debut) * 1000), statut,
                                     nb_mesures_ajoutees=db.nb_mesures(lieu_id) - avant, message=message)
        else:
            db.journal(lieu_id, "Agent IA non lancé : aucune clé ANTHROPIC_API_KEY. Les critères tirés du web "
                                "(puissance, délai, acceptabilité…) restent manquants.", "alerte")
        db.journal(lieu_id, "Collecte terminée", "ok")
    except Exception as e:
        db.journal(lieu_id, f"Collecte interrompue : {e}", "erreur")
    finally:
        db.ecrire("UPDATE lieu SET statut = 'collecte_terminee' WHERE id = ?", (lieu_id,))


def lancer(lieu_id: int) -> None:
    threading.Thread(target=_collecter, args=(lieu_id,), daemon=True).start()


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------

@app.get("/")
def accueil():
    lieux = db.lire("SELECT l.*, e.nb_renseignes, e.nb_a_verifier, e.nb_manquants, e.nb_criteres"
                    " FROM lieu l LEFT JOIN v_etat_collecte e ON e.lieu_id = l.id ORDER BY l.id DESC")
    return render_template("accueil.html", lieux=lieux, agent=agent_ia.disponible(), erreur=None, saisie="")


@app.post("/lieux")
def creer_lieu():
    texte = (request.form.get("lieu") or "").strip()
    if len(texte) < 2:
        return _accueil_erreur("Saisissez une adresse, une commune ou une zone d'activité.", texte)
    try:
        g = collecteurs.geocoder(texte)
    except Exception as e:
        return _accueil_erreur(f"Le service de géocodage ne répond pas ({e}). Réessayez dans un instant.", texte)
    if not g:
        return _accueil_erreur("Lieu introuvable. Essayez avec le nom de la commune ou une adresse plus précise.", texte)
    lid = db.ecrire(
        "INSERT INTO lieu (reference, libelle_saisi, commune_insee, commune, departement, region, latitude, longitude, rayon_km)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (uuid.uuid4().hex, texte, g["commune_insee"], g["commune"], g["departement"], g["region"],
         g["latitude"], g["longitude"], 5))
    db.ecrire("UPDATE lieu SET reference = ? WHERE id = ?", (f"{g['commune_insee']}-{lid}", lid))
    incertain = (g["score"] or 0) < 0.6       # mesuré : sous 0,6, l'IGN se trompe souvent de commune
    db.journal(lid, f"Lieu géocodé : {g['libelle']} ({g['latitude']:.5f}, {g['longitude']:.5f}), score {g['score']:.2f}"
               + (" — géocodage incertain, vérifiez la commune" if incertain else ""), "alerte" if incertain else "ok")
    lancer(lid)
    return redirect(url_for("fiche", lieu_id=lid))


def _accueil_erreur(message, saisie):
    lieux = db.lire("SELECT l.*, e.nb_renseignes, e.nb_a_verifier, e.nb_manquants, e.nb_criteres"
                    " FROM lieu l LEFT JOIN v_etat_collecte e ON e.lieu_id = l.id ORDER BY l.id DESC")
    return render_template("accueil.html", lieux=lieux, agent=agent_ia.disponible(), erreur=message, saisie=saisie), 400


@app.get("/lieux/<int:lieu_id>")
def fiche(lieu_id):
    d = db.export_lieu(lieu_id)
    if not d:
        abort(404)
    familles = {}
    for ligne in d["fiche"]:
        familles.setdefault(ligne["famille"], []).append(ligne)
    projets = {p["id"]: p for p in d["projets_voisins"]}
    return render_template("fiche.html", d=d, familles=familles, projets=projets, agent=agent_ia.disponible())


@app.post("/lieux/<int:lieu_id>/relancer")
def relancer(lieu_id):
    if not db.lire("SELECT id FROM lieu WHERE id = ? AND statut != 'en_collecte'", (lieu_id,)):
        return redirect(url_for("fiche", lieu_id=lieu_id))
    for table in ("mesure", "evenement_acceptabilite", "projet_voisin", "collecte"):
        db.ecrire(f"DELETE FROM {table} WHERE lieu_id = ?", (lieu_id,))
    db.ecrire("UPDATE lieu SET statut = 'en_collecte' WHERE id = ?", (lieu_id,))
    db.journal(lieu_id, "Nouvelle collecte demandée : anciennes données effacées")
    lancer(lieu_id)
    return redirect(url_for("fiche", lieu_id=lieu_id))


# --------------------------------------------------------------------------
# Ce que le site renvoie : la base de données
# --------------------------------------------------------------------------

@app.get("/api/lieux/<int:lieu_id>")
def api_lieu(lieu_id):
    d = db.export_lieu(lieu_id)
    if not d:
        abort(404)
    return Response(json.dumps(d, ensure_ascii=False, indent=2, default=str), mimetype="application/json")


@app.get("/lieux/<int:lieu_id>/export.json")
def export_json(lieu_id):
    d = db.export_lieu(lieu_id)
    if not d:
        abort(404)
    nom = f"lieu_{d['lieu']['reference']}.json"
    return Response(json.dumps(d, ensure_ascii=False, indent=2, default=str), mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename={nom}"})


@app.get("/lieux/<int:lieu_id>/export.csv")
def export_csv(lieu_id):
    d = db.export_lieu(lieu_id)
    if not d:
        abort(404)
    sortie = io.StringIO()
    colonnes = ["famille", "sous_famille", "sous_sous_famille", "taxon_code", "critere_code", "critere",
                "valeur", "unite", "valeur_texte", "source", "methode", "millesime", "collecte_le", "confiance",
                "etat", "nature", "discrimination", "preuve_url", "repere"]
    w = csv.DictWriter(sortie, fieldnames=colonnes, delimiter=";", extrasaction="ignore")
    w.writeheader()
    w.writerows(d["fiche"])
    nom = f"fiche_{d['lieu']['reference']}.csv"
    return Response("﻿" + sortie.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={nom}"})


@app.get("/base.sqlite")
def base_sqlite():
    # Copie cohérente de la base, même si une collecte écrit en même temps.
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
    tmp.close()
    source = sqlite3.connect(db.BASE)
    cible = sqlite3.connect(tmp.name)
    source.backup(cible)
    cible.close()
    source.close()
    return send_file(tmp.name, as_attachment=True, download_name=f"datacenters_{date.today().isoformat()}.sqlite")


@app.get("/base.sql")
def base_sql():
    return Response(db.dump_sql(), mimetype="application/sql",
                    headers={"Content-Disposition": f"attachment; filename=datacenters_{date.today().isoformat()}.sql"})


@app.template_filter("nombre")
def nombre(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        v = round(v, 2)
        if v == int(v):
            v = int(v)
    return f"{v:,}".replace(",", " ").replace(".", ",")


if __name__ == "__main__":
    # Les collectes interrompues par un arrêt du serveur sont marquées terminées pour pouvoir être relancées.
    db.ecrire("UPDATE lieu SET statut = 'collecte_terminee' WHERE statut = 'en_collecte'")
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
