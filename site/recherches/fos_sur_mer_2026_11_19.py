"""Recherche web faite le 19/11/2026 dans une session Claude pour Fos-sur-Mer (lieu n° 2).

Écrit recherches/fos-sur-mer_2026-11-19.json au format de l'outil enregistrer_collecte,
à importer avec : .venv\\Scripts\\python.exe importer_recherche.py 2 recherches/fos-sur-mer_2026-11-19.json
Les critères E4 (coût), F8 (sécheresse sur 5 ans) et T4 (emplois) n'ont pas été trouvés : ils restent manquants.
"""
import json
import pathlib


def M(code, v, txt, src, url, an, ext, est=False):
    return dict(critere_code=code, valeur=v, valeur_texte=txt, source_code=src, url=url, millesime=an,
                extrait=ext, est_estimation=est)


def P(ref, nom, porteur, commune, mw, ha, statut, an, src, url):
    # Aucune source ne donne l'adresse exacte des sites : latitude et longitude restent vides,
    # et l'import calcule la distance depuis le centre de la commune (géocodage IGN).
    return dict(reference=ref, nom=nom, porteur=porteur, commune=commune, latitude=None, longitude=None,
                distance_km=None, puissance_mw=mw, surface_ha=ha, statut=statut, annee_annonce=an,
                source_code=src, url=url)


def E(pref, typ, date, acteur, nom, pos, resume, ext, url, src, motifs):
    return dict(projet_reference=pref, type_evenement=typ, date_evenement=date, acteur_type=acteur, acteur_nom=nom,
                position=pos, resume=resume, extrait=ext, url=url, source_code=src, motifs=motifs)


CP_TELEHOUSE = "https://s3.fr-par.scw.cloud/strapi-uploads/CP_Recours_contre_le_data_center_des_pennes_mirabeau_docx_1a3b37f880.pdf"
SEGRO = "https://www.laquadrature.net/wp-content/uploads/sites/8/2025/03/Enquete-publique-Segro-Logistics-Le-Nuage-etait-sous-nos-pieds-.pdf"
AMP = "https://ampmetropole.fr/wp-content/uploads/2025/12/Innovation-et-ia-projets-territoriaux-JEUDI-10h-.pdf"

mesures = [
    M("E2_puissance", 600,
      "Capacité d'accueil du réseau actuel de la zone Fos-Berre : 600 MW, pouvant passer à 1 200 MW, pour environ "
      "4 400 MW de besoins industriels d'ici 2030. Capacité déjà très demandée.",
      "enquete_pub", "https://www.debatpublic.fr/sites/default/files/2025-12/SDDR-CA40-Industries-Mediterranee.pdf", 2025,
      "capacité d'accueil très limitée du réseau actuel : 600 MW, pouvant passer à 1200"),
    M("E3_delai", 3,
      "Lié à la ligne 400 kV Jonquières-Saint-Vincent – Fos (+4,4 GW) : premières installations visées en janvier 2029 ; "
      "RTE annonce 2035 au plus tôt en cas d'enfouissement total. Enquête d'utilité publique à l'automne 2026.",
      "presse", "https://www.connaissancedesenergies.org/afp/projet-controverse-de-ligne-tht-vers-fos-letat-lance-lenquete-dutilite-publique-261015",
      2026, "mettre les premières installations en service dès janvier 2029"),
    M("C3_fibre", 97.8, "8 449 locaux raccordables au 1er trimestre 2026 (agrégateur ZoneADSL, d'après les données Arcep)",
      "presse", "https://www.zoneadsl.com/couverture/bouches-du-rhone/fos-sur-mer-13270.html", 2026,
      "le taux d'éligibilité atteint 97,79 %"),
    M("T9_position_elus", 0,
      "Aucune prise de position publique du maire de Fos-sur-Mer sur les data centers trouvée. La Métropole admet leur "
      "implantation dans la ZIP de Fos sous conditions (foncier, énergie).",
      "presse", "https://madeinmarseille.net/actualite/provence/170087-apres-marseille-le-futur-des-data-centers-secrit-a-ouest-de-la-metropole/",
      2025, "un plan d'orientations stratégiques pour l'accueil des datacenters"),
    M("T10_regle_locale", 0,
      "Pas de moratoire trouvé pour Fos. La Métropole a voté des orientations pour un « accueil vertueux » des data "
      "centers (un cadre, pas une interdiction). La Ville de Marseille veut en réguler l'implantation, sans effet sur Fos.",
      "collectivites", AMP, 2025, "Orientations Stratégiques Territoriales pour l'Accueil Vertueux des Datacenters"),
    M("T11_tonalite_presse", 80,
      "Estimation sur un petit échantillon : sur 5 articles de 2026 trouvés sur les data centers de la métropole, 4 sont "
      "centrés sur la contestation (France 3, Marsactu, Politis, LADN) et 1 est positif (Made in Marseille, Phocea DC).",
      "estimation_ia",
      "https://france3-regions.franceinfo.fr/provence-alpes-cote-d-azur/bouches-du-rhone/marseille/vous-etes-deja-fortement-pollues-donc-un-peu-plus-un-peu-moins-un-projet-de-data-center-declenche-la-resistance-d-elus-et-de-riverains-3337127.html",
      2026, "un projet de data center déclenche la résistance d'élus et de riverains", True),
]

projets = [
    P("TELEHOUSE", "Campus Telehouse « Cézanne » (8 data centers)", "Telehouse", "Les Pennes-Mirabeau",
      48, 6, "autorise", 2025, "presse", CP_TELEHOUSE),
    P("MRS5", "Digital Realty MRS5 (ancien silo à sucre)", "Digital Realty", "Marseille", 22, None,
      "inconnu", 2023, "presse", "https://go2.digitalrealty.com/rs/087-YZJ-646/images/Infographic_Digital_Realty_2403_ MRS5_FR.pdf"),
    P("SEGRO", "Plateforme logistique et data center Segro (Marseille 16e)", "Segro", "Marseille", None,
      None, "inconnu", 2024, "petitions", SEGRO),
    P("MRS6", "Digital Realty MRS6 (ancien entrepôt Decathlon)", "Digital Realty", "Bouc-Bel-Air", None,
      2.6, "autorise", 2025, "presse", "https://www.ladn.eu/?p=720569"),
    P("DLR-OUEST", "Projet Digital Realty à l'ouest de la Métropole (zone Fos-Berre), 1re phase prévue en 2028",
      "Digital Realty", None, None, None, "annonce", 2025, "enquete_pub",
      "https://www.debatpublic.fr/sites/default/files/2025-07/FBP-CA102-Digital-Realty.pdf"),
]

evenements = [
    E("TELEHOUSE", "recours_contentieux", "2026-07-28", "association", "FNE 13, Data for Good, deux CIQ et des riverains",
      "opposition", "Recours environnemental contre l'autorisation préfectorale d'exploiter le campus.",
      "puissance commerciale de 48 mégawatts", CP_TELEHOUSE, "presse", ["risque", "eau", "electricite"]),
    E("TELEHOUSE", "recours_contentieux", None, "association", "MNLE 13 et des riverains", "opposition",
      "Second recours contre le projet, porté par une autre association et des habitants.", "",
      "https://www.datacenterdynamics.com/en/news/change-of-mayor-prompts-appeal-against-data-center-planned-in-provence-france/",
      "presse", ["risque"]),
    E("TELEHOUSE", "prise_position_elu", "2026-04-30", "elus", "Romain Amaro, nouveau maire", "reserve",
      "Le nouveau maire, qui hérite d'un permis signé par son prédécesseur, évoque son retrait ; la commune veut "
      "renégocier avec Telehouse après le recours.", "",
      "https://www.pennes-mirabeau.org/images/pdf/ville/delib2026/04b/pv.pdf", "collectivites", ["concertation"]),
    E("MRS5", "avis_autorite_env", "2024-04-04", "etat", "MRAe PACA", "neutre",
      "Avis délibéré de l'autorité environnementale sur l'étude d'impact de MRS5 (conclusions non lues ici).", "",
      "https://www.mrae.developpement-durable.gouv.fr/IMG/pdf/2024appaca16.pdf", "autorite_env", []),
    E("MRS5", "manifestation", None, "association", "Le Nuage était sous nos pieds", "opposition",
      "Le collectif marseillais s'oppose au projet et dénonce les conflits d'usage pour l'eau, l'électricité et le foncier.", "",
      "https://www.banquedesterritoires.fr/datacenters-et-impact-environnemental-la-contestation-sancre-marseille", "presse",
      ["eau", "electricite", "artificialisation"]),
    E(None, "deliberation", None, "elus", "Conseil municipal de Marseille", "reserve",
      "La Ville de Marseille a voté le souhait d'encadrer l'implantation des data centers et des câbles sous-marins.", "",
      "https://madeinmarseille.net/actualite/provence/147254-marseille-veut-reguler-implantation-des-cables-sous-marins-et-data-centers/",
      "presse", ["artificialisation", "concertation"]),
    E("SEGRO", "petition", "2024-02-26", "association", "Le Nuage était sous nos pieds", "opposition",
      "Contribution d'opposition à l'enquête publique, qui critique une enquête d'un mois peu annoncée.", "",
      SEGRO, "petitions", ["concertation"]),
    E("MRS6", "article_presse", None, "riverains", None, "opposition",
      "La contestation locale s'organise contre les projets de la métropole, dont celui de Bouc-Bel-Air.", "",
      "https://www.ladn.eu/?p=720569", "presse", ["bruit", "artificialisation"]),
    E(None, "regle_locale", "2025-06-30", "elus", "Métropole Aix-Marseille-Provence", "neutre",
      "Vote des orientations pour l'« accueil vertueux » des data centers, qui admettent la ZIP de Fos sous conditions "
      "de foncier et d'énergie.", "", AMP, "collectivites", []),
    E(None, "petition", None, "riverains", "Collectif THT 13/30", "opposition",
      "44 000 signatures contre la ligne aérienne 400 kV vers Fos, dont dépend la puissance disponible (ce n'est pas "
      "un data center).", "Malgré 44 000 signatures et l'opposition des élus",
      "https://www.les-energies-renouvelables.eu/article/actualites/energies/malgre-44-000-signatures-et-lopposition-des-elus-l-etat-avance-sur-sa-ligne-electrique-en-camargue-1347/",
      "presse", ["paysage", "electricite"]),
]

if __name__ == "__main__":
    sortie = pathlib.Path(__file__).with_name("fos-sur-mer_2026-11-19.json")
    sortie.write_text(json.dumps({"mesures": mesures, "projets_voisins": projets, "evenements": evenements},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print(sortie, [(p["reference"], p["distance_km"]) for p in projets])
