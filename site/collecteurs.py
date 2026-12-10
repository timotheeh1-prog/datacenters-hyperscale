"""Collecteurs des sources publiques officielles.

Chaque collecteur interroge une API, garde la réponse utile dans `collecte`
et écrit une ou plusieurs lignes dans `mesure`. Un collecteur qui échoue
n'arrête pas les autres : il l'écrit dans le journal, et le critère reste
« manquant » (l'agent IA peut alors tenter de le trouver sur le web).
"""
import json
import math
import re
import statistics
import time
from datetime import date, timedelta

import requests

import db

ENTETES = {"User-Agent": "projet-etudiant-datacenters/0.1 (outil pedagogique)"}
SESSION = requests.Session()
SESSION.headers.update(ENTETES)

_cache: dict[str, tuple[float, object]] = {}

# Compteurs de l'étape en cours, lus après chaque collecteur pour la table execution_collecteur.
STATS = {"tentatives": 0, "requetes": 0, "cache": 0}


def _remettre_compteurs() -> None:
    for cle in STATS:
        STATS[cle] = 0


CACHE_DISQUE = db.BASE.parent / "cache"


def _get_json(url, params=None, timeout=40, cle_cache=None, duree_cache=24 * 3600):
    """GET JSON avec nouvelles tentatives ; les gros référentiels (cle_cache) sont gardés 24 h sur disque."""
    if cle_cache:
        if cle_cache in _cache and time.time() - _cache[cle_cache][0] < duree_cache:
            STATS["cache"] += 1
            return _cache[cle_cache][1]
        fichier = CACHE_DISQUE / f"{cle_cache}.json"
        if fichier.exists() and time.time() - fichier.stat().st_mtime < duree_cache:
            donnees = json.loads(fichier.read_text(encoding="utf-8"))
            _cache[cle_cache] = (time.time(), donnees)
            STATS["cache"] += 1
            return donnees
    for essai in range(3):            # les API publiques coupent parfois la connexion : on réessaie
        STATS["tentatives"] += 1
        try:
            r = SESSION.get(url, params=params, timeout=timeout)
            if r.status_code >= 500 and essai < 2:
                raise requests.ConnectionError(f"HTTP {r.status_code}")
            r.raise_for_status()
            break
        except (requests.ConnectionError, requests.Timeout):
            if essai == 2:
                raise
            time.sleep(2 * (essai + 1))
    donnees = r.json()
    STATS["requetes"] += 1            # requête satisfaite : réponse reçue et lisible
    if cle_cache:
        _cache[cle_cache] = (time.time(), donnees)
        CACHE_DISQUE.mkdir(parents=True, exist_ok=True)
        (CACHE_DISQUE / f"{cle_cache}.json").write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    return donnees


def distance_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# --------------------------------------------------------------------------
# Géocodage
# --------------------------------------------------------------------------

def geocoder(texte: str) -> dict | None:
    d = _get_json("https://data.geopf.fr/geocodage/search", {"q": texte, "limit": 1})
    if not d.get("features"):
        return None
    f = d["features"][0]
    lon, lat = f["geometry"]["coordinates"]
    p = f["properties"]
    code = p.get("citycode")
    commune = _get_json(f"https://geo.api.gouv.fr/communes/{code}",
                        {"fields": "nom,departement,region,population"}) if code else {}
    return {
        "libelle": p.get("label"), "latitude": lat, "longitude": lon, "commune_insee": code,
        "commune": commune.get("nom") or p.get("city"),
        "departement": (commune.get("departement") or {}).get("nom"),
        "region": (commune.get("region") or {}).get("nom"),
        "score": p.get("score"),
    }


# --------------------------------------------------------------------------
# Collecteurs
# --------------------------------------------------------------------------

class Contexte:
    def __init__(self, lieu: dict):
        self.id = lieu["id"]
        self.lat = float(lieu["latitude"])
        self.lon = float(lieu["longitude"])
        self.insee = lieu["commune_insee"]
        self.annee = date.today().year

    def mesure(self, critere, valeur, texte, source, methode, millesime, collecte_id, commentaire=None):
        db.enregistrer_mesure(self.id, critere, valeur, texte, source, methode, millesime,
                              collecte_id, self.annee, commentaire)


OVERPASS = ["https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]


def e1_poste_htb(c: Contexte):
    q = (f'[out:json][timeout:40];(node["power"="substation"]["voltage"~"(225000|400000)"](around:50000,{c.lat},{c.lon});'
         f'way["power"="substation"]["voltage"~"(225000|400000)"](around:50000,{c.lat},{c.lon});'
         f'relation["power"="substation"]["voltage"~"(225000|400000)"](around:50000,{c.lat},{c.lon}););out center tags;')
    derniere_erreur = None
    for url in OVERPASS:
        STATS["tentatives"] += 1
        try:
            r = SESSION.post(url, data={"data": q}, timeout=30)
            r.raise_for_status()
            elements = r.json()["elements"]
            STATS["requetes"] += 1
            break
        except Exception as e:  # serveurs Overpass souvent saturés : on essaie le suivant
            derniere_erreur = e
    else:
        raise RuntimeError(f"aucun serveur Overpass disponible ({derniere_erreur})")
    postes = []
    for e in elements:
        la = e.get("lat") or (e.get("center") or {}).get("lat")
        lo = e.get("lon") or (e.get("center") or {}).get("lon")
        if la is None:
            continue
        t = e.get("tags", {})
        postes.append((distance_km(c.lat, c.lon, la, lo), t.get("name") or "sans nom", t.get("voltage"), t.get("operator")))
    postes.sort()
    cid = db.enregistrer_collecte(c.id, "osm", url, {"postes_225_400kV_50km": postes[:10]})
    if not postes:
        return "aucun poste 225/400 kV dans 50 km selon OSM"
    d, nom, tension, op = postes[0]
    kv = "/".join(str(int(v) // 1000) for v in str(tension).split(";") if v.isdigit())
    libelle = nom if nom.lower().startswith("poste") else f"Poste {nom}"
    c.mesure("E1_dist_poste", round(d, 1), f"{libelle} ({kv} kV{', ' + op if op else ''})",
             "osm", "calcul_geo", c.annee, cid)


def e5_carbone(c: Contexte):
    debut = (date.today() - timedelta(days=365)).isoformat()
    url = ("https://odre.opendatasoft.com/api/explore/v2.1/catalog/datasets/eco2mix-national-cons-def/exports/json")
    lignes = _get_json(url, {"select": "date,taux_co2", "where": f'date_heure>="{debut}"'}, timeout=90,
                       cle_cache=f"co2-{debut}")
    v = [x["taux_co2"] for x in lignes if x.get("taux_co2") is not None]
    if not v:
        raise RuntimeError("aucune donnée CO2 sur 12 mois")
    dates = sorted(x["date"] for x in lignes if x.get("date"))
    cid = db.enregistrer_collecte(c.id, "eco2mix", url, {"n_points": len(v), "du": dates[0], "au": dates[-1]})
    c.mesure("E5_carbone", round(sum(v) / len(v), 1),
             f"Moyenne France du {dates[0]} au {dates[-1]} ({len(v)} quarts d'heure)",
             "eco2mix", "api_officielle", int(dates[-1][:4]), cid)


PAYS_PEERINGDB = ["FR", "BE", "LU", "DE", "CH", "IT", "ES", "MC"]


def _peeringdb():
    # Deux requêtes seulement (PeeringDB limite les appels anonymes), gardées 24 h en cache.
    pays = ",".join(PAYS_PEERINGDB)
    facs = _get_json("https://www.peeringdb.com/api/fac", {"country__in": pays, "status": "ok"},
                     timeout=120, cle_cache="pdb-fac")["data"]
    ix_facs = {x["fac_id"] for x in _get_json("https://www.peeringdb.com/api/ixfac", {"country__in": pays},
                                               timeout=120, cle_cache="pdb-ixfac")["data"]}
    return facs, ix_facs


def connectivite_peeringdb(c: Contexte):
    facs, ix_facs = _peeringdb()
    points = []
    for f in facs:
        if f.get("latitude") is None or f.get("longitude") is None:
            continue
        points.append((distance_km(c.lat, c.lon, f["latitude"], f["longitude"]), f))
    points.sort(key=lambda p: p[0])
    proches = [(d, f) for d, f in points if d <= 50]
    avec_ix = [(d, f) for d, f in points if f["id"] in ix_facs]
    resume = {"centres_50km": [{"nom": f["name"], "ville": f.get("city"), "km": round(d, 1),
                                "reseaux": f.get("net_count"), "ixp": f.get("ix_count")} for d, f in proches],
              "ixp_le_plus_proche": ({"centre": avec_ix[0][1]["name"], "km": round(avec_ix[0][0], 1)} if avec_ix else None)}
    cid = db.enregistrer_collecte(c.id, "peeringdb", "https://www.peeringdb.com/api/fac", resume)
    if avec_ix:
        d, f = avec_ix[0]
        c.mesure("C1_dist_ixp", round(d, 1), f"IXP présent dans {f['name']} ({f.get('city')})",
                 "peeringdb", "calcul_geo", c.annee, cid)
    c.mesure("C2_nb_reseaux", sum(f.get("net_count") or 0 for _, f in proches),
             f"Somme sur {len(proches)} centres à moins de 50 km (un réseau peut être compté plusieurs fois)",
             "peeringdb", "api_officielle", c.annee, cid)
    c.mesure("T3_ecosysteme", len(proches),
             ", ".join(f["name"] for _, f in proches[:6]) + (" …" if len(proches) > 6 else "") or "aucun centre recensé",
             "peeringdb", "api_officielle", c.annee, cid)


def c4_cable(c: Contexte):
    url = "https://www.submarinecablemap.com/api/v3/landing-point/landing-point-geo.json"
    d = _get_json(url, timeout=60, cle_cache="cables")
    pts = [(distance_km(c.lat, c.lon, f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0]),
            f["properties"]["name"]) for f in d["features"]]
    pts.sort()
    cid = db.enregistrer_collecte(c.id, "submarine", url, {"plus_proches": pts[:3]})
    c.mesure("C4_dist_cable", round(pts[0][0], 1), f"Atterrissement : {pts[0][1]}", "submarine", "calcul_geo", c.annee, cid)


def c5_latence(c: Contexte):
    url = "https://geo.api.gouv.fr/communes"
    communes = _get_json(url, {"fields": "nom,population,centre"}, timeout=90, cle_cache="communes")
    grandes = [(distance_km(c.lat, c.lon, x["centre"]["coordinates"][1], x["centre"]["coordinates"][0]), x["nom"], x["population"])
               for x in communes if (x.get("population") or 0) >= 200000 and x.get("centre")]
    grandes.sort()
    d, nom, pop = grandes[0]
    cid = db.enregistrer_collecte(c.id, "insee", url, {"plus_proches": grandes[:3]})
    c.mesure("C5_latence", round(d / 100, 2), f"{nom} ({pop:,} hab.) à {d:.0f} km".replace(",", " "),
             "insee", "calcul_geo", c.annee, cid, commentaire="1 ms aller-retour ≈ 100 km de fibre")


def f1_friches(c: Contexte):
    url = "https://apidf-preprod.cerema.fr/cartofriches/friches/"
    d = _get_json(url, {"code_insee": c.insee, "page_size": 200}, timeout=90)
    friches = [(x.get("unite_fonciere_surface") or 0, x.get("site_nom"), x.get("site_statut"), x.get("site_type"))
               for x in d.get("results", [])]
    friches.sort(reverse=True)
    cid = db.enregistrer_collecte(c.id, "cartofriches", f"{url}?code_insee={c.insee}",
                                  {"nombre": len(friches), "plus_grandes": friches[:5]})
    if not friches:
        c.mesure("F1_surface", 0, "Aucune friche recensée dans la commune", "cartofriches", "api_officielle", c.annee, cid)
        return
    s, nom, statut, typ = friches[0]
    c.mesure("F1_surface", round(s / 10000, 1), f"{(nom or '')[:120]} ({typ}, {statut}) ; {len(friches)} friche(s) recensée(s)",
             "cartofriches", "api_officielle", c.annee, cid)


TERRAINS = ("TERRAIN DE TYPE TAB", "TERRAIN ARTIFICIALISE", "TERRAIN NON BATIS INDETERMINE")


def f2_prix_foncier(c: Contexte):
    url = "https://apidf-preprod.cerema.fr/dvf_opendata/mutations/"
    prix, page, annee_min = [], 1, c.annee - 5
    while page <= 6:
        d = _get_json(url, {"code_insee": c.insee, "anneemut_min": annee_min, "page_size": 500, "page": page}, timeout=90)
        for m in d.get("results", []):
            lib = m.get("libtypbien") or ""
            s, v = float(m.get("sterr") or 0), float(m.get("valeurfonc") or 0)
            if lib.startswith(TERRAINS) and s > 0 and v > 0:
                prix.append(v / s)
        if not d.get("next"):
            break
        page += 1
    cid = db.enregistrer_collecte(c.id, "dvf", f"{url}?code_insee={c.insee}&anneemut_min={annee_min}",
                                  {"ventes_de_terrain": len(prix)})
    if len(prix) < 3:
        return f"seulement {len(prix)} vente(s) de terrain depuis {annee_min}"
    c.mesure("F2_prix_foncier", round(statistics.median(prix), 1),
             f"Médiane de {len(prix)} ventes de terrains depuis {annee_min}", "dvf", "api_officielle", c.annee, cid)


def f3_urbanisme(c: Contexte):
    url = "https://apicarto.ign.fr/api/gpu/zone-urba"
    geom = '{"type":"Point","coordinates":[%f,%f]}' % (c.lon, c.lat)
    d = _get_json(url, {"geom": geom}, timeout=60)
    zones = [f["properties"] for f in d.get("features", [])]
    cid = db.enregistrer_collecte(c.id, "gpu", url, {"zones": [{k: z.get(k) for k in ("libelle", "libelong", "typezone", "idurba", "datvalid")} for z in zones]})
    if not zones:
        return "pas de zonage PLU publié au Géoportail pour ce point"
    z = zones[0]
    typ, lib = (z.get("typezone") or "").upper(), f"{z.get('libelle') or ''} {z.get('libelong') or ''}".lower()
    # Zones d'activités : libellé explicite, ou codes usuels UE/UI/UX/UY/UZ et AUx/AUy/AUz.
    activite = (any(m in lib for m in ("activit", "économ", "econom", "industri", "portuaire", "logisti", "artisan"))
                or re.match(r"^\d?(AU)?[EIXYZ]|^U[EIXYZ]", z.get("libelle") or "", re.I) is not None)
    if typ in ("A", "N", "NH", "NC", "ND"):
        niveau = 0
    elif activite and typ in ("U", "AUC"):
        niveau = 2
    else:
        niveau = 1
    c.mesure("F3_urbanisme", niveau, f"Zone {z.get('libelle')} ({typ}) : {z.get('libelong') or 'sans libellé'}",
             "gpu", "calcul_geo", int(str(z.get("datvalid") or c.annee)[:4]), cid,
             commentaire="Règle : A/N = 0 ; zone U/AUc d'activités = 2 ; autres = 1 (à confirmer dans le règlement)")


NIVEAUX = [("import", 3), ("fort", 3), ("moyen", 2), ("modér", 2), ("faible", 1)]


def _niveau(texte: str | None):
    t = (texte or "").lower()
    for mot, n in NIVEAUX:
        if mot in t:
            return n
    return None


def risques_georisques(c: Contexte):
    base = "https://www.georisques.gouv.fr/api/v1"
    latlon = f"{c.lon},{c.lat}"
    rapport = _get_json(f"{base}/resultats_rapport_risque", {"latlon": latlon}, timeout=60)
    rn = rapport.get("risquesNaturels", {})
    cid = db.enregistrer_collecte(c.id, "georisques", f"{base}/resultats_rapport_risque?latlon={latlon}",
                                  {"risquesNaturels": rn, "url_rapport": rapport.get("url")})
    # F4 inondation (débordement, submersion marine, remontée de nappe)
    inond = [rn.get(k) or {} for k in ("inondation", "risqueCotier", "remonteeNappe")]
    niveaux = [_niveau(x.get("libelleStatutAdresse")) for x in inond if x.get("present")]
    niveaux = [n for n in niveaux if n is not None]
    presents = [x.get("libelle") for x in inond if x.get("present")]
    if niveaux:
        c.mesure("F4_inondation", max(niveaux), "À l'adresse : " + ", ".join(presents), "georisques", "api_officielle", c.annee, cid)
    elif presents:
        c.mesure("F4_inondation", 1, "Risque existant dans la commune, non qualifié à l'adresse : " + ", ".join(presents),
                 "georisques", "estimation", c.annee, cid)
    else:
        c.mesure("F4_inondation", 0, "Aucun risque d'inondation recensé", "georisques", "api_officielle", c.annee, cid)
    # F5 sismicité
    s = _get_json(f"{base}/zonage_sismique", {"latlon": latlon}, timeout=60).get("data", [])
    if s:
        cid2 = db.enregistrer_collecte(c.id, "georisques", f"{base}/zonage_sismique?latlon={latlon}", s[0])
        c.mesure("F5_sismicite", int(s[0]["code_zone"]), s[0].get("zone_sismicite"), "georisques", "api_officielle", c.annee, cid2)
    # F6 mouvements de terrain / argiles
    rga = _get_json(f"{base}/rga", {"latlon": latlon}, timeout=60)
    mvt = rn.get("mouvementTerrain") or {}
    if rga.get("codeExposition") is not None:
        cid3 = db.enregistrer_collecte(c.id, "georisques", f"{base}/rga?latlon={latlon}", {"rga": rga, "mouvementTerrain": mvt})
        texte = f"Argiles : {rga.get('exposition')}" + (f" ; mouvements de terrain : {mvt.get('libelleStatutCommune')} (commune)" if mvt.get("present") else "")
        c.mesure("F6_mouvement", int(rga["codeExposition"]), texte, "georisques", "api_officielle", c.annee, cid3)


def t2_seveso(c: Contexte):
    url = "https://www.georisques.gouv.fr/api/v1/installations_classees"
    d = _get_json(url, {"latlon": f"{c.lon},{c.lat}", "rayon": 2000, "page_size": 100}, timeout=60)
    seveso = [x for x in d.get("data", []) if "seveso" in (x.get("statutSeveso") or "").lower()
              and "non seveso" not in (x.get("statutSeveso") or "").lower()]
    cid = db.enregistrer_collecte(c.id, "georisques", f"{url}?latlon={c.lon},{c.lat}&rayon=2000",
                                  {"icpe_2km": len(d.get("data", [])),
                                   "seveso": [{"nom": x.get("raisonSociale"), "statut": x.get("statutSeveso")} for x in seveso]})
    noms = ", ".join(sorted({x.get("raisonSociale") or "?" for x in seveso}))[:300]
    c.mesure("T2_icpe_sensibles", len(seveso),
             (f"{noms} ; " if noms else "") + f"{len(d.get('data', []))} ICPE au total dans 2 km",
             "georisques", "api_officielle", c.annee, cid)


def f7_free_cooling(c: Contexte):
    fin = date.today() - timedelta(days=7)
    debut = fin - timedelta(days=364)
    url = "https://archive-api.open-meteo.com/v1/archive"
    d = _get_json(url, {"latitude": c.lat, "longitude": c.lon, "start_date": debut.isoformat(),
                        "end_date": fin.isoformat(), "hourly": "temperature_2m"}, timeout=90)
    t = [x for x in d["hourly"]["temperature_2m"] if x is not None]
    heures = sum(1 for x in t if x < 18)
    cid = db.enregistrer_collecte(c.id, "openmeteo", url, {"du": debut.isoformat(), "au": fin.isoformat(),
                                                           "heures": len(t), "sous_18C": heures,
                                                           "moyenne": round(sum(t) / len(t), 1)})
    c.mesure("F7_free_cooling", heures, f"Du {debut} au {fin} ; température moyenne {sum(t) / len(t):.1f} °C",
             "openmeteo", "api_officielle", fin.year, cid)


def t1_chaleur(c: Contexte):
    url = "https://france-chaleur-urbaine.beta.gouv.fr/api/v1/eligibility"
    d = _get_json(url, {"lat": c.lat, "lon": c.lon}, timeout=60)
    cid = db.enregistrer_collecte(c.id, "fcu", f"{url}?lat={c.lat}&lon={c.lon}", d)
    if d.get("distance") is None:
        return "aucun réseau de chaleur à courte distance (l'API ne donne pas la distance au-delà)"
    c.mesure("T1_dist_chaleur", round(d["distance"] / 1000, 2), f"Réseau {d.get('name')} ({d.get('gestionnaire')})",
             "fcu", "calcul_geo", c.annee, cid)


# (nom affiché, fonction, source interrogée), dans l'ordre d'exécution.
COLLECTEURS = [
    ("Postes électriques 225/400 kV (OpenStreetMap)", e1_poste_htb, "osm"),
    ("Intensité carbone (RTE éCO2mix)", e5_carbone, "eco2mix"),
    ("IXP, réseaux et centres voisins (PeeringDB)", connectivite_peeringdb, "peeringdb"),
    ("Câbles sous-marins (TeleGeography)", c4_cable, "submarine"),
    ("Latence vers une grande ville (INSEE)", c5_latence, "insee"),
    ("Friches (Cartofriches)", f1_friches, "cartofriches"),
    ("Prix des terrains (DVF)", f2_prix_foncier, "dvf"),
    ("Zonage du PLU (Géoportail de l'urbanisme)", f3_urbanisme, "gpu"),
    ("Risques naturels (Géorisques)", risques_georisques, "georisques"),
    ("Sites Seveso (Géorisques)", t2_seveso, "georisques"),
    ("Refroidissement gratuit (Open-Meteo ERA5)", f7_free_cooling, "openmeteo"),
    ("Réseaux de chaleur (France Chaleur Urbaine)", t1_chaleur, "fcu"),
]


def collecter_sources_officielles(lieu: dict, passage: int) -> None:
    """Lance les 12 collecteurs l'un après l'autre et trace chacun (temps, requêtes, valeurs)."""
    c = Contexte(lieu)
    for nom, fonction, source in COLLECTEURS:
        db.journal(c.id, f"{nom} : interrogation…")
        _remettre_compteurs()
        avant = db.nb_mesures(c.id)
        debut = time.perf_counter()
        try:
            remarque = fonction(c)
            statut, message = ("sans_valeur", remarque) if remarque else ("ok", None)
            db.journal(c.id, f"{nom} : {remarque or 'fait'}", "alerte" if remarque else "ok")
        except Exception as e:
            statut, message = "echec", str(e)[:300]
            db.journal(c.id, f"{nom} : échec ({str(e)[:200]})", "alerte")
        duree_ms = round((time.perf_counter() - debut) * 1000)
        nouvelles = db.nb_mesures(c.id) - avant
        if statut == "ok" and nouvelles == 0:
            statut = "sans_valeur"
        db.enregistrer_execution(c.id, passage, nom, source, duree_ms, statut, STATS["tentatives"],
                                 STATS["requetes"], STATS["cache"], nouvelles, message)
