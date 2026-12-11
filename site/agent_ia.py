"""Agent IA : recherche sur le web ce que les API publiques ne donnent pas.

Il utilise Claude avec la recherche web d'Anthropic. Claude cherche, lit les
pages, puis appelle l'outil `enregistrer_collecte` avec des valeurs, des liens
et de courtes citations. Le code vérifie et range ces données dans la base ;
c'est lui, pas le modèle, qui calcule l'indice de confiance.
"""
import json
import os
from datetime import date


import collecteurs
import db

MODELE = "claude-opus-5-5"

# Critères que l'agent doit chercher en priorité (non couverts par une API publique).
CRITERES_WEB = ["E2_puissance", "E3_delai", "E4_cout", "C3_fibre", "F8_stress_hydrique",
                "T4_main_oeuvre", "T9_position_elus", "T10_regle_locale", "T11_tonalite_presse"]
# Comptés par la base à partir des projets et événements, jamais saisis par l'agent.
CRITERES_COMPTES = ["T5_projets_contestes", "T6_projets_bloques", "T7_recours", "T8_avis_defavorables"]

SOURCES_AGENT = ["rte_etude", "capareseau", "cre", "arcep", "insee", "propluvia", "bnpe", "collectivites",
                 "gpu", "presse", "projets_env", "autorite_env", "enquete_pub", "justice_admin",
                 "petitions", "ipr", "datacentermap", "fcu", "odre", "estimation_ia"]
STATUTS = ["annonce", "en_instruction", "autorise", "en_service", "refuse", "abandonne", "annule_justice", "inconnu"]
TYPES_EVT = ["recours_contentieux", "decision_justice", "avis_enquete_publique", "avis_autorite_env", "deliberation",
             "prise_position_elu", "petition", "manifestation", "article_presse", "refus_permis", "abandon_projet",
             "regle_locale"]
ACTEURS = ["riverains", "association", "elus", "etat", "porteur", "presse", "juge"]
POSITIONS = ["opposition", "reserve", "soutien", "neutre"]
MOTIFS = ["eau", "electricite", "artificialisation", "bruit", "paysage", "risque", "emploi", "chaleur",
          "fiscalite", "concertation"]


def _nullable(t):
    return {"type": [t, "null"]}


def _outil(criteres: list[str]) -> dict:
    return {
        "name": "enregistrer_collecte",
        "description": ("Enregistre dans la base tout ce que tu as trouvé sur le web pour ce lieu. "
                        "Appelle-le une seule fois, à la fin de tes recherches."),
        "strict": True,
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["mesures", "projets_voisins", "evenements"],
            "properties": {
                "mesures": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["critere_code", "valeur", "valeur_texte", "source_code", "url", "millesime",
                                 "extrait", "est_estimation"],
                    "properties": {
                        "critere_code": {"type": "string", "enum": criteres},
                        "valeur": _nullable("number"),
                        "valeur_texte": {"type": "string"},
                        "source_code": {"type": "string", "enum": SOURCES_AGENT},
                        "url": {"type": "string"},
                        "millesime": _nullable("integer"),
                        "extrait": {"type": "string"},
                        "est_estimation": {"type": "boolean"},
                    }}},
                "projets_voisins": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["reference", "nom", "porteur", "commune", "latitude", "longitude", "distance_km",
                                 "puissance_mw", "surface_ha", "statut", "annee_annonce", "source_code", "url"],
                    "properties": {
                        "reference": {"type": "string"},
                        "nom": {"type": "string"},
                        "porteur": _nullable("string"),
                        "commune": _nullable("string"),
                        "latitude": _nullable("number"),
                        "longitude": _nullable("number"),
                        "distance_km": _nullable("number"),
                        "puissance_mw": _nullable("number"),
                        "surface_ha": _nullable("number"),
                        "statut": {"type": "string", "enum": STATUTS},
                        "annee_annonce": _nullable("integer"),
                        "source_code": {"type": "string", "enum": SOURCES_AGENT},
                        "url": {"type": "string"},
                    }}},
                "evenements": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["projet_reference", "type_evenement", "date_evenement", "acteur_type", "acteur_nom",
                                 "position", "resume", "extrait", "url", "source_code", "motifs"],
                    "properties": {
                        "projet_reference": _nullable("string"),
                        "type_evenement": {"type": "string", "enum": TYPES_EVT},
                        "date_evenement": _nullable("string"),
                        "acteur_type": {"type": "string", "enum": ACTEURS},
                        "acteur_nom": _nullable("string"),
                        "position": {"type": "string", "enum": POSITIONS},
                        "resume": {"type": "string"},
                        "extrait": {"type": "string"},
                        "url": {"type": "string"},
                        "source_code": {"type": "string", "enum": SOURCES_AGENT},
                        "motifs": {"type": "array", "items": {"type": "string", "enum": MOTIFS}},
                    }}},
            },
        },
    }


SYSTEME = """Tu es l'agent de collecte d'un outil d'aide à l'implantation de centres de données hyperscale en France.
Ton rôle est de rassembler des faits sourcés. Tu ne donnes aucun avis sur le site : un humain décidera.

Règles :
- Chaque valeur, projet ou événement doit venir d'une page que tu as réellement trouvée ; recopie son URL exacte.
- Si tu ne trouves rien de fiable pour un critère, mets valeur à null et explique dans valeur_texte ce que tu as cherché. N'invente jamais un chiffre.
- Une estimation sans source directe est permise seulement si elle est utile ; mets alors est_estimation à true et source_code à estimation_ia.
- Respecte strictement l'unité de chaque critère (convertis si besoin : GW en MW, m² en ha...).
- extrait : une courte citation de la page, 25 mots au plus, recopiée telle quelle.
- millesime : l'année à laquelle la donnée se rapporte.
- Pour l'acceptabilité : liste les projets de centres de données dans un rayon de 50 km sur les 5 dernières années, puis les événements datés qui les concernent (recours, avis de la MRAe, enquête publique, délibération, pétition, manifestation, article, refus, abandon) et les règles locales (moratoire, PLUi). Un événement sans projet précis a projet_reference à null.
- Pour chaque projet voisin, donne latitude et longitude si la source indique l'adresse du site ; sinon mets-les à null (le code calculera la distance à partir de la commune).
- Termine toujours en appelant l'outil enregistrer_collecte, une seule fois, avec tout ce que tu as trouvé."""


def _consigne(lieu: dict, criteres: list[dict], deja: list[dict]) -> str:
    lignes_crit = "\n".join(f"- {c['code']} : {c['indicateur']} (unité : {c['unite']}, maille : {c['maille']})"
                            for c in criteres)
    lignes_deja = "\n".join(f"- {d['critere_code']} = {d['valeur']} {d['unite']} ({d['valeur_texte']})"
                            for d in deja if d["valeur"] is not None) or "- (rien)"
    return f"""Lieu étudié : {lieu['libelle_saisi']}
Commune : {lieu['commune']} (INSEE {lieu['commune_insee']}), {lieu['departement']}, {lieu['region']}
Coordonnées : {lieu['latitude']}, {lieu['longitude']}
Date du jour : {date.today().isoformat()}

Critères à rechercher sur le web :
{lignes_crit}

Pour T9_position_elus : -1 hostile, 0 neutre ou inconnue, 1 favorable (commune et intercommunalité, aux data centers).
Pour T10_regle_locale : 1 s'il existe un moratoire ou une règle du SCoT/PLUi qui limite les data centers, sinon 0.
Pour T11_tonalite_presse : part en % des articles de presse locale des 12 derniers mois sur les data centers de la zone qui sont négatifs.
Pour E2_puissance : puissance électrique disponible pour un consommateur dans la zone (annonces RTE, zones d'accélération, S3REnR).

Ensuite, l'acceptabilité : projets de centres de données à moins de 50 km et événements (voir tes règles).

Déjà mesuré par les API publiques (ne pas rechercher à nouveau) :
{lignes_deja}"""


FICHIER_CLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cle_api.txt")


def _charger_cle() -> None:
    """Si la variable d'environnement manque, lit la clé dans cle_api.txt (lignes # ignorées)."""
    if os.environ.get("ANTHROPIC_API_KEY") or not os.path.exists(FICHIER_CLE):
        return
    with open(FICHIER_CLE, encoding="utf-8-sig") as f:
        for ligne in f:
            ligne = ligne.strip()
            if ligne and not ligne.startswith("#"):
                os.environ["ANTHROPIC_API_KEY"] = ligne
                return


def disponible() -> bool:
    _charger_cle()
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def rechercher(lieu: dict) -> None:
    import anthropic
    lid, annee = lieu["id"], date.today().year
    fiche = db.lire("SELECT critere_code, valeur, unite, valeur_texte FROM v_fiche_lieu WHERE lieu_id = ?", (lid,))
    manquants = {f["critere_code"] for f in fiche if f["valeur"] is None} - set(CRITERES_COMPTES)
    codes = [c for c in CRITERES_WEB if c in manquants] + sorted(manquants - set(CRITERES_WEB))
    criteres = db.lire(f"SELECT code, indicateur, unite, maille FROM critere WHERE code IN ({','.join('?' * len(codes))})"
                       " ORDER BY code", codes) if codes else []

    client = anthropic.Anthropic()
    outils = [
        {"type": "web_search_20260209", "name": "web_search", "max_uses": 30,
         "user_location": {"type": "approximate", "country": "FR"}},
        {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 15},
        _outil(codes or ["E2_puissance"]),
    ]
    messages = [{"role": "user", "content": _consigne(lieu, criteres, fiche)}]
    resultat, relance = None, False
    for tour in range(15):
        reponse = client.beta.messages.create(
            model=MODELE,
            max_tokens=32000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",            # si le modèle refuse, l'API relance sur un autre modèle
            output_config={"effort": "high"},
            system=SYSTEME,
            tools=outils,
            messages=messages,
        )
        recherches = sum(1 for b in reponse.content if b.type == "server_tool_use")
        if recherches:
            db.journal(lid, f"Agent IA : {recherches} recherche(s) ou lecture(s) web (tour {tour + 1})")
        if reponse.stop_reason == "refusal":
            raise RuntimeError("le modèle a refusé la demande")
        messages.append({"role": "assistant", "content": reponse.content})
        if reponse.stop_reason == "pause_turn":
            continue
        appels = [b for b in reponse.content if b.type == "tool_use" and b.name == "enregistrer_collecte"]
        if appels:
            resultat = appels[0].input
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": b.id, "content": "Enregistré."} for b in appels]})
            break
        if reponse.stop_reason == "max_tokens" or relance:
            break
        relance = True
        messages.append({"role": "user", "content": "Appelle maintenant l'outil enregistrer_collecte avec tout ce que tu as trouvé."})
    if resultat is None:
        raise RuntimeError("l'agent n'a pas renvoyé de résultat")
    if isinstance(resultat, str):
        resultat = json.loads(resultat)
    _ranger(lid, annee, resultat, set(codes))


def _ranger(lid: int, annee: int, r: dict, codes_permis: set) -> None:
    n_mesures = 0
    for m in r.get("mesures", []):
        if m["critere_code"] not in codes_permis:
            continue
        if m.get("valeur") is None:     # rien de fiable trouvé : le critère reste « manquant »
            db.journal(lid, f"Recherche web, {m['critere_code']} non trouvé : {m.get('valeur_texte', '')[:200]}", "alerte")
            continue
        source = "estimation_ia" if m.get("est_estimation") else m["source_code"]
        cid = db.enregistrer_collecte(lid, source, m.get("url") or "recherche web", {"agent": MODELE},
                                      extrait=m.get("extrait"))
        db.enregistrer_mesure(lid, m["critere_code"], m.get("valeur"), m.get("valeur_texte"), source,
                              "estimation" if m.get("est_estimation") else "extraction_llm",
                              m.get("millesime"), cid, annee)
        n_mesures += m.get("valeur") is not None

    refs = {}
    lieu = db.lire("SELECT latitude, longitude FROM lieu WHERE id = ?", (lid,))[0]
    for p in r.get("projets_voisins", []):
        conf = db.confiance(p["source_code"], "extraction_llm", p.get("annee_annonce"), annee)
        lat, lon = p.get("latitude"), p.get("longitude")
        if (lat is None or lon is None) and p.get("commune"):
            # Sans adresse précise, on se rabat sur le centre de la commune (géocodage IGN).
            g = collecteurs.geocoder(p["commune"])
            if g:
                lat, lon = g["latitude"], g["longitude"]
        distance = (round(collecteurs.distance_km(lieu["latitude"], lieu["longitude"], lat, lon), 1)
                    if lat is not None and lon is not None else p.get("distance_km"))
        try:
            refs[p["reference"]] = db.ecrire(
                "INSERT INTO projet_voisin (lieu_id, reference, nom, porteur, commune, latitude, longitude, distance_km,"
                " puissance_mw, surface_ha, statut, annee_annonce, source_code, url, confiance)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (lid, p["reference"][:80], p["nom"], p.get("porteur"), p.get("commune"), lat, lon, distance,
                 p.get("puissance_mw"), p.get("surface_ha"), p["statut"], p.get("annee_annonce"),
                 p["source_code"], p["url"], conf))
        except Exception as e:
            db.journal(lid, f"Projet ignoré ({p.get('nom')}) : {e}", "alerte")

    n_evt = 0
    for i, e in enumerate(r.get("evenements", []), 1):
        d = (e.get("date_evenement") or "")[:10] or None
        conf = db.confiance(e["source_code"], "extraction_llm", int(d[:4]) if d and d[:4].isdigit() else None, annee)
        try:
            eid = db.ecrire(
                "INSERT INTO evenement_acceptabilite (lieu_id, reference, projet_id, type_evenement, date_evenement,"
                " acteur_type, acteur_nom, position, resume, extrait, url, source_code, confiance)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (lid, f"EV{i}", refs.get(e.get("projet_reference")), e["type_evenement"], d, e["acteur_type"],
                 e.get("acteur_nom"), e["position"], e["resume"], e.get("extrait"), e["url"], e["source_code"], conf))
            for motif in set(e.get("motifs", [])):
                db.ecrire("INSERT INTO evenement_motif (evenement_id, motif_code) VALUES (?, ?)", (eid, motif))
            n_evt += 1
        except Exception as ex:
            db.journal(lid, f"Événement ignoré : {ex}", "alerte")
    db.journal(lid, f"Agent IA : {n_mesures} valeur(s), {len(refs)} projet(s) voisin(s), {n_evt} événement(s) enregistrés", "ok")


def compter_acceptabilite(lieu_id: int) -> None:
    """T5 à T8, comptés à partir des projets et événements trouvés."""
    annee = date.today().year
    a = db.lire("SELECT * FROM v_acceptabilite WHERE lieu_id = ?", (lieu_id,))[0]
    confs = [x["confiance"] for x in db.lire(
        "SELECT confiance FROM evenement_acceptabilite WHERE lieu_id = ? UNION ALL "
        "SELECT confiance FROM projet_voisin WHERE lieu_id = ?", (lieu_id, lieu_id))]
    conf = round(sum(confs) / len(confs), 2) if confs else 0.35
    base = f"compté sur {a['nb_projets_voisins']} projet(s) voisin(s) trouvés"
    for code, cle, texte in [("T5_projets_contestes", "t5_projets_contestes", "projets ayant suscité une opposition"),
                             ("T6_projets_bloques", "t6_projets_bloques", "projets refusés, abandonnés ou annulés"),
                             ("T7_recours", "t7_recours", "recours contentieux"),
                             ("T8_avis_defavorables", "t8_avis_defavorables", "avis défavorables ou avec réserves")]:
        db.enregistrer_mesure(lieu_id, code, a[cle], f"{a[cle]} {texte} ; {base}", "presse", "agregation", annee,
                              None, annee, commentaire="Voir les tables projet_voisin et evenement_acceptabilite",
                              confiance_imposee=conf)
