"""Consultation des critères, des preuves et des textes utiles à une étude de site."""
import json
from pathlib import Path

from flask import Blueprint, Response, abort, render_template, request

import db


referentiel = Blueprint("referentiel", __name__)
REGLES = json.loads(Path(__file__).with_name("reglementation.json").read_text(encoding="utf-8"))


def charger_fiche(lieu_id):
    lieux = db.lire("SELECT id, commune, libelle_saisi FROM lieu WHERE id = ?", (lieu_id,))
    if not lieux:
        abort(404)
    mesures = db.lire("SELECT * FROM v_fiche_lieu WHERE lieu_id = ? ORDER BY ordre_famille, ordre", (lieu_id,))
    return lieux[0], mesures


@referentiel.get("/reglementation")
@referentiel.get("/lieux/<int:lieu_id>/reglementation")
def reglementation(lieu_id=None):
    lieu = None
    criteres = db.lire("SELECT code AS critere_code, libelle AS critere FROM critere")
    if lieu_id is not None:
        lieu, criteres = charger_fiche(lieu_id)
    return render_template("reglementation.html", regles=REGLES, lieu=lieu,
                           criteres={c["critere_code"]: c for c in criteres})


@referentiel.get("/lieux/<int:lieu_id>/graphe")
def graphe(lieu_id):
    lieu, criteres = charger_fiche(lieu_id)
    code = request.args.get("critere")
    if code is None:
        choix = next((c for c in criteres if c["etat"] != "manquant"), next(iter(criteres), None))
    else:
        choix = next((c for c in criteres if c["critere_code"] == code), None)
        if choix is None:
            abort(404)
    return render_template("graphe.html", lieu=lieu, criteres=criteres, choix=choix)


@referentiel.get("/api/lieux/<int:lieu_id>/graphe.jsonld")
def graphe_jsonld(lieu_id):
    lieu, criteres = charger_fiche(lieu_id)
    site = {"@id": "#site", "@type": "schema:Place", "schema:name": lieu["libelle_saisi"],
            "schema:additionalProperty": []}
    noeuds = {site["@id"]: site}
    for c in criteres:
        codes = c["taxon_code"].split(".")
        parent = None
        for niveau, nom in enumerate((c["famille"], c["sous_famille"], c["sous_sous_famille"]), 1):
            ident = "#taxon-" + ".".join(codes[:niveau])
            taxon = {"@id": ident, "@type": "skos:Concept", "skos:prefLabel": nom}
            if parent:
                taxon["skos:broader"] = {"@id": parent}
            noeuds[ident] = taxon
            parent = ident
        critere = "#critere-" + c["critere_code"]
        noeuds[critere] = {"@id": critere, "@type": "skos:Concept", "skos:prefLabel": c["critere"],
                           "skos:broader": {"@id": parent}}
        if c["etat"] == "manquant":
            continue
        ident = "#mesure-" + c["critere_code"]
        mesure = {"@id": ident, "@type": "schema:PropertyValue",
                  "schema:propertyID": {"@id": critere}, "schema:unitText": c["unite"]}
        for cle, champ in (("schema:value", "valeur"), ("schema:description", "valeur_texte"),
                           ("dct:date", "millesime")):
            if c[champ] is not None:
                mesure[cle] = c[champ]
        if c["source"]:
            source = {"@type": "prov:Entity", "schema:name": c["source"]}
            if c["preuve_url"] and c["preuve_url"].startswith(("https://", "http://")):
                source["@id"] = c["preuve_url"]
            mesure["prov:wasDerivedFrom"] = source
        noeuds[ident] = mesure
        site["schema:additionalProperty"].append({"@id": ident})
    contexte = {"schema": "https://schema.org/", "skos": "http://www.w3.org/2004/02/skos/core#",
                "prov": "http://www.w3.org/ns/prov#", "dct": "http://purl.org/dc/terms/"}
    return Response(json.dumps({"@context": contexte, "@graph": list(noeuds.values())},
                               ensure_ascii=False, indent=2), mimetype="application/ld+json")
