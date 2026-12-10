-- =====================================================================
--  Base de données « Où installer un centre de données hyperscale ? »
--  Cible : PostgreSQL 15+ (JSONB). PostGIS est optionnel (voir fin).
--  Projet Mohamed · Timothée — critères tirés du support du 5 nov. 2026
--
--  Rôle de la base : rassembler, pour un lieu, toutes les données des critères
--  de localisation, avec leur source, leur date et un indice de confiance.
--  La base ne décide pas : c'est l'humain qui juge si le site convient.
--
--  Organisation en 4 blocs :
--    A. Référentiel : taxonomie, critères, sources, redondances (écrit par l'équipe)
--    B. Collecte    : lieux, collectes brutes (JSONB), mesures, acceptabilité (écrit par le site)
--    C. Lecture     : vues qui présentent la fiche d'un lieu à l'humain
--    Q. Qualité     : trace de chaque exécution, vues de qualité de la base
--    D. Exemple     : un lieu rempli
-- =====================================================================

-- ---------------------------------------------------------------------
-- A. RÉFÉRENTIEL
-- ---------------------------------------------------------------------

-- Taxonomie des critères sur trois niveaux : famille > sous-famille > sous-sous-famille.
-- Le code est une clé universelle en anglais (ex. 'PWR.GRID.CAPACITY'), indépendante
-- des sources françaises : elle permet de comparer avec une étude menée dans un autre pays.
CREATE TABLE taxon (
    code            TEXT PRIMARY KEY,          -- 'PWR', 'PWR.GRID', 'PWR.GRID.CAPACITY'
    parent_code     TEXT REFERENCES taxon(code), -- NULL pour une famille
    niveau          INTEGER NOT NULL CHECK (niveau IN (1, 2, 3)),
    ordre           INTEGER NOT NULL,
    libelle_fr      TEXT NOT NULL,
    label_en        TEXT NOT NULL,
    description     TEXT
);

CREATE TABLE critere (
    code            TEXT PRIMARY KEY,          -- ex. 'E2_puissance'
    taxon_code      TEXT NOT NULL REFERENCES taxon(code), -- toujours une sous-sous-famille (niveau 3)
    libelle         TEXT NOT NULL,
    indicateur      TEXT NOT NULL,             -- ce que l'on mesure exactement
    unite           TEXT NOT NULL,             -- la collecte convertit toujours dans cette unité
    maille          TEXT NOT NULL,             -- 'point', 'commune', 'region', 'France'...
    ordre           INTEGER NOT NULL,          -- ordre d'affichage dans la fiche
    repere          TEXT,                      -- ordre de grandeur pour un hyperscale, à titre d'information
    libelle_en      TEXT NOT NULL,             -- taxonomie universelle : nom et indicateur en anglais
    indicateur_en   TEXT NOT NULL,
    question        TEXT NOT NULL,             -- la question à laquelle le critère répond pour l'humain
    nature          TEXT NOT NULL CHECK (nature IN ('condition', 'comparaison', 'contexte')),
                                               -- condition : peut rendre le projet impossible ou très long
                                               -- comparaison : sert à départager des sites ; contexte : éclaire sans départager
    discrimination  TEXT NOT NULL CHECK (discrimination IN ('forte', 'moyenne', 'faible', 'nulle')),
                                               -- à quel point la valeur varie d'un site français à l'autre
    limite          TEXT NOT NULL              -- ce que le critère ne dit pas
);

CREATE TABLE source (
    code            TEXT PRIMARY KEY,          -- 'georisques', 'peeringdb', ...
    nom             TEXT NOT NULL,
    organisme       TEXT,
    type_acces      TEXT NOT NULL CHECK (type_acces IN
                    ('api', 'fichier_open_data', 'page_web', 'presse', 'etude_manuelle', 'estimation_ia')),
    url             TEXT,
    licence         TEXT,
    fiabilite       NUMERIC(3,2) NOT NULL CHECK (fiabilite BETWEEN 0 AND 1)
);

-- Quelle(s) source(s) l'agent doit interroger pour chaque critère, dans quel ordre.
CREATE TABLE critere_source (
    critere_code    TEXT NOT NULL REFERENCES critere(code),
    source_code     TEXT NOT NULL REFERENCES source(code),
    priorite        INTEGER NOT NULL DEFAULT 1, -- 1 = source principale, 2 = repli...
    methode         TEXT NOT NULL,              -- consigne courte pour l'agent
    PRIMARY KEY (critere_code, source_code)
);

-- Redondances et liens entre critères : ce qu'un critère apprend déjà d'un autre.
-- Sert à ne pas compter deux fois la même information quand l'humain compare des sites.
CREATE TABLE critere_relation (
    critere_a       TEXT NOT NULL REFERENCES critere(code),
    critere_b       TEXT NOT NULL REFERENCES critere(code),
    type_relation   TEXT NOT NULL CHECK (type_relation IN
                    ('indirect',        -- A est un indicateur indirect de B
                     'dependant',       -- B dépend directement de A
                     'inclus',          -- ce que compte A est en partie compté dans B
                     'derive',          -- A et B sont calculés à partir des mêmes données
                     'correle',         -- A et B varient ensemble d'un site à l'autre
                     'complementaire')),-- à lire ensemble, sans redondance
    force           TEXT NOT NULL CHECK (force IN ('forte', 'moyenne', 'faible')),
    explication     TEXT NOT NULL,
    recommandation  TEXT NOT NULL,
    PRIMARY KEY (critere_a, critere_b),
    CHECK (critere_a <> critere_b)
);

-- ---------------------------------------------------------------------
-- B. COLLECTE (écrit par l'agent IA)
-- ---------------------------------------------------------------------

-- Un lieu = une demande de l'utilisateur sur le site.
CREATE TABLE lieu (
    id              INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    reference       TEXT UNIQUE NOT NULL,      -- identifiant lisible
    libelle_saisi   TEXT NOT NULL,             -- texte tapé par l'utilisateur
    commune_insee   TEXT,                      -- code INSEE, ex. '13039'
    commune         TEXT,
    departement     TEXT,
    region          TEXT,
    latitude        NUMERIC(9,6),
    longitude       NUMERIC(9,6),
    rayon_km        NUMERIC DEFAULT 5,         -- zone de recherche autour du point
    statut          TEXT NOT NULL DEFAULT 'en_collecte'
                    CHECK (statut IN ('en_collecte', 'collecte_terminee', 'relu')),
    cree_le         TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Trace brute de chaque appel de l'agent : la partie « JSON » de la base hybride.
CREATE TABLE collecte (
    id              INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    lieu_id         INTEGER NOT NULL REFERENCES lieu(id) ON DELETE CASCADE,
    source_code     TEXT NOT NULL REFERENCES source(code),
    url             TEXT NOT NULL,             -- requête ou page exacte
    collecte_le     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    statut_http     INTEGER,
    reponse         JSONB,                     -- réponse d'API ou extrait structuré par le LLM
    extrait_texte   TEXT                       -- passage cité (page web, presse, PDF)
);

-- Une valeur d'indicateur pour un lieu : la partie « SQL », comparable d'un lieu à l'autre.
CREATE TABLE mesure (
    id              INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    lieu_id         INTEGER NOT NULL REFERENCES lieu(id) ON DELETE CASCADE,
    critere_code    TEXT NOT NULL REFERENCES critere(code),
    valeur          NUMERIC,                   -- toujours dans l'unité du critère
    valeur_texte    TEXT,                      -- précision lisible (ex. « zone PPRI bleue »)
    source_code     TEXT NOT NULL REFERENCES source(code),
    collecte_id     INTEGER REFERENCES collecte(id),
    methode         TEXT NOT NULL CHECK (methode IN
                    ('api_officielle', 'calcul_geo', 'extraction_llm', 'estimation', 'saisie_manuelle', 'agregation')),
    millesime       INTEGER,                   -- année à laquelle la donnée se rapporte
    collecte_le     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    confiance       NUMERIC(3,2) NOT NULL CHECK (confiance BETWEEN 0 AND 1),
    retenue         BOOLEAN NOT NULL DEFAULT TRUE, -- la valeur affichée à l'humain
    commentaire     TEXT,
    verifie_par     TEXT,                      -- relecture humaine : qui a vérifié la valeur…
    verifie_le      TIMESTAMPTZ,               -- … quand (NULL = pas encore relue)…
    verifie_resultat TEXT CHECK (verifie_resultat IN ('juste', 'approximative', 'fausse'))
                                               -- … et avec quel résultat (mesure de l'exactitude)
);
-- Au plus une valeur retenue par lieu et par critère (les autres restent en historique).
CREATE UNIQUE INDEX mesure_une_retenue ON mesure (lieu_id, critere_code) WHERE retenue;

-- ---------------------------------------------------------------------
-- B bis. ACCEPTABILITÉ : le détail derrière les indicateurs T5 à T11
-- ---------------------------------------------------------------------
-- L'acceptabilité ne se résume pas à un chiffre. L'agent enregistre d'abord chaque
-- projet de centre voisin, puis chaque événement trouvé (recours, avis, pétition,
-- délibération, article...), avec sa source et une courte citation. Les indicateurs
-- T5 à T8 sont ensuite comptés à partir de ces lignes (vue v_acceptabilite).
-- Consigne de collecte : rayon de 50 km, 5 dernières années.

-- Raisons invoquées par les opposants ou les soutiens.
CREATE TABLE motif (
    code        TEXT PRIMARY KEY,
    libelle     TEXT NOT NULL
);

-- Projets de centres de données (ou ICPE comparables) autour du lieu.
CREATE TABLE projet_voisin (
    id              INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    lieu_id         INTEGER NOT NULL REFERENCES lieu(id) ON DELETE CASCADE,
    reference       TEXT NOT NULL,             -- unique pour un lieu (contrainte en fin de table)
    nom             TEXT NOT NULL,
    porteur         TEXT,
    commune         TEXT,
    latitude        NUMERIC(9,6),              -- emplacement du projet, pour recalculer la distance
    longitude       NUMERIC(9,6),
    distance_km     NUMERIC,                   -- calculée à partir des coordonnées quand elles sont connues
    puissance_mw    NUMERIC,
    surface_ha      NUMERIC,
    statut          TEXT NOT NULL CHECK (statut IN
                    ('annonce', 'en_instruction', 'autorise', 'en_service',
                     'refuse', 'abandonne', 'annule_justice', 'inconnu')),
    annee_annonce   INTEGER,
    source_code     TEXT NOT NULL REFERENCES source(code),
    url             TEXT,
    confiance       NUMERIC(3,2) NOT NULL CHECK (confiance BETWEEN 0 AND 1),
    UNIQUE (lieu_id, reference)
);

-- Un fait daté et sourcé qui renseigne sur l'acceptabilité.
CREATE TABLE evenement_acceptabilite (
    id              INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    lieu_id         INTEGER NOT NULL REFERENCES lieu(id) ON DELETE CASCADE,
    reference       TEXT NOT NULL,             -- unique pour un lieu (contrainte en fin de table)
    projet_id       INTEGER REFERENCES projet_voisin(id) ON DELETE CASCADE, -- NULL = sujet général (moratoire, débat local)
    type_evenement  TEXT NOT NULL CHECK (type_evenement IN
                    ('recours_contentieux', 'decision_justice', 'avis_enquete_publique', 'avis_autorite_env',
                     'deliberation', 'prise_position_elu', 'petition', 'manifestation',
                     'article_presse', 'refus_permis', 'abandon_projet', 'regle_locale')),
    date_evenement  DATE,
    acteur_type     TEXT CHECK (acteur_type IN
                    ('riverains', 'association', 'elus', 'etat', 'porteur', 'presse', 'juge')),
    acteur_nom      TEXT,
    position        TEXT NOT NULL CHECK (position IN ('opposition', 'reserve', 'soutien', 'neutre')),
    resume          TEXT NOT NULL,             -- une phrase rédigée par l'agent
    extrait         TEXT,                      -- courte citation de la source (une ou deux phrases)
    url             TEXT NOT NULL,             -- pas d'événement sans lien vérifiable
    source_code     TEXT NOT NULL REFERENCES source(code),
    collecte_id     INTEGER REFERENCES collecte(id),
    confiance       NUMERIC(3,2) NOT NULL CHECK (confiance BETWEEN 0 AND 1),
    verifie_par     TEXT,                      -- relecture humaine (position, motifs, date)
    verifie_le      TIMESTAMPTZ,
    UNIQUE (lieu_id, reference)
);

CREATE TABLE evenement_motif (
    evenement_id    INTEGER NOT NULL REFERENCES evenement_acceptabilite(id) ON DELETE CASCADE,
    motif_code      TEXT NOT NULL REFERENCES motif(code),
    PRIMARY KEY (evenement_id, motif_code)
);

-- ---------------------------------------------------------------------
-- C. LECTURE PAR L'HUMAIN
-- ---------------------------------------------------------------------

-- La fiche d'un lieu : une ligne par critère, même si la donnée manque.
CREATE VIEW v_fiche_lieu AS
SELECT l.id AS lieu_id, l.reference,
       t1.ordre AS ordre_famille, t1.libelle_fr AS famille,
       t2.libelle_fr AS sous_famille, t3.libelle_fr AS sous_sous_famille, c.taxon_code,
       c.ordre, c.code AS critere_code, c.libelle AS critere, c.indicateur, c.unite, c.repere,
       c.nature, c.discrimination,
       m.valeur, m.valeur_texte,
       s.nom AS source, m.methode, m.millesime, m.collecte_le, m.confiance,
       col.url AS preuve_url,
       CASE
         WHEN m.id IS NULL      THEN 'manquant'
         WHEN m.confiance < 0.5 THEN 'à vérifier'
         ELSE 'renseigné'
       END AS etat
FROM lieu l
CROSS JOIN critere c
JOIN taxon t3 ON t3.code = c.taxon_code       -- sous-sous-famille
JOIN taxon t2 ON t2.code = t3.parent_code     -- sous-famille
JOIN taxon t1 ON t1.code = t2.parent_code     -- famille
LEFT JOIN mesure m   ON m.lieu_id = l.id AND m.critere_code = c.code AND m.retenue
LEFT JOIN source s   ON s.code = m.source_code
LEFT JOIN collecte col ON col.id = m.collecte_id;

-- L'état de la collecte : dit à l'humain si la fiche est complète, pas si le site est bon.
CREATE VIEW v_etat_collecte AS
SELECT lieu_id, reference,
       COUNT(*)                                              AS nb_criteres,
       SUM(CASE WHEN etat = 'renseigné'  THEN 1 ELSE 0 END)  AS nb_renseignes,
       SUM(CASE WHEN etat = 'à vérifier' THEN 1 ELSE 0 END)  AS nb_a_verifier,
       SUM(CASE WHEN etat = 'manquant'   THEN 1 ELSE 0 END)  AS nb_manquants,
       ROUND(AVG(confiance), 2)                              AS confiance_moyenne
FROM v_fiche_lieu
GROUP BY lieu_id, reference;

-- Comptages d'acceptabilité calculés à partir des événements (sources de T5 à T8).
CREATE VIEW v_acceptabilite AS
SELECT l.id AS lieu_id, l.reference,
       (SELECT COUNT(*) FROM projet_voisin p WHERE p.lieu_id = l.id)                       AS nb_projets_voisins,
       (SELECT COUNT(DISTINCT e.projet_id) FROM evenement_acceptabilite e
         WHERE e.lieu_id = l.id AND e.position = 'opposition' AND e.projet_id IS NOT NULL) AS t5_projets_contestes,
       (SELECT COUNT(*) FROM projet_voisin p
         WHERE p.lieu_id = l.id AND p.statut IN ('refuse', 'abandonne', 'annule_justice')) AS t6_projets_bloques,
       (SELECT COUNT(*) FROM evenement_acceptabilite e
         WHERE e.lieu_id = l.id AND e.type_evenement = 'recours_contentieux')              AS t7_recours,
       (SELECT COUNT(*) FROM evenement_acceptabilite e
         WHERE e.lieu_id = l.id AND e.type_evenement IN ('avis_enquete_publique', 'avis_autorite_env')
           AND e.position IN ('opposition', 'reserve'))                                    AS t8_avis_defavorables
FROM lieu l;

-- Les raisons les plus invoquées contre (ou pour) les projets autour du lieu.
CREATE VIEW v_motifs_acceptabilite AS
SELECT e.lieu_id, mo.libelle AS motif,
       SUM(CASE WHEN e.position IN ('opposition', 'reserve') THEN 1 ELSE 0 END) AS nb_contre,
       SUM(CASE WHEN e.position = 'soutien' THEN 1 ELSE 0 END)                  AS nb_pour
FROM evenement_acceptabilite e
JOIN evenement_motif em ON em.evenement_id = e.id
JOIN motif mo ON mo.code = em.motif_code
GROUP BY e.lieu_id, mo.libelle;

-- La taxonomie complète, une ligne par critère, en français et en anglais.
CREATE VIEW v_taxonomie AS
SELECT t1.ordre AS ordre_famille, c.ordre,
       t1.code AS famille_code, t1.libelle_fr AS famille, t1.label_en AS family,
       t2.code AS sous_famille_code, t2.libelle_fr AS sous_famille, t2.label_en AS subfamily,
       t3.code AS sous_sous_famille_code, t3.libelle_fr AS sous_sous_famille, t3.label_en AS category,
       c.code AS critere_code, c.libelle AS critere, c.libelle_en AS criterion,
       c.nature, c.discrimination, c.maille
FROM critere c
JOIN taxon t3 ON t3.code = c.taxon_code
JOIN taxon t2 ON t2.code = t3.parent_code
JOIN taxon t1 ON t1.code = t2.parent_code;

-- Critères qui dépendent de la même source principale : si elle tombe, ils manquent ensemble.
CREATE VIEW v_redondance_source AS
SELECT a.source_code, a.critere_code AS critere_a, b.critere_code AS critere_b
FROM critere_source a
JOIN critere_source b ON b.source_code = a.source_code AND a.critere_code < b.critere_code
WHERE a.priorite = 1 AND b.priorite = 1;

-- ---------------------------------------------------------------------
-- A bis. CONTENU DU RÉFÉRENTIEL (d'après le PowerPoint)
-- ---------------------------------------------------------------------

-- code, parent, niveau, ordre, libellé français, libellé anglais (taxonomie universelle)
INSERT INTO taxon (code, parent_code, niveau, ordre, libelle_fr, label_en) VALUES
 ('PWR',                     NULL,             1, 1, 'Énergie',                          'Power'),
 ('PWR.GRID',                'PWR',            2, 1, 'Raccordement au réseau électrique', 'Grid connection'),
 ('PWR.GRID.ACCESS',         'PWR.GRID',       3, 1, 'Accès au réseau de transport',     'Transmission access'),
 ('PWR.GRID.CAPACITY',       'PWR.GRID',       3, 2, 'Capacité disponible',              'Available capacity'),
 ('PWR.GRID.LEADTIME',       'PWR.GRID',       3, 3, 'Délai de raccordement',            'Connection lead time'),
 ('PWR.SUPPLY',              'PWR',            2, 2, 'Approvisionnement',                'Power supply'),
 ('PWR.SUPPLY.COST',         'PWR.SUPPLY',     3, 1, 'Coût de l''électricité',           'Power cost'),
 ('PWR.SUPPLY.CARBON',       'PWR.SUPPLY',     3, 2, 'Contenu carbone',                  'Carbon intensity'),
 ('NET',                     NULL,             1, 2, 'Connectivité numérique',           'Connectivity'),
 ('NET.INTERCO',             'NET',            2, 1, 'Interconnexion',                   'Interconnection'),
 ('NET.INTERCO.IXP',         'NET.INTERCO',    3, 1, 'Point d''échange internet',        'Internet exchange access'),
 ('NET.INTERCO.CARRIERS',    'NET.INTERCO',    3, 2, 'Diversité des opérateurs',         'Carrier diversity'),
 ('NET.TRANSPORT',           'NET',            2, 2, 'Infrastructure de transport',      'Transport infrastructure'),
 ('NET.TRANSPORT.FIBRE',     'NET.TRANSPORT',  3, 1, 'Fibre terrestre',                  'Terrestrial fibre'),
 ('NET.TRANSPORT.SUBSEA',    'NET.TRANSPORT',  3, 2, 'Câbles sous-marins',               'Subsea cables'),
 ('NET.PERF',                'NET',            2, 3, 'Performance du réseau',            'Network performance'),
 ('NET.PERF.LATENCY',        'NET.PERF',       3, 1, 'Latence vers les utilisateurs',    'Latency to demand'),
 ('LND',                     NULL,             1, 3, 'Foncier et urbanisme',             'Land and permitting'),
 ('LND.PLOT',                'LND',            2, 1, 'Terrain',                          'Plot'),
 ('LND.PLOT.SIZE',           'LND.PLOT',       3, 1, 'Surface disponible',               'Available area'),
 ('LND.PLOT.PRICE',          'LND.PLOT',       3, 2, 'Prix du foncier',                  'Land price'),
 ('LND.ZONING',              'LND',            2, 2, 'Urbanisme',                        'Zoning'),
 ('LND.ZONING.COMPAT',       'LND.ZONING',     3, 1, 'Compatibilité du zonage',          'Zoning compatibility'),
 ('ENV',                     NULL,             1, 4, 'Environnement physique',           'Physical environment'),
 ('ENV.HAZARD',              'ENV',            2, 1, 'Risques naturels',                 'Natural hazards'),
 ('ENV.HAZARD.FLOOD',        'ENV.HAZARD',     3, 1, 'Inondation',                       'Flood'),
 ('ENV.HAZARD.SEISMIC',      'ENV.HAZARD',     3, 2, 'Séisme',                           'Seismic'),
 ('ENV.HAZARD.GROUND',       'ENV.HAZARD',     3, 3, 'Stabilité des sols',               'Ground stability'),
 ('ENV.INDUSTRIAL',          'ENV',            2, 2, 'Risques technologiques',           'Industrial hazards'),
 ('ENV.INDUSTRIAL.MAJOR',    'ENV.INDUSTRIAL', 3, 1, 'Sites à risque d''accident majeur', 'Major-accident sites'),
 ('ENV.CLIMATE',             'ENV',            2, 3, 'Climat',                           'Climate'),
 ('ENV.CLIMATE.COOLING',     'ENV.CLIMATE',    3, 1, 'Refroidissement naturel',          'Free cooling'),
 ('ENV.WATER',               'ENV',            2, 4, 'Eau',                              'Water'),
 ('ENV.WATER.STRESS',        'ENV.WATER',      3, 1, 'Tension sur la ressource',         'Water stress'),
 ('ECO',                     NULL,             1, 5, 'Écosystème territorial',           'Local ecosystem'),
 ('ECO.CLUSTER',             'ECO',            2, 1, 'Filière numérique',                'Digital cluster'),
 ('ECO.CLUSTER.DC',          'ECO.CLUSTER',    3, 1, 'Centres de données existants',     'Existing data centres'),
 ('ECO.LABOUR',              'ECO',            2, 2, 'Emploi',                           'Labour'),
 ('ECO.LABOUR.TECH',         'ECO.LABOUR',     3, 1, 'Compétences techniques',           'Technical workforce'),
 ('ECO.HEAT',                'ECO',            2, 3, 'Chaleur fatale',                   'Waste heat'),
 ('ECO.HEAT.NETWORK',        'ECO.HEAT',       3, 1, 'Réseau de chaleur',                'District heating'),
 ('GOV',                     NULL,             1, 6, 'Gouvernance et acceptabilité',     'Governance and social licence'),
 ('GOV.POLICY',              'GOV',            2, 1, 'Cadre politique local',            'Local policy'),
 ('GOV.POLICY.RULES',        'GOV.POLICY',     3, 1, 'Règles locales',                   'Local rules'),
 ('GOV.POLICY.STANCE',       'GOV.POLICY',     3, 2, 'Position des élus',                'Officials'' stance'),
 ('GOV.OPPOSITION',          'GOV',            2, 2, 'Contestation',                     'Opposition'),
 ('GOV.OPPOSITION.PROJECTS', 'GOV.OPPOSITION', 3, 1, 'Projets contestés ou bloqués',     'Contested or blocked projects'),
 ('GOV.OPPOSITION.FORMAL',   'GOV.OPPOSITION', 3, 2, 'Procédures formelles',             'Formal objections'),
 ('GOV.OPINION',             'GOV',            2, 3, 'Opinion publique',                 'Public opinion'),
 ('GOV.OPINION.MEDIA',       'GOV.OPINION',    3, 1, 'Tonalité médiatique',              'Media sentiment');

-- Les 29 critères, rangés dans la taxonomie. Pour chacun : ce qu'il mesure, en français et en anglais,
-- la question qu'il éclaire, sa nature, son pouvoir de distinction entre sites français et sa limite.
INSERT INTO critere (code, taxon_code, libelle, indicateur, unite, maille, ordre, repere,
                     libelle_en, indicateur_en, question, nature, discrimination, limite) VALUES
 ('E1_dist_poste', 'PWR.GRID.ACCESS', 'Proximité du réseau', 'Distance au poste 225 ou 400 kV le plus proche', 'km', 'point', 1, NULL,
  'Grid proximity', 'Distance to the nearest extra-high-voltage substation (225 kV or more)',
  'Le site est-il proche du réseau de transport capable d''alimenter un hyperscale ?', 'comparaison', 'forte',
  'Indicateur indirect : un poste proche peut être saturé, la distance ne dit rien de la puissance disponible (E2). Postes tirés d''OpenStreetMap, sans garantie d''exhaustivité.'),
 ('E2_puissance', 'PWR.GRID.CAPACITY', 'Capacité disponible', 'Puissance raccordable au poste', 'MW', 'point', 2, 'La plupart des projets demandent 100 à 200 MW (RTE, 2026)',
  'Available power', 'Power that can be connected at the substation',
  'Le réseau peut-il fournir les 100 à 200 MW d''un hyperscale ?', 'condition', 'forte',
  'Rarement publiée pour un consommateur ; les chiffres trouvés portent souvent sur toute une zone et non sur un poste. Seule une étude de raccordement RTE fait foi.'),
 ('E3_delai', 'PWR.GRID.LEADTIME', 'Délai', 'Délai de raccordement estimé', 'ans', 'point', 3, '2 à 7 ans aujourd''hui',
  'Connection lead time', 'Estimated time to grid connection',
  'Dans combien de temps le site peut-il être alimenté ?', 'condition', 'forte',
  'Estimation tirée des annonces de RTE et de la presse ; dépend des renforcements du réseau prévus et des recours contre eux.'),
 ('E4_cout', 'PWR.SUPPLY.COST', 'Coût', 'Prix de l''électricité + TURPE', '€/MWh', 'region', 4, NULL,
  'Power cost', 'Electricity price including network tariff',
  'Combien coûtera l''électricité consommée ?', 'comparaison', 'faible',
  'Le tarif d''acheminement (TURPE) est le même partout en France ; l''écart entre sites tient surtout aux contrats négociés, qui ne sont pas publics.'),
 ('E5_carbone', 'PWR.SUPPLY.CARBON', 'Carbone', 'Intensité carbone moyenne du mix électrique (12 derniers mois)', 'gCO2/kWh', 'France', 5, NULL,
  'Carbon intensity', 'Average carbon intensity of the national grid mix (last 12 months)',
  'Quelle est l''empreinte carbone de l''électricité consommée ?', 'contexte', 'nulle',
  'Moyenne nationale : même valeur pour tous les sites français. Utile pour comparer la France à un autre pays, pas deux sites français entre eux.'),
 ('C1_dist_ixp', 'NET.INTERCO.IXP', 'Points d''échange', 'Distance à l''IXP le plus proche', 'km', 'point', 6, NULL,
  'Internet exchange', 'Distance to the nearest internet exchange point (IXP)',
  'À quelle distance est le point d''échange internet le plus proche ?', 'comparaison', 'moyenne',
  'Tiré de PeeringDB, base déclarative ; les IXP sont concentrés dans quelques grandes villes.'),
 ('C2_nb_reseaux', 'NET.INTERCO.CARRIERS', 'Opérateurs présents', 'Réseaux présents dans les centres à moins de 50 km', 'nombre', 'point', 7, NULL,
  'Carrier presence', 'Networks present in data centres within 50 km',
  'Combien d''opérateurs réseau sont présents à proximité ?', 'comparaison', 'moyenne',
  'Somme centre par centre : un opérateur présent dans deux centres compte deux fois. Dépend des déclarations volontaires dans PeeringDB.'),
 ('C3_fibre', 'NET.TRANSPORT.FIBRE', 'Fibre', 'Locaux raccordables FttH de la commune', '%', 'commune', 8, NULL,
  'Fibre coverage', 'Premises passed by fibre-to-the-home in the municipality',
  'La commune est-elle desservie par la fibre ?', 'contexte', 'faible',
  'Mesure la fibre grand public ; un hyperscale se raccorde par des liaisons dédiées. Presque toutes les communes candidates dépassent 90 %.'),
 ('C4_dist_cable', 'NET.TRANSPORT.SUBSEA', 'Câbles sous-marins', 'Distance au point d''atterrissement le plus proche', 'km', 'point', 9, NULL,
  'Subsea cables', 'Distance to the nearest subsea cable landing station',
  'Le site est-il proche d''une arrivée de câble sous-marin ?', 'comparaison', 'moyenne',
  'Distance à vol d''oiseau ; compte surtout pour les sites côtiers et les hubs internationaux comme Marseille.'),
 ('C5_latence', 'NET.PERF.LATENCY', 'Latence', 'Latence aller-retour estimée vers la commune de plus de 200 000 habitants la plus proche', 'ms', 'point', 10, NULL,
  'Latency', 'Estimated round-trip latency to the nearest city above 200,000 inhabitants',
  'Quel délai de transmission vers la grande ville la plus proche ?', 'comparaison', 'faible',
  'Latence théorique (1 ms pour 100 km de fibre) vers une seule ville ; en France métropolitaine, presque tous les sites sont à moins de 3 ms d''une grande ville.'),
 ('F1_surface', 'LND.PLOT.SIZE', 'Foncier (surface)', 'Plus grande friche recensée dans la commune (unité foncière)', 'ha', 'commune', 11, 'Les projets franciliens dépassent souvent 10 ha (Institut Paris Région, 2026)',
  'Available land', 'Largest brownfield site recorded in the municipality',
  'Existe-t-il une grande friche réutilisable dans la commune ?', 'condition', 'forte',
  'Mesurée à l''échelle de la commune, pas au point saisi ; Cartofriches ne recense pas tous les terrains libres (zones d''activités non bâties).'),
 ('F2_prix_foncier', 'LND.PLOT.PRICE', 'Foncier (prix)', 'Prix médian des terrains à bâtir ou artificialisés vendus (5 ans)', '€/m²', 'commune', 12, NULL,
  'Land price', 'Median price of developable land sold (5 years)',
  'Combien coûte le terrain ?', 'comparaison', 'forte',
  'Médiane de toutes les ventes de terrains de la commune, toutes tailles confondues ; peu de ventes dans les petites communes.'),
 ('F3_urbanisme', 'LND.ZONING.COMPAT', 'Urbanisme', 'Compatibilité PLU (0 non, 1 sous condition, 2 oui) et contrainte ZAN', 'niveau 0-2', 'point', 13, NULL,
  'Zoning', 'Zoning compatibility (0 no, 1 conditional, 2 yes)',
  'Le zonage permet-il de construire un centre de données ?', 'condition', 'forte',
  'Lu au point saisi, qui peut différer de la friche de F1 ; règle simple sur le code de la zone, à confirmer dans le règlement écrit.'),
 ('F4_inondation', 'ENV.HAZARD.FLOOD', 'Risque inondation', 'Aléa inondation (0 nul, 1 faible, 2 moyen, 3 fort)', 'niveau 0-3', 'point', 14, NULL,
  'Flood hazard', 'Flood hazard level (0 none to 3 high)',
  'Le site est-il exposé aux inondations ?', 'condition', 'forte',
  'Quand l''aléa n''est pas qualifié à l''adresse, seule sa présence dans la commune est connue : la valeur est alors une estimation.'),
 ('F5_sismicite', 'ENV.HAZARD.SEISMIC', 'Risque sismique', 'Zone de sismicité réglementaire', 'zone 1-5', 'commune', 15, NULL,
  'Seismic hazard', 'Regulatory seismic zone',
  'Quel est le niveau de risque sismique ?', 'contexte', 'moyenne',
  'Zonage réglementaire communal : il impose des règles de construction plus qu''il n''exclut un site.'),
 ('F6_mouvement', 'ENV.HAZARD.GROUND', 'Mouvements de terrain', 'Aléa mouvement de terrain / retrait-gonflement des argiles (0 nul à 3 fort)', 'niveau 0-3', 'point', 16, NULL,
  'Ground stability', 'Clay shrink-swell and landslide exposure (0 none to 3 high)',
  'Le sol est-il stable ?', 'comparaison', 'moyenne',
  'Exposition des argiles connue au point ; les mouvements de terrain ne sont connus qu''à l''échelle de la commune.'),
 ('T2_icpe_sensibles', 'ENV.INDUSTRIAL.MAJOR', 'Risques industriels', 'Sites Seveso à moins de 2 km', 'nombre', 'point', 17, 'Groupes électrogènes : régime ICPE probable',
  'Major-accident sites', 'Major-accident hazard sites within 2 km (Seveso in the EU)',
  'Le site est-il proche d''une installation à risque d''accident majeur ?', 'condition', 'moyenne',
  'Compte les sites Seveso dans 2 km ; ne dit pas si le terrain est dans un périmètre de protection (PPRT).'),
 ('F7_free_cooling', 'ENV.CLIMATE.COOLING', 'Climat', 'Heures de refroidissement gratuit par an (< 18 °C)', 'h/an', 'point', 18, NULL,
  'Free cooling', 'Hours per year below 18 °C',
  'Combien d''heures par an l''air extérieur suffit-il à refroidir les serveurs ?', 'comparaison', 'moyenne',
  'Une seule année météo ; seuil fixe de 18 °C, alors que les technologies de refroidissement n''ont pas toutes le même.'),
 ('F8_stress_hydrique', 'ENV.WATER.STRESS', 'Eau', 'Jours sous arrêté sécheresse (alerte renforcée/crise) sur 5 ans', 'jours', 'commune', 19, NULL,
  'Water stress', 'Days under drought restrictions over 5 years',
  'La ressource en eau est-elle sous tension ?', 'comparaison', 'forte',
  'Compte les jours de restriction ; ne mesure pas l''eau réellement disponible pour un prélèvement industriel.'),
 ('T3_ecosysteme', 'ECO.CLUSTER.DC', 'Écosystème', 'Centres de données existants à moins de 50 km', 'nombre', 'point', 20, NULL,
  'Data centre cluster', 'Existing data centres within 50 km',
  'Existe-t-il déjà une filière de centres de données autour du site ?', 'contexte', 'moyenne',
  'Centres déclarés dans PeeringDB ; beaucoup de centres peut aussi signifier une concurrence pour la puissance électrique.'),
 ('T4_main_oeuvre', 'ECO.LABOUR.TECH', 'Main-d''œuvre', 'Emplois techniques (informatique, électricité) de la zone d''emploi', 'emplois', 'zone d''emploi', 21, NULL,
  'Technical workforce', 'Technical jobs (IT, electrical) in the labour market area',
  'Trouvera-t-on la main-d''œuvre technique pour exploiter le site ?', 'contexte', 'moyenne',
  'Emplois du bassin, pas les compétences propres aux centres de données.'),
 ('T1_dist_chaleur', 'ECO.HEAT.NETWORK', 'Chaleur fatale', 'Distance au réseau de chaleur le plus proche', 'km', 'point', 22, NULL,
  'District heating', 'Distance to the nearest district heating network',
  'La chaleur produite par le centre peut-elle être réutilisée ?', 'comparaison', 'moyenne',
  'Distance à un réseau existant, sans sa capacité à absorber la chaleur ; l''API ne répond qu''à courte distance.'),
 ('T10_regle_locale', 'GOV.POLICY.RULES', 'Acceptabilité · cadre local', 'Moratoire ou document d''urbanisme (SCoT, PLUi) limitant les data centers (0 non, 1 oui)', 'booléen', 'commune', 23, NULL,
  'Local rules', 'Local moratorium or planning rule restricting data centres (0 no, 1 yes)',
  'Une règle locale limite-t-elle les centres de données ?', 'condition', 'forte',
  'Recherche dans les délibérations et la presse ; un document d''urbanisme peut contenir une règle que personne n''a relayée.'),
 ('T9_position_elus', 'GOV.POLICY.STANCE', 'Acceptabilité · élus', 'Position de la commune et de l''intercommunalité (-1 hostile, 0 neutre ou inconnue, 1 favorable)', 'niveau -1/1', 'commune', 24, NULL,
  'Officials'' stance', 'Stance of local authorities (-1 hostile, 0 neutral or unknown, 1 supportive)',
  'Quelle est la position des élus locaux ?', 'contexte', 'forte',
  'Lecture qualitative de déclarations ; la valeur 0 mélange neutralité et absence d''information.'),
 ('T5_projets_contestes', 'GOV.OPPOSITION.PROJECTS', 'Acceptabilité · contestations', 'Projets voisins ayant suscité au moins une opposition (50 km, 5 ans)', 'nombre', 'point', 25, NULL,
  'Contested projects', 'Nearby projects that faced opposition (50 km, 5 years)',
  'Combien de projets voisins ont été contestés ?', 'contexte', 'moyenne',
  'Dépend de l''exhaustivité de la recherche ; compte les projets, pas l''intensité de la contestation.'),
 ('T6_projets_bloques', 'GOV.OPPOSITION.PROJECTS', 'Acceptabilité · blocages', 'Projets voisins refusés, abandonnés ou annulés en justice (50 km, 5 ans)', 'nombre', 'point', 26, NULL,
  'Blocked projects', 'Nearby projects refused, abandoned or annulled in court',
  'Combien de projets voisins ont été bloqués ?', 'contexte', 'faible',
  'Les abandons sont rarement annoncés : la valeur 0 est fréquente et peu informative.'),
 ('T7_recours', 'GOV.OPPOSITION.FORMAL', 'Acceptabilité · contentieux', 'Recours devant le tribunal administratif contre ces projets', 'nombre', 'point', 27, NULL,
  'Legal challenges', 'Court challenges against these projects',
  'Combien de recours en justice contre ces projets ?', 'contexte', 'moyenne',
  'Recours connus par la presse ou les décisions publiées ; les recours en cours sont mal recensés.'),
 ('T8_avis_defavorables', 'GOV.OPPOSITION.FORMAL', 'Acceptabilité · avis officiels', 'Avis défavorables ou avec réserves (enquête publique, autorité environnementale)', 'nombre', 'point', 28, NULL,
  'Adverse opinions', 'Unfavourable or qualified official opinions (public inquiry, environmental authority)',
  'Combien d''avis officiels défavorables ou réservés ?', 'contexte', 'moyenne',
  'Dépend de la lecture des conclusions de chaque avis ; un avis non lu est noté neutre.'),
 ('T11_tonalite_presse', 'GOV.OPINION.MEDIA', 'Acceptabilité · presse', 'Part des articles de presse locale négatifs sur les data centers (12 mois)', '%', 'departement', 29, NULL,
  'Media sentiment', 'Share of negative local press articles (12 months)',
  'Comment la presse locale parle-t-elle des centres de données ?', 'contexte', 'faible',
  'Estimation sur peu d''articles ; reflète l''agenda des médias autant que l''opinion des habitants.');

-- Redondances entre critères (lues par l'humain avant de comparer deux sites).
INSERT INTO critere_relation (critere_a, critere_b, type_relation, force, explication, recommandation) VALUES
 ('E1_dist_poste', 'E2_puissance', 'indirect', 'forte',
  'La distance au poste n''est qu''un indicateur indirect de la puissance disponible : un poste proche peut être saturé (Fos-sur-Mer : poste à 2,3 km, capacité de la zone déjà très demandée).',
  'Quand E2 est connu, c''est lui qui compte ; E1 sert seulement quand E2 manque.'),
 ('E2_puissance', 'E3_delai', 'dependant', 'forte',
  'Le délai dépend directement de la puissance disponible : si elle manque, le délai devient celui des renforcements du réseau.',
  'Lire E2 et E3 ensemble, comme une seule question : quand le site aura-t-il sa puissance ?'),
 ('C2_nb_reseaux', 'T3_ecosysteme', 'correle', 'forte',
  'Même source (PeeringDB), même rayon de 50 km : plus il y a de centres, plus il y a de réseaux présents.',
  'Ne pas compter deux fois un même avantage ; garder C2 pour la connectivité et T3 pour la filière.'),
 ('C1_dist_ixp', 'C2_nb_reseaux', 'derive', 'moyenne',
  'Calculés à partir de la même liste de centres PeeringDB : un IXP proche va presque toujours avec beaucoup de réseaux.',
  'Les présenter côte à côte comme une seule mesure d''interconnexion.'),
 ('C1_dist_ixp', 'C5_latence', 'correle', 'moyenne',
  'Les IXP sont installés dans les grandes villes : être proche d''un IXP, c''est souvent être proche d''une grande ville.',
  'C5 n''apporte une information propre que pour un site éloigné de tout IXP.'),
 ('T5_projets_contestes', 'T7_recours', 'inclus', 'forte',
  'Un recours est une opposition : tout projet visé par un recours est déjà compté dans T5.',
  'Lire T7 comme le niveau le plus dur de la contestation comptée par T5, pas comme un signal en plus.'),
 ('T5_projets_contestes', 'T6_projets_bloques', 'derive', 'moyenne',
  'Les deux sont comptés sur la même liste de projets voisins.',
  'T6 précise l''issue de la contestation ; ne pas additionner T5 et T6.'),
 ('T7_recours', 'T8_avis_defavorables', 'derive', 'faible',
  'Comptés dans la même table d''événements, mais ils mesurent deux voies différentes (justice et avis officiels).',
  'Les garder séparés ; vérifier qu''un même fait n''est pas enregistré deux fois.'),
 ('T9_position_elus', 'T10_regle_locale', 'correle', 'moyenne',
  'Une règle locale est souvent la traduction écrite de la position des élus.',
  'T10 l''emporte quand il existe une règle ; T9 renseigne quand il n''y en a pas.'),
 ('T5_projets_contestes', 'T11_tonalite_presse', 'correle', 'moyenne',
  'Même source (la presse) : une contestation forte produit des articles négatifs.',
  'T11 n''ajoute de l''information que s''il repose sur un nombre suffisant d''articles.'),
 ('F1_surface', 'F3_urbanisme', 'complementaire', 'moyenne',
  'F1 décrit la commune, F3 le point saisi : la grande friche de F1 n''est pas forcément dans la zone lue par F3.',
  'Vérifier le zonage à l''emplacement de la friche avant de conclure.'),
 ('F7_free_cooling', 'F8_stress_hydrique', 'complementaire', 'moyenne',
  'Un climat frais réduit le besoin de refroidissement par eau : les deux critères décrivent le même choix technique.',
  'Les lire ensemble pour choisir entre refroidissement à l''air et à l''eau.');

INSERT INTO motif VALUES
 ('eau',               'Consommation d''eau, sécheresse'),
 ('electricite',       'Concurrence pour la puissance électrique'),
 ('artificialisation', 'Artificialisation des sols, ZAN'),
 ('bruit',             'Bruit (groupes électrogènes, refroidissement)'),
 ('paysage',           'Paysage, taille des bâtiments'),
 ('risque',            'Risque industriel, stockage de fioul'),
 ('emploi',            'Peu d''emplois créés / emplois créés'),
 ('chaleur',           'Chaleur fatale non valorisée / valorisée'),
 ('fiscalite',         'Retombées fiscales pour la commune'),
 ('concertation',      'Manque de concertation, procédure');

INSERT INTO source VALUES
 ('odre',          'Postes électriques RTE (ODRE)', 'RTE / ODRE', 'api', 'https://odre.opendatasoft.com', 'Licence ouverte', 0.95),
 ('rte_etude',     'Étude de raccordement RTE', 'RTE', 'etude_manuelle', 'https://www.rte-france.com', 'Sur demande', 0.95),
 ('capareseau',    'Capareseau (capacités d''accueil)', 'RTE / gestionnaires', 'page_web', 'https://www.capareseau.fr', 'Consultation', 0.60),
 ('cre',           'Délibérations TURPE', 'CRE', 'fichier_open_data', 'https://www.cre.fr', 'Publique', 0.90),
 ('eco2mix',       'éCO2mix (France, données définitives)','RTE / ODRE', 'api', 'https://odre.opendatasoft.com', 'Licence ouverte', 0.95),
 ('peeringdb',     'PeeringDB (ix, fac, netfac)', 'PeeringDB', 'api', 'https://www.peeringdb.com/api', 'Usage libre', 0.90),
 ('arcep',         'Déploiement fibre (Ma connexion internet)', 'Arcep', 'fichier_open_data', 'https://data.arcep.fr', 'Licence ouverte', 0.90),
 ('submarine',     'Submarine Cable Map', 'TeleGeography', 'fichier_open_data', 'https://www.submarinecablemap.com', 'CC BY-NC-SA', 0.80),
 ('insee',         'Population, emploi (API Mélodi, carroyage)', 'INSEE', 'api', 'https://www.insee.fr', 'Licence ouverte', 0.95),
 ('cartofriches',  'Cartofriches', 'Cerema', 'api', 'https://cartofriches.cerema.fr', 'Licence ouverte', 0.85),
 ('dvf',           'Demandes de valeurs foncières', 'DGFiP / Cerema', 'api', 'https://apidf-preprod.cerema.fr', 'Licence ouverte', 0.90),
 ('gpu',           'Géoportail de l''urbanisme (API Carto)', 'IGN', 'api', 'https://apicarto.ign.fr/api/gpu', 'Licence ouverte', 0.90),
 ('georisques',    'Géorisques (inondation, sismicité, mouvements, ICPE)', 'Ministère / BRGM', 'api', 'https://www.georisques.gouv.fr/api', 'Licence ouverte', 0.95),
 ('meteofrance',   'Données climatologiques', 'Météo-France', 'fichier_open_data', 'https://meteo.data.gouv.fr', 'Licence ouverte', 0.95),
 ('drias',         'Projections climatiques DRIAS', 'Météo-France', 'fichier_open_data', 'https://www.drias-climat.fr', 'Licence ouverte', 0.85),
 ('bnpe',          'BNPE prélèvements (Hub''Eau)', 'OFB', 'api', 'https://hubeau.eaufrance.fr', 'Licence ouverte', 0.90),
 ('propluvia',     'Arrêtés sécheresse (Propluvia / VigiEau)', 'Ministère', 'api', 'https://vigieau.gouv.fr', 'Licence ouverte', 0.90),
 ('fcu',           'France Chaleur Urbaine', 'beta.gouv', 'api', 'https://france-chaleur-urbaine.beta.gouv.fr', 'Licence ouverte', 0.90),
 ('ipr',           'Observatoire des data centers', 'Institut Paris Région', 'page_web', 'https://www.institutparisregion.fr', 'Publique', 0.80),
 ('datacentermap', 'Datacenter Map', 'Datacenter Map', 'page_web', 'https://www.datacentermap.com', 'Consultation', 0.60),
 ('presse',        'Presse (locale et nationale)', 'Divers', 'presse', NULL, 'Citation courte', 0.50),
 ('projets_env',   'Projets environnement (études d''impact)', 'Ministère', 'page_web', 'https://www.projets-environnement.gouv.fr', 'Licence ouverte', 0.90),
 ('autorite_env',  'Avis de l''autorité environnementale (MRAe)', 'MRAe / CGEDD', 'page_web', 'https://www.mrae.developpement-durable.gouv.fr', 'Publique', 0.90),
 ('enquete_pub',   'Registres et rapports d''enquête publique', 'Préfectures', 'page_web', NULL, 'Publique', 0.85),
 ('justice_admin', 'Décisions des juridictions administratives', 'Conseil d''État', 'fichier_open_data', 'https://opendata.justice-administrative.fr', 'Licence ouverte', 0.90),
 ('collectivites', 'Délibérations et comptes rendus de conseils', 'Communes, intercommunalités', 'page_web', NULL, 'Publique', 0.80),
 ('petitions',     'Pétitions en ligne, sites d''associations', 'Divers', 'page_web', NULL, 'Citation courte', 0.50),
 ('estimation_ia', 'Estimation de l''agent sans source directe', 'Agent IA', 'estimation_ia', NULL, NULL, 0.30),
 ('geoplateforme', 'Géocodage (Géoplateforme IGN) et découpage communal', 'IGN / Etalab', 'api', 'https://data.geopf.fr/geocodage', 'Licence ouverte', 0.95),
 ('osm',           'OpenStreetMap (postes électriques, API Overpass)', 'Contributeurs OSM', 'api', 'https://overpass-api.de', 'ODbL', 0.75),
 ('openmeteo',     'Historique météo ERA5 (Open-Meteo)', 'Copernicus / Open-Meteo', 'api', 'https://archive-api.open-meteo.com', 'CC BY 4.0', 0.85);

-- Journal de la collecte, affiché sur le site pendant que l'agent travaille.
CREATE TABLE journal_collecte (
    id              INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    lieu_id         INTEGER NOT NULL REFERENCES lieu(id) ON DELETE CASCADE,
    horodatage      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    niveau          TEXT NOT NULL DEFAULT 'info' CHECK (niveau IN ('info', 'ok', 'alerte', 'erreur')),
    message         TEXT NOT NULL
);

-- ---------------------------------------------------------------------
-- Q. QUALITÉ DE LA BASE
-- ---------------------------------------------------------------------
-- Chaque étape d'une collecte (un collecteur, l'agent IA, un import) laisse une ligne :
-- combien de requêtes elle a tentées, combien ont abouti, combien de temps elle a pris.
CREATE TABLE execution_collecteur (
    id              INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    lieu_id         INTEGER NOT NULL REFERENCES lieu(id) ON DELETE CASCADE,
    passage         INTEGER NOT NULL,          -- 1re collecte du lieu, 2e, ...
    etape           TEXT NOT NULL,             -- nom du collecteur, 'Agent IA' ou 'Import de recherche web'
    source_code     TEXT REFERENCES source(code),
    debut           TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    duree_ms        INTEGER NOT NULL CHECK (duree_ms >= 0),
    statut          TEXT NOT NULL CHECK (statut IN ('ok', 'sans_valeur', 'echec')),
    nb_tentatives   INTEGER NOT NULL DEFAULT 0, -- requêtes envoyées, nouvelles tentatives comprises
    nb_requetes     INTEGER NOT NULL DEFAULT 0, -- requêtes satisfaites (réponse exploitable)
    nb_cache        INTEGER NOT NULL DEFAULT 0, -- réponses servies par le cache, sans requête
    nb_mesures      INTEGER NOT NULL DEFAULT 0, -- valeurs enregistrées par l'étape
    message         TEXT
);

-- Qualité de la fiche de chaque lieu : complétude, confiance, traçabilité, exactitude,
-- puis requêtes et temps de la dernière collecte.
CREATE VIEW v_qualite_lieu AS
SELECT e.lieu_id, e.reference,
       e.nb_criteres, e.nb_renseignes, e.nb_a_verifier, e.nb_manquants,
       ROUND(100.0 * (e.nb_renseignes + e.nb_a_verifier) / e.nb_criteres, 1) AS taux_remplissage_pct,
       ROUND(100.0 * e.nb_renseignes / e.nb_criteres, 1)                     AS taux_fiable_pct,
       e.confiance_moyenne,
       (SELECT ROUND(100.0 * SUM(CASE WHEN m.collecte_id IS NOT NULL OR m.methode = 'agregation' THEN 1 ELSE 0 END)
                     / COUNT(*), 1)
          FROM mesure m WHERE m.lieu_id = e.lieu_id AND m.retenue)            AS part_tracable_pct,
       (SELECT ROUND(AVG(m.millesime), 1) FROM mesure m
         WHERE m.lieu_id = e.lieu_id AND m.retenue)                           AS millesime_moyen,
       (SELECT COUNT(*) FROM mesure m
         WHERE m.lieu_id = e.lieu_id AND m.retenue AND m.verifie_resultat IS NOT NULL) AS nb_verifiees,
       (SELECT COUNT(*) FROM mesure m
         WHERE m.lieu_id = e.lieu_id AND m.retenue AND m.verifie_resultat = 'juste')   AS nb_justes,
       x.passage AS dernier_passage,
       x.etapes, x.etapes_ok, x.etapes_sans_valeur, x.etapes_echec,
       ROUND(100.0 * x.etapes_ok / x.etapes, 1)                              AS taux_etapes_ok_pct,
       x.tentatives, x.requetes_satisfaites, x.reponses_cache,
       ROUND(100.0 * x.requetes_satisfaites / NULLIF(x.tentatives, 0), 1)     AS taux_requetes_satisfaites_pct,
       ROUND(x.duree_ms / 1000.0, 1)                                         AS duree_collecte_s
FROM v_etat_collecte e
LEFT JOIN (
    SELECT lieu_id, passage,
           COUNT(*)                                              AS etapes,
           SUM(CASE WHEN statut = 'ok' THEN 1 ELSE 0 END)          AS etapes_ok,
           SUM(CASE WHEN statut = 'sans_valeur' THEN 1 ELSE 0 END) AS etapes_sans_valeur,
           SUM(CASE WHEN statut = 'echec' THEN 1 ELSE 0 END)       AS etapes_echec,
           SUM(nb_tentatives) AS tentatives, SUM(nb_requetes) AS requetes_satisfaites,
           SUM(nb_cache) AS reponses_cache, SUM(duree_ms) AS duree_ms
    FROM execution_collecteur
    GROUP BY lieu_id, passage
) x ON x.lieu_id = e.lieu_id
   AND x.passage = (SELECT MAX(passage) FROM execution_collecteur WHERE lieu_id = e.lieu_id);

-- Fiabilité et rapidité de chaque étape, toutes collectes confondues.
CREATE VIEW v_qualite_etape AS
SELECT etape,
       COUNT(*)                                                       AS executions,
       SUM(CASE WHEN statut = 'ok' THEN 1 ELSE 0 END)                   AS nb_ok,
       SUM(CASE WHEN statut = 'sans_valeur' THEN 1 ELSE 0 END)          AS nb_sans_valeur,
       SUM(CASE WHEN statut = 'echec' THEN 1 ELSE 0 END)                AS nb_echecs,
       ROUND(100.0 * SUM(CASE WHEN statut = 'ok' THEN 1 ELSE 0 END) / COUNT(*), 1) AS taux_ok_pct,
       SUM(nb_tentatives)                                             AS tentatives,
       SUM(nb_requetes)                                               AS requetes_satisfaites,
       ROUND(100.0 * SUM(nb_requetes) / NULLIF(SUM(nb_tentatives), 0), 1) AS taux_requetes_satisfaites_pct,
       SUM(nb_cache)                                                  AS reponses_cache,
       ROUND(AVG(duree_ms))                                           AS duree_moyenne_ms,
       MAX(duree_ms)                                                  AS duree_max_ms
FROM execution_collecteur
GROUP BY etape;

INSERT INTO critere_source VALUES
 ('E1_dist_poste',      'osm',          1, 'Postes 225/400 kV d''OpenStreetMap dans 50 km ; distance géodésique au plus proche'),
 ('E1_dist_poste',      'odre',         2, 'Liste RTE des postes (sans coordonnées en open data) ; repli : agent IA'),
 ('E2_puissance',       'rte_etude',    1, 'Valeur d''une étude RTE si l''utilisateur la fournit'),
 ('E2_puissance',       'capareseau',   2, 'Capacité réservée du poste (surtout injection : prudence)'),
 ('E2_puissance',       'presse',       3, 'Annonces RTE / S3REnR citées par la presse ; extraction LLM'),
 ('E3_delai',           'presse',       1, 'Délais annoncés par RTE pour la zone'),
 ('E3_delai',           'estimation_ia',2, 'À défaut seulement, en le signalant'),
 ('E4_cout',            'cre',          1, 'Grille TURPE HTB + prix de marché de référence'),
 ('E5_carbone',         'eco2mix',      1, 'Moyenne du taux de CO2 national sur 12 mois (le jeu régional ne publie pas de CO2)'),
 ('C1_dist_ixp',        'peeringdb',    1, 'Objets ix et ixfac géolocalisés ; distance au plus proche'),
 ('C2_nb_reseaux',      'peeringdb',    1, 'Somme des netfac des facilities à moins de 50 km'),
 ('C3_fibre',           'arcep',        1, 'Taux de locaux raccordables FttH de la commune'),
 ('C4_dist_cable',      'submarine',    1, 'Points d''atterrissement ; distance au plus proche'),
 ('C5_latence',         'insee',        1, 'Populations légales (geo.api.gouv.fr) ; 1 ms aller-retour ≈ 100 km de fibre'),
 ('F1_surface',         'cartofriches', 1, 'Friches de la commune ; plus grande unité foncière'),
 ('F2_prix_foncier',    'dvf',          1, 'Prix médian des mutations de terrains d''activité sur 5 ans'),
 ('F3_urbanisme',       'gpu',          1, 'Zonage PLU au point (U/AU économique = 2, AU fermé = 1, A/N = 0)'),
 ('F4_inondation',      'georisques',   1, 'PPRI et atlas des zones inondables au point'),
 ('F5_sismicite',       'georisques',   1, 'Zonage sismique réglementaire de la commune'),
 ('F6_mouvement',       'georisques',   1, 'Mouvements de terrain et retrait-gonflement des argiles au point'),
 ('F7_free_cooling',    'openmeteo',    1, 'Heures sous 18 °C sur les 12 derniers mois complets (réanalyse ERA5 au point)'),
 ('F7_free_cooling',    'meteofrance',  3, 'Normales 1991-2020 de la station la plus proche'),
 ('F7_free_cooling',    'drias',        2, 'Même indicateur projeté à 2050'),
 ('F8_stress_hydrique', 'propluvia',    1, 'Jours d''alerte renforcée ou de crise sur 5 ans'),
 ('F8_stress_hydrique', 'bnpe',         2, 'Volumes déjà prélevés dans le bassin (contexte)'),
 ('T1_dist_chaleur',    'fcu',          1, 'Tracé des réseaux de chaleur ; distance au plus proche'),
 ('T2_icpe_sensibles',  'georisques',   1, 'Installations classées Seveso dans un rayon de 2 km'),
 ('T3_ecosysteme',      'peeringdb',    1, 'Centres (facilities) PeeringDB à moins de 50 km'),
 ('T3_ecosysteme',      'ipr',          3, 'Île-de-France uniquement'),
 ('T3_ecosysteme',      'datacentermap',2, 'Hors Île-de-France ; vérification croisée PeeringDB facilities'),
 ('T4_main_oeuvre',     'insee',        1, 'Emplois des PCS techniques de la zone d''emploi'),
 ('T5_projets_contestes', 'projets_env',   1, 'Lister les projets voisins (projet_voisin), puis compter via v_acceptabilite'),
 ('T5_projets_contestes', 'presse',        2, 'Événements d''opposition, avec lien et courte citation'),
 ('T5_projets_contestes', 'petitions',     3, 'Pétitions et sites d''associations'),
 ('T6_projets_bloques',   'projets_env',   1, 'Statut administratif des projets voisins'),
 ('T6_projets_bloques',   'presse',        2, 'Annonces d''abandon'),
 ('T7_recours',           'justice_admin', 1, 'Décisions mentionnant le projet ou son porteur'),
 ('T7_recours',           'presse',        2, 'Recours annoncés mais pas encore jugés'),
 ('T8_avis_defavorables', 'autorite_env',  1, 'Avis MRAe sur les projets voisins'),
 ('T8_avis_defavorables', 'enquete_pub',   2, 'Conclusions du commissaire enquêteur'),
 ('T9_position_elus',     'collectivites', 1, 'Délibérations et comptes rendus de conseil'),
 ('T9_position_elus',     'presse',        2, 'Déclarations du maire ou du président d''intercommunalité'),
 ('T10_regle_locale',     'gpu',           1, 'Règlement du PLUi et du SCoT : mentions des data centers'),
 ('T10_regle_locale',     'collectivites', 2, 'Délibération de moratoire'),
 ('T11_tonalite_presse',  'presse',        1, 'Le LLM classe chaque article (négatif, neutre, positif) et garde le lien');

-- ---------------------------------------------------------------------
-- D. EXEMPLE — VALEURS INVENTÉES POUR ILLUSTRER, À REMPLACER PAR LA COLLECTE
-- ---------------------------------------------------------------------

INSERT INTO lieu (reference, libelle_saisi, commune_insee, commune, departement, region, latitude, longitude, rayon_km, statut)
VALUES ('FOS-01', 'zone industrialo-portuaire de Fos-sur-Mer', '13039', 'Fos-sur-Mer',
        'Bouches-du-Rhône', 'Provence-Alpes-Côte d''Azur', 43.4380, 4.9450, 5, 'collecte_terminee');

-- Une collecte brute, pour montrer la partie JSON (réponse d'API résumée).
INSERT INTO collecte (lieu_id, source_code, url, statut_http, reponse)
SELECT id, 'georisques', 'https://www.georisques.gouv.fr/api/v1/gaspar/risques?latlon=4.945,43.438', 200,
       '{"risques": ["Inondation", "Industriel", "Séisme"], "zone_sismicite": 2, "exemple": true}'::jsonb
FROM lieu WHERE reference = 'FOS-01';

WITH v(critere_code, valeur, valeur_texte, source_code, methode, millesime, confiance) AS (VALUES
 ('E1_dist_poste',      3,     'Poste 400 kV à ~3 km',                 'odre',         'calcul_geo',     2026, 0.90),
 ('E2_puissance',       120,   'Capacité annoncée pour la zone',       'presse',       'extraction_llm', 2025, 0.35),
 ('E3_delai',           4,     'Zone d''accélération annoncée',        'presse',       'extraction_llm', 2025, 0.35),
 ('E4_cout',            75,    'TURPE HTB + prix de référence',        'cre',          'extraction_llm', 2026, 0.63),
 ('E5_carbone',         40,    'Moyenne régionale annuelle',           'eco2mix',      'api_officielle', 2025, 0.95),
 ('C1_dist_ixp',        45,    'IXP le plus proche : Marseille',       'peeringdb',    'calcul_geo',     2026, 0.86),
 ('C2_nb_reseaux',      150,   'Réseaux dans les centres < 50 km',     'peeringdb',    'api_officielle', 2026, 0.90),
 ('C3_fibre',           85,    NULL,                                   'arcep',        'api_officielle', 2026, 0.90),
 ('C4_dist_cable',      45,    'Atterrissements à Marseille',          'submarine',    'calcul_geo',     2026, 0.76),
 ('C5_latence',         1,     '~50 km du bassin marseillais',         'insee',        'calcul_geo',     2026, 0.90),
 ('F1_surface',         40,    'Friche industrielle d''un seul tenant','cartofriches', 'api_officielle', 2025, 0.85),
 ('F2_prix_foncier',    35,    NULL,                                   'dvf',          'api_officielle', 2025, 0.90),
 ('F3_urbanisme',       2,     'Zone UE (activités économiques)',      'gpu',          'api_officielle', 2026, 0.90),
 ('F4_inondation',      1,     'Aléa faible (submersion marine)',      'georisques',   'api_officielle', 2026, 0.95),
 ('F5_sismicite',       2,     'Zone 2 (faible)',                      'georisques',   'api_officielle', 2026, 0.95),
 ('F6_mouvement',       1,     'Retrait-gonflement des argiles faible','georisques',   'api_officielle', 2026, 0.95),
 ('F7_free_cooling',    4500,  'Station Istres, normales 1991-2020',   'meteofrance',  'calcul_geo',     2020, 0.54),
 ('F8_stress_hydrique', 120,   'Arrêtés répétés 2022-2025',            'propluvia',    'api_officielle', 2026, 0.90),
 ('T1_dist_chaleur',    8,     NULL,                                   'fcu',          'calcul_geo',     2026, 0.86),
 ('T2_icpe_sensibles',  6,     'Plateforme pétrochimique voisine',     'georisques',   'api_officielle', 2026, 0.95),
 ('T3_ecosysteme',      12,    'Surtout à Marseille',                  'datacentermap','extraction_llm', 2026, 0.42),
 -- T5 à T8 : recopiés depuis v_acceptabilite (voir les événements plus bas)
 ('T5_projets_contestes', 3,  'Projets A, B et C (fictifs)',         'presse',       'agregation',     2026, 0.45),
 ('T6_projets_bloques',   1,  'Projet C abandonné',                  'presse',       'agregation',     2024, 0.35),
 ('T7_recours',           1,  'Recours d''une association sur C',    'justice_admin','agregation',     2023, 0.63),
 ('T8_avis_defavorables', 1,  'Réserves de la MRAe sur A',           'autorite_env', 'agregation',     2025, 0.63),
 ('T9_position_elus',     1,  'Délibération favorable au projet A',  'collectivites','extraction_llm', 2025, 0.56),
 ('T10_regle_locale',     0,  'Aucune règle trouvée dans le PLUi',   'gpu',          'extraction_llm', 2026, 0.63),
 ('T11_tonalite_presse',  50, 'Seulement 2 articles trouvés',        'presse',       'extraction_llm', 2026, 0.35)
 -- T4_main_oeuvre non collecté : il apparaîtra comme « manquant » dans la fiche.
)
INSERT INTO mesure (lieu_id, critere_code, valeur, valeur_texte, source_code, methode, millesime, confiance)
SELECT l.id, v.critere_code, v.valeur, v.valeur_texte, v.source_code, v.methode, v.millesime, v.confiance
FROM v CROSS JOIN lieu l WHERE l.reference = 'FOS-01';

-- Projets voisins (FICTIFS)
WITH v(reference, nom, commune, distance_km, puissance_mw, statut, annee_annonce, source_code, confiance) AS (VALUES
 ('FOS-01-PA', 'Projet A, campus de 150 MW',   'Fos-sur-Mer',      2,  150, 'en_instruction', 2024, 'projets_env', 0.63),
 ('FOS-01-PB', 'Projet B, centre de 40 MW',    'commune voisine', 12,   40, 'autorise',       2023, 'presse',      0.35),
 ('FOS-01-PC', 'Projet C, centre de 60 MW',    'commune voisine', 35,   60, 'abandonne',      2022, 'presse',      0.35),
 ('FOS-01-PD', 'Centre D, en service',         'Marseille',       45,   20, 'en_service',     2019, 'datacentermap', 0.42)
)
INSERT INTO projet_voisin (lieu_id, reference, nom, commune, distance_km, puissance_mw, statut, annee_annonce, source_code, url, confiance)
SELECT l.id, v.reference, v.nom, v.commune, v.distance_km, v.puissance_mw, v.statut, v.annee_annonce, v.source_code,
       'https://exemple.invalid/' || v.reference, v.confiance
FROM v CROSS JOIN lieu l WHERE l.reference = 'FOS-01';

-- Événements (FICTIFS) : une ligne par fait, chacun avec son lien
WITH v(reference, projet_ref, type_evenement, date_evenement, acteur_type, position, resume, source_code, confiance) AS (VALUES
 ('EV1', 'FOS-01-PA', 'avis_autorite_env',   '2025-03-10', 'etat',        'reserve',     'La MRAe demande d''étudier la consommation d''eau et la tension sur le réseau.', 'autorite_env',  0.63),
 ('EV2', 'FOS-01-PA', 'petition',            '2025-05-02', 'riverains',   'opposition',  'Pétition de riverains contre l''artificialisation et l''usage de l''eau.',     'petitions',     0.35),
 ('EV3', 'FOS-01-PA', 'deliberation',        '2025-06-20', 'elus',        'soutien',     'Le conseil municipal vote une motion favorable au projet.',                    'collectivites', 0.56),
 ('EV4', 'FOS-01-PC', 'recours_contentieux', '2023-01-15', 'association', 'opposition',  'Une association attaque l''autorisation pour bruit et stockage de fioul.',      'justice_admin', 0.63),
 ('EV5', 'FOS-01-PC', 'abandon_projet',      '2024-02-01', 'porteur',     'neutre',      'Le porteur abandonne, faute de raccordement électrique à temps.',              'presse',        0.35),
 ('EV6', 'FOS-01-PB', 'article_presse',      '2026-04-08', 'presse',      'opposition',  'Des riverains se plaignent du bruit des groupes électrogènes en test.',         'presse',        0.35),
 ('EV7', 'FOS-01-PA', 'article_presse',      '2026-09-12', 'presse',      'soutien',     'Article sur les emplois et la chaleur promise au port.',                       'presse',        0.35)
)
INSERT INTO evenement_acceptabilite (lieu_id, reference, projet_id, type_evenement, date_evenement, acteur_type, position, resume, url, source_code, confiance)
SELECT p.lieu_id, v.reference, p.id, v.type_evenement, CAST(v.date_evenement AS DATE), v.acteur_type, v.position, v.resume,
       'https://exemple.invalid/' || v.reference, v.source_code, v.confiance
FROM v JOIN projet_voisin p ON p.reference = v.projet_ref;

WITH v(ev, motif_code) AS (VALUES
 ('EV1', 'eau'), ('EV1', 'electricite'),
 ('EV2', 'artificialisation'), ('EV2', 'eau'),
 ('EV3', 'emploi'), ('EV3', 'fiscalite'),
 ('EV4', 'bruit'), ('EV4', 'risque'),
 ('EV5', 'electricite'),
 ('EV6', 'bruit'),
 ('EV7', 'emploi'), ('EV7', 'chaleur')
)
INSERT INTO evenement_motif (evenement_id, motif_code)
SELECT e.id, v.motif_code FROM v JOIN evenement_acceptabilite e ON e.reference = v.ev;

-- Lecture :
--   SELECT * FROM v_etat_collecte;
--   SELECT famille, critere, valeur, unite, source, confiance, etat, repere
--   FROM v_fiche_lieu WHERE reference = 'FOS-01' ORDER BY ordre_famille, ordre;
--   SELECT * FROM v_acceptabilite;
--   SELECT * FROM v_motifs_acceptabilite ORDER BY nb_contre DESC;

-- ---------------------------------------------------------------------
-- Option PostGIS : stocker la géométrie pour calculer les distances en base
-- ---------------------------------------------------------------------
-- CREATE EXTENSION postgis;
-- ALTER TABLE lieu ADD COLUMN geom geography(Point, 4326);
-- UPDATE lieu SET geom = ST_MakePoint(longitude, latitude)::geography;
-- Les couches de référence (postes, IXP, réseaux de chaleur...) peuvent alors être
-- importées en tables et E1, C1, C4, T1 calculés par ST_Distance au lieu de l'agent.
