"""Remplit les parties chiffrées du dossier HTML à partir de la base et du dernier rapport de qualité.

Chaque page contient des zones repérées par <!--AUTO:nom--> ... <!--/AUTO:nom-->. Le script
remplace leur contenu ; le reste de la page (le texte rédigé) n'est pas touché. On peut donc le
relancer après chaque collecte pour que le dossier reste exact.

Usage (depuis ProjetDataCenter_BDD) :  site\\.venv\\Scripts\\python.exe outils\\generer_dossier.py
"""
import html
import json
import pathlib
import re
import sqlite3
import sys

ICI = pathlib.Path(__file__).resolve().parent.parent
BASE = ICI / "site" / "donnees" / "datacenters.sqlite"
SCHEMAS = ICI / "schemas"
PAGES = ["base_decision_datacenter.html", "criteres.html", "vues.html", "code.html", "qualite.html"]

# Critères mesurés par les collecteurs de sources publiques, et critères comptés sur les événements.
PAR_API = {"E1_dist_poste", "E5_carbone", "C1_dist_ixp", "C2_nb_reseaux", "T3_ecosysteme", "C4_dist_cable",
           "C5_latence", "F1_surface", "F2_prix_foncier", "F3_urbanisme", "F4_inondation", "F5_sismicite",
           "F6_mouvement", "T2_icpe_sensibles", "F7_free_cooling", "T1_dist_chaleur"}
COMPTES = {"T5_projets_contestes", "T6_projets_bloques", "T7_recours", "T8_avis_defavorables"}

con = sqlite3.connect(BASE)
con.row_factory = sqlite3.Row


def q(sql, params=()):
    return [dict(r) for r in con.execute(sql, params)]


def e(texte) -> str:
    return html.escape("" if texte is None else str(texte))


def nombre(v, dec=None) -> str:
    """Nombre à la française : espace pour les milliers, virgule décimale."""
    if v is None:
        return "—"
    if dec is not None:
        v = round(float(v), dec)
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = f"{v:,}".replace(",", " ").replace(".", ",")
    return s


def code_court(code: str) -> str:
    return code.split("_")[0]


def pill(texte, genre):
    return f'<span class="pill p-{genre}">{e(texte)}</span>'


NATURE = {"condition": ("condition", "nogo"), "comparaison": ("comparaison", "info"), "contexte": ("contexte", "go")}
DISCRIM = {"forte": "go", "moyenne": "info", "faible": "warn", "nulle": "nogo"}
ETAT = {"renseigné": "go", "à vérifier": "warn", "manquant": "nogo"}


def collecte_de(code):
    if code in PAR_API:
        return pill("API", "go")
    if code in COMPTES:
        return pill("compté", "info")
    return pill("web", "warn")


# --------------------------------------------------------------------------
# Fragments
# --------------------------------------------------------------------------

def svg(nom: str, dessin: bool = False) -> str:
    if dessin:
        return (SCHEMAS / f"{nom}.svg").read_text(encoding="utf-8").strip()
    return f'<div class="schema">{(SCHEMAS / "rendus" / f"{nom}.svg").read_text(encoding="utf-8").strip()}</div>'


def taxo_resume() -> str:
    lignes = q("""SELECT t1.ordre, t1.code, t1.libelle_fr, t1.label_en,
                         (SELECT COUNT(*) FROM taxon t2 WHERE t2.parent_code = t1.code) AS nb_sous,
                         (SELECT COUNT(*) FROM taxon t3 JOIN taxon t2 ON t3.parent_code = t2.code
                           WHERE t2.parent_code = t1.code) AS nb_sous_sous,
                         (SELECT COUNT(*) FROM v_taxonomie v WHERE v.famille_code = t1.code) AS nb_criteres
                  FROM taxon t1 WHERE t1.niveau = 1 ORDER BY t1.ordre""")
    corps = "".join(
        f'<tr><td class="mono">{e(l["code"])}</td><td>{e(l["libelle_fr"])}</td><td>{e(l["label_en"])}</td>'
        f'<td class="num">{l["nb_sous"]}</td><td class="num">{l["nb_sous_sous"]}</td><td class="num">{l["nb_criteres"]}</td></tr>'
        for l in lignes)
    tot = [sum(l[k] for l in lignes) for k in ("nb_sous", "nb_sous_sous", "nb_criteres")]
    return ('<div class="scroll"><table><thead><tr><th>Code</th><th>Famille</th><th>Family (EN)</th>'
            '<th class="num">Sous-familles</th><th class="num">Sous-sous-familles</th><th class="num">Critères</th>'
            f'</tr></thead><tbody>{corps}<tr class="sfam"><td></td><td>Total</td><td></td>'
            f'<td class="num">{tot[0]}</td><td class="num">{tot[1]}</td><td class="num">{tot[2]}</td></tr></tbody></table></div>')


def criteres_table() -> str:
    lignes = q("""SELECT v.*, c.indicateur, c.unite, c.repere,
                         (SELECT s.nom FROM critere_source cs JOIN source s ON s.code = cs.source_code
                           WHERE cs.critere_code = c.code ORDER BY cs.priorite LIMIT 1) AS source
                  FROM v_taxonomie v JOIN critere c ON c.code = v.critere_code
                  ORDER BY v.ordre_famille, v.ordre""")
    corps, famille = [], None
    for l in lignes:
        if l["famille"] != famille:
            famille = l["famille"]
            corps.append(f'<tr class="fam"><td colspan="8">{e(famille)} · {e(l["family"])}</td></tr>')
        corps.append(
            f'<tr><td class="mono nw">{code_court(l["critere_code"])}</td>'
            f'<td>{e(l["indicateur"])}<br><span class="note">{e(l["criterion"])}</span></td>'
            f'<td class="mono">{e(l["sous_sous_famille_code"])}</td><td class="nw">{e(l["unite"])}</td>'
            f'<td>{e(l["source"])}</td><td>{collecte_de(l["critere_code"])}</td>'
            f'<td>{pill(*NATURE[l["nature"]])}</td><td>{pill(l["discrimination"], DISCRIM[l["discrimination"]])}</td></tr>')
    return ('<div class="scroll"><table><thead><tr><th>Code</th><th>Indicateur</th><th>Taxonomie (EN)</th>'
            '<th>Unité</th><th>Source principale</th><th>Collecte</th><th>Nature</th><th>Distinction entre sites</th>'
            f'</tr></thead><tbody>{"".join(corps)}</tbody></table></div>')


def taxonomie_complete() -> str:
    lignes = q("SELECT * FROM v_taxonomie ORDER BY ordre_famille, ordre")
    corps, f, sf = [], None, None
    for l in lignes:
        if l["famille_code"] != f:
            f = l["famille_code"]
            corps.append(f'<tr class="fam"><td colspan="4">{e(l["famille_code"])} · {e(l["famille"])} · {e(l["family"])}</td></tr>')
        if l["sous_famille_code"] != sf:
            sf = l["sous_famille_code"]
            corps.append(f'<tr class="sfam"><td class="mono">{e(sf)}</td><td colspan="3">{e(l["sous_famille"])} · {e(l["subfamily"])}</td></tr>')
        corps.append(f'<tr><td class="mono">{e(l["sous_sous_famille_code"])}</td><td>{e(l["sous_sous_famille"])}</td>'
                     f'<td>{e(l["category"])}</td><td><span class="mono">{code_court(l["critere_code"])}</span> '
                     f'{e(l["critere"])} <span class="note">· {e(l["criterion"])}</span></td></tr>')
    return ('<div class="scroll"><table><thead><tr><th>Code universel</th><th>Sous-sous-famille</th>'
            f'<th>Category (EN)</th><th>Critère · criterion</th></tr></thead><tbody>{"".join(corps)}</tbody></table></div>')


def fiches_criteres() -> str:
    lignes = q("""SELECT v.*, c.question, c.limite, c.maille, c.unite FROM v_taxonomie v
                  JOIN critere c ON c.code = v.critere_code ORDER BY v.ordre_famille, v.ordre""")
    corps, famille = [], None
    for l in lignes:
        if l["famille"] != famille:
            famille = l["famille"]
            corps.append(f'<tr class="fam"><td colspan="5">{e(famille)}</td></tr>')
        corps.append(
            f'<tr><td class="mono nw">{code_court(l["critere_code"])}</td><td>{e(l["question"])}</td>'
            f'<td>{pill(*NATURE[l["nature"]])}<br>{pill(l["discrimination"], DISCRIM[l["discrimination"]])}</td>'
            f'<td class="nw">{e(l["maille"])}</td><td>{e(l["limite"])}</td></tr>')
    return ('<div class="scroll"><table><thead><tr><th>Code</th><th>La question à laquelle il répond</th>'
            '<th>Nature · distinction</th><th>Maille</th><th>Ce qu\'il ne dit pas</th></tr></thead>'
            f'<tbody>{"".join(corps)}</tbody></table></div>')


def bilan_criteres() -> str:
    nat = {r["nature"]: r["n"] for r in q("SELECT nature, COUNT(*) n FROM critere GROUP BY nature")}
    dis = {r["discrimination"]: r["n"] for r in q("SELECT discrimination, COUNT(*) n FROM critere GROUP BY discrimination")}
    rel = q("SELECT COUNT(*) n FROM critere_relation WHERE type_relation <> 'complementaire'")[0]["n"]
    return ('<div class="stats">'
            f'<div class="stat"><b>{nat.get("condition", 0)}</b><span>conditions</span></div>'
            f'<div class="stat"><b>{nat.get("comparaison", 0)}</b><span>critères de comparaison</span></div>'
            f'<div class="stat"><b>{nat.get("contexte", 0)}</b><span>critères de contexte</span></div>'
            f'<div class="stat"><b>{dis.get("faible", 0) + dis.get("nulle", 0)}</b><span>distinguent peu ou pas les sites</span></div>'
            f'<div class="stat"><b>{rel}</b><span>redondances repérées</span></div></div>')


TYPES = {"indirect": "indicateur indirect", "dependant": "dépendance", "inclus": "inclusion", "derive": "mêmes données",
         "correle": "corrélation", "complementaire": "complémentaires"}


def redondances_table() -> str:
    lignes = q("""SELECT r.*, a.libelle AS la, b.libelle AS lb FROM critere_relation r
                  JOIN critere a ON a.code = r.critere_a JOIN critere b ON b.code = r.critere_b
                  ORDER BY CASE r.force WHEN 'forte' THEN 1 WHEN 'moyenne' THEN 2 ELSE 3 END, r.critere_a""")
    corps = "".join(
        f'<tr><td class="nw"><span class="mono">{code_court(l["critere_a"])}</span> ↔ <span class="mono">{code_court(l["critere_b"])}</span></td>'
        f'<td>{e(TYPES[l["type_relation"]])}</td><td>{pill(l["force"], {"forte": "nogo", "moyenne": "warn", "faible": "info"}[l["force"]])}</td>'
        f'<td>{e(l["explication"])}</td><td>{e(l["recommandation"])}</td></tr>' for l in lignes)
    return ('<div class="scroll"><table><thead><tr><th>Critères</th><th>Lien</th><th>Force</th><th>Explication</th>'
            f'<th>Comment en tenir compte</th></tr></thead><tbody>{corps}</tbody></table></div>')


def redondance_source() -> str:
    paires = q("SELECT * FROM v_redondance_source ORDER BY source_code")
    groupes = {}
    for p in paires:
        groupes.setdefault(p["source_code"], set()).update({p["critere_a"], p["critere_b"]})
    noms = {r["code"]: r["nom"] for r in q("SELECT code, nom FROM source")}
    corps = "".join(
        f'<tr><td>{e(noms[s])}</td><td class="num">{len(c)}</td><td class="mono">{", ".join(sorted(code_court(x) for x in c))}</td></tr>'
        for s, c in sorted(groupes.items(), key=lambda kv: -len(kv[1])))
    return ('<div class="scroll"><table><thead><tr><th>Source principale partagée</th><th class="num">Critères</th>'
            f'<th>Codes</th></tr></thead><tbody>{corps}</tbody></table></div>')


def fiche_fos() -> str:
    lignes = q("SELECT * FROM v_fiche_lieu WHERE lieu_id = 2 ORDER BY ordre_famille, ordre")
    corps, famille = [], None
    for l in lignes:
        if l["famille"] != famille:
            famille = l["famille"]
            corps.append(f'<tr class="fam"><td colspan="6">{e(famille)}</td></tr>')
        texte = (l["valeur_texte"] or "Non trouvé").split(" ; ")[0]
        if len(texte) > 140:
            texte = texte[:137].rsplit(" ", 1)[0] + "…"
        valeur = "—" if l["valeur"] is None else f'{nombre(l["valeur"])} {e(l["unite"])}'
        source = "—" if l["source"] is None else f'{e(l["source"])}<br><span class="note">{e(l["methode"])}</span>'
        corps.append(
            f'<tr><td><span class="mono">{code_court(l["critere_code"])}</span> {e(l["critere"])}</td>'
            f'<td class="num">{valeur}</td><td>{e(texte)}</td><td>{source}</td>'
            f'<td class="num">{nombre(l["confiance"]) if l["confiance"] is not None else "—"}</td>'
            f'<td>{pill(l["etat"], ETAT[l["etat"]])}</td></tr>')
    return ('<div class="scroll"><table><thead><tr><th>Critère</th><th class="num">Valeur</th><th>Précision</th>'
            '<th>Source · méthode</th><th class="num">Confiance</th><th>État</th></tr></thead>'
            f'<tbody>{"".join(corps)}</tbody></table></div>')


def rapport() -> dict:
    fichiers = sorted((ICI / "site" / "donnees").glob("qualite_*.json"))
    if not fichiers:
        sys.exit("Aucun rapport de qualité : lancer d'abord site/mesurer_qualite.py")
    return json.loads(fichiers[-1].read_text(encoding="utf-8"))


def qualite_resume() -> str:
    r = rapport()
    fos = next(l for l in r["qualite_lieux"] if l["lieu_id"] == 2)
    g = r["geocodage"]
    return ('<div class="stats">'
            f'<div class="stat"><b>{nombre(fos["taux_remplissage_pct"])} %</b><span>critères remplis (Fos-sur-Mer)</span></div>'
            f'<div class="stat"><b>{nombre(fos["part_tracable_pct"])} %</b><span>valeurs avec leur preuve</span></div>'
            f'<div class="stat"><b>{nombre(fos["taux_requetes_satisfaites_pct"])} %</b><span>requêtes satisfaites</span></div>'
            f'<div class="stat"><b>{nombre(fos["duree_collecte_s"])} s</b><span>collecte publique</span></div>'
            f'<div class="stat"><b>{g["satisfaites"]}/{g["demandes"]}</b><span>lieux bien géocodés</span></div></div>')


def qualite_lieux() -> str:
    r = rapport()
    L = {l["lieu_id"]: l for l in r["qualite_lieux"]}
    lignes = [
        ("Complétude", "Critères remplis (renseignés + à vérifier)", "taux_remplissage_pct", " %"),
        ("Complétude", "Critères renseignés avec une confiance ≥ 0,5", "taux_fiable_pct", " %"),
        ("Fiabilité", "Confiance moyenne des valeurs affichées", "confiance_moyenne", ""),
        ("Traçabilité", "Valeurs reliées à leur preuve", "part_tracable_pct", " %"),
        ("Fraîcheur", "Année moyenne des données", "millesime_moyen", ""),
        ("Exactitude", "Valeurs relues par un humain", "nb_verifiees", ""),
        ("Disponibilité", "Collecteurs réussis", "taux_etapes_ok_pct", " %"),
        ("Disponibilité", "Requêtes satisfaites / requêtes envoyées", "taux_requetes_satisfaites_pct", " %"),
        ("Disponibilité", "Réponses servies par le cache", "reponses_cache", ""),
        ("Rapidité", "Durée de la collecte publique", "duree_collecte_s", " s"),
    ]
    corps = "".join(
        f'<tr><td>{e(a)}</td><td>{e(b)}</td>' + "".join(
            f'<td class="num">{nombre(L[i][k])}{u if L[i][k] is not None else ""}</td>' for i in (1, 2)) + "</tr>"
        for a, b, k, u in lignes)
    detail = "".join(
        f'<tr><td></td><td class="note">Détail des requêtes</td>' + "".join(
            f'<td class="num note">{L[i]["requetes_satisfaites"]} sur {L[i]["tentatives"]}</td>' for i in (1, 2)) + "</tr>")
    return ('<div class="scroll"><table><thead><tr><th>Dimension</th><th>Indicateur</th>'
            f'<th class="num">Saint-Vulbas</th><th class="num">Fos-sur-Mer</th></tr></thead><tbody>{corps}{detail}</tbody></table></div>')


def qualite_etapes() -> str:
    r = rapport()
    etapes = sorted(r["qualite_etapes"], key=lambda x: -x["duree_moyenne_ms"])
    maxi = max(x["duree_moyenne_ms"] for x in etapes)
    barres = "".join(
        f'<div class="barre"><span>{e(x["etape"])}</span><span class="fond"><span class="plein{" mal" if x["nb_echecs"] else ""}" '
        f'style="width:{max(1.0, 100 * x["duree_moyenne_ms"] / maxi):.1f}%"></span></span>'
        f'<span class="v">{nombre(round(x["duree_moyenne_ms"] / 1000, 1))} s</span></div>' for x in etapes)
    corps = "".join(
        f'<tr><td>{e(x["etape"])}</td><td class="num">{x["executions"]}</td><td class="num">{nombre(x["taux_ok_pct"])} %</td>'
        f'<td class="num">{x["requetes_satisfaites"]} / {x["tentatives"]}</td><td class="num">{x["reponses_cache"]}</td>'
        f'<td class="num">{nombre(x["duree_moyenne_ms"])} ms</td><td class="num">{nombre(x["duree_max_ms"])} ms</td></tr>'
        for x in etapes)
    return (f'<div class="barres" role="img" aria-label="Durée moyenne de chaque collecteur">{barres}</div>'
            '<div class="scroll"><table><thead><tr><th>Collecteur</th><th class="num">Exécutions</th><th class="num">Réussite</th>'
            '<th class="num">Requêtes satisfaites</th><th class="num">Cache</th><th class="num">Durée moyenne</th>'
            f'<th class="num">Durée max.</th></tr></thead><tbody>{corps}</tbody></table></div>')


def qualite_geocodage() -> str:
    g = rapport()["geocodage"]
    corps = "".join(
        f'<tr><td>{e(l["saisie"]) or "<span class=note>(saisie vide)</span>"}</td>'
        f'<td>{e(", ".join(l["attendu"])) if l["attendu"] else "aucun lieu"}</td><td>{e(l["commune"]) if l["commune"] else "—"}</td>'
        f'<td class="num">{nombre(l["score"]) if l["score"] is not None else "—"}</td>'
        f'<td>{pill("juste", "go") if l["satisfaite"] else pill("fausse", "nogo")}</td>'
        f'<td>{pill("signalé incertain", "warn") if l["signalee_incertaine"] else ""}</td>'
        f'<td class="num">{nombre(l["duree_ms"])} ms</td></tr>' for l in g["detail"])
    return ('<div class="scroll"><table><thead><tr><th>Saisie</th><th>Commune attendue</th><th>Commune trouvée</th>'
            '<th class="num">Score IGN</th><th>Réponse</th><th>Alerte du site</th><th class="num">Durée</th></tr></thead>'
            f'<tbody>{corps}</tbody></table></div>')


def qualite_temps() -> str:
    r = rapport()
    lignes = [(f"Vue {k}", v) for k, v in r["temps_base"].items()] + [(f"Page {k}", v) for k, v in r["temps_pages"].items()]
    corps = "".join(f'<tr><td class="mono">{e(n)}</td><td class="num">{nombre(v["mediane_ms"])} ms</td>'
                    f'<td class="num">{nombre(v["max_ms"])} ms</td><td class="num">{v["repetitions"]}</td></tr>' for n, v in lignes)
    return ('<div class="scroll"><table><thead><tr><th>Requête ou page</th><th class="num">Médiane</th><th class="num">Maximum</th>'
            f'<th class="num">Répétitions</th></tr></thead><tbody>{corps}</tbody></table></div>'
            f'<p class="note">Taille de la base : {nombre(r["taille_base_ko"])} Ko pour 2 lieux. Mesures du {e(r["date"][:10])}.</p>')


# (fonction, nom affiché dans execution_collecteur, critères, source, ce que fait le calcul)
COLLECTEURS = [
    ("e1_poste_htb", "Postes électriques 225/400 kV (OpenStreetMap)", "E1", "OpenStreetMap (Overpass), 3 serveurs",
     "postes 225/400 kV dans 50 km ; distance au plus proche"),
    ("e5_carbone", "Intensité carbone (RTE éCO2mix)", "E5", "RTE éCO2mix (ODRE)", "moyenne du taux de CO₂ sur 12 mois"),
    ("connectivite_peeringdb", "IXP, réseaux et centres voisins (PeeringDB)", "C1, C2, T3", "PeeringDB",
     "IXP le plus proche ; réseaux et centres à moins de 50 km"),
    ("c4_cable", "Câbles sous-marins (TeleGeography)", "C4", "TeleGeography", "point d'atterrissement le plus proche"),
    ("c5_latence", "Latence vers une grande ville (INSEE)", "C5", "geo.api.gouv.fr (INSEE)",
     "ville de plus de 200 000 habitants la plus proche ; 1 ms pour 100 km"),
    ("f1_friches", "Friches (Cartofriches)", "F1", "Cartofriches (Cerema)", "plus grande friche de la commune"),
    ("f2_prix_foncier", "Prix des terrains (DVF)", "F2", "DVF (Cerema)", "médiane du prix au m² des terrains sur 5 ans"),
    ("f3_urbanisme", "Zonage du PLU (Géoportail de l'urbanisme)", "F3", "Géoportail de l'urbanisme",
     "zone du PLU au point ; règle sur le code de zone"),
    ("risques_georisques", "Risques naturels (Géorisques)", "F4, F5, F6", "Géorisques (3 appels)",
     "inondation, zone sismique, argiles"),
    ("t2_seveso", "Sites Seveso (Géorisques)", "T2", "Géorisques (installations classées)", "sites Seveso dans 2 km"),
    ("f7_free_cooling", "Refroidissement gratuit (Open-Meteo ERA5)", "F7", "Open-Meteo (ERA5)",
     "heures sous 18 °C sur 12 mois"),
    ("t1_chaleur", "Réseaux de chaleur (France Chaleur Urbaine)", "T1", "France Chaleur Urbaine",
     "distance au réseau, à courte portée seulement"),
]


def collecteurs_table() -> str:
    perf = {x["etape"]: x for x in rapport()["qualite_etapes"]}
    corps = []
    for fn, nom, crit, src, calcul in COLLECTEURS:
        p = perf.get(nom)
        mesure = (f'<td class="num">{nombre(p["taux_ok_pct"])} %</td><td class="num">{p["requetes_satisfaites"]} / {p["tentatives"]}</td>'
                  f'<td class="num">{nombre(round(p["duree_moyenne_ms"] / 1000, 1))} s</td>') if p else '<td></td><td></td><td></td>'
        corps.append(f'<tr><td class="mono">{e(fn)}</td><td class="nw">{e(crit)}</td><td>{e(src)}</td><td>{e(calcul)}</td>{mesure}</tr>')
    return ('<div class="scroll"><table><thead><tr><th>Fonction</th><th>Critères</th><th>Source</th><th>Calcul</th>'
            '<th class="num">Réussite</th><th class="num">Requêtes satisfaites</th><th class="num">Durée moyenne</th>'
            f'</tr></thead><tbody>{"".join(corps)}</tbody></table></div>')


def exemple_vue(sql: str, colonnes: list[str]) -> str:
    lignes = q(sql)
    tete = "".join(f'<th>{e(c)}</th>' for c in colonnes)
    corps = "".join("<tr>" + "".join(f'<td class="{"num" if isinstance(l[c], (int, float)) else ""}">'
                                     f'{e(l[c]) if l[c] is not None else "NULL"}</td>' for c in colonnes) + "</tr>"
                    for l in lignes)
    return f'<div class="scroll"><table><thead><tr>{tete}</tr></thead><tbody>{corps}</tbody></table></div>'


FRAGMENTS = {
    "er": lambda: svg("er"),
    "architecture": lambda: svg("architecture", dessin=True),
    "collecteur": lambda: svg("collecteur", dessin=True),
    "redondances_schema": lambda: svg("redondances"),
    "vues_schema": lambda: svg("vues"),
    "sequence": lambda: svg("sequence"),
    "taxo_resume": taxo_resume,
    "criteres_table": criteres_table,
    "taxonomie_complete": taxonomie_complete,
    "fiches_criteres": fiches_criteres,
    "bilan_criteres": bilan_criteres,
    "redondances_table": redondances_table,
    "redondance_source": redondance_source,
    "fiche_fos": fiche_fos,
    "qualite_resume": qualite_resume,
    "qualite_lieux": qualite_lieux,
    "qualite_etapes": qualite_etapes,
    "qualite_geocodage": qualite_geocodage,
    "qualite_temps": qualite_temps,
    "collecteurs_table": collecteurs_table,
    "exemple_taxonomie": lambda: exemple_vue(
        "SELECT sous_sous_famille_code, sous_sous_famille, category, critere_code, nature, discrimination "
        "FROM v_taxonomie WHERE famille_code = 'PWR' ORDER BY ordre",
        ["sous_sous_famille_code", "sous_sous_famille", "category", "critere_code", "nature", "discrimination"]),
    "exemple_qualite_lieu": lambda: exemple_vue(
        "SELECT reference, taux_remplissage_pct, confiance_moyenne, part_tracable_pct, etapes_ok, etapes_echec, "
        "requetes_satisfaites, tentatives, taux_requetes_satisfaites_pct, duree_collecte_s FROM v_qualite_lieu ORDER BY lieu_id",
        ["reference", "taux_remplissage_pct", "confiance_moyenne", "part_tracable_pct", "etapes_ok", "etapes_echec",
         "requetes_satisfaites", "tentatives", "taux_requetes_satisfaites_pct", "duree_collecte_s"]),
    "exemple_qualite_etape": lambda: exemple_vue(
        "SELECT etape, executions, taux_ok_pct, requetes_satisfaites, tentatives, duree_moyenne_ms "
        "FROM v_qualite_etape ORDER BY duree_moyenne_ms DESC LIMIT 4",
        ["etape", "executions", "taux_ok_pct", "requetes_satisfaites", "tentatives", "duree_moyenne_ms"]),
}


def main() -> None:
    for page in PAGES:
        f = ICI / page
        if not f.exists():
            continue
        texte = f.read_text(encoding="utf-8")
        noms = re.findall(r"<!--AUTO:([a-z_]+)-->", texte)
        for nom in noms:
            contenu = FRAGMENTS[nom]()
            texte = re.sub(rf"<!--AUTO:{nom}-->.*?<!--/AUTO:{nom}-->",
                           lambda m: f"<!--AUTO:{nom}-->{contenu}<!--/AUTO:{nom}-->", texte, flags=re.S)
        f.write_text(texte, encoding="utf-8")
        print(f"{page} : {len(noms)} zone(s) remplie(s)")


if __name__ == "__main__":
    main()
