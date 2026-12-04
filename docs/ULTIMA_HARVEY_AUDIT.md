# Harvey → agent commercial exclusif Ultima SEO AI — audit et changements

Date : 2026-12-04 · Branche : `claude/ultima-commercial-lock`

## 1. État initial (vérifié dans le code, pas dans la doc)

- Le dépôt `AEKGAMES/harvey` est le Harvey open source d'origine, **sans aucune trace
  de QRIBLY ni d'Ultima** dans le code suivi. La configuration réelle
  (`harvey.local.yaml`), la base (`data/harvey.db`) et les fichiers entraînés
  (`skills/product_knowledge.md`, `skills/competitive_intel.md`) sont gitignorés :
  la campagne QRIBLY vit donc uniquement sur la machine de l'opérateur.
- Le fichier `harvey/ultima_seo_ai_product_knowledge.md` mentionné n'existait pas.
- Harvey vendait **un seul produit, celui du fichier de config**. Aucune notion de
  projet : campagnes, prospects et emails en file n'étaient rattachés à aucun produit.
  Conséquence : restaurer une ancienne config, ou une file d'attente ancienne,
  suffisait à relancer QRIBLY.
- Un seul processus automatique : la boucle `heartbeat` (`harvey run`, ou lancée
  par le dashboard / Docker). Pas de cron, pas de worker séparé. Les seuls envois
  passent par `Sender._drain_due()` (fournisseurs natifs) ou par Instantly
  (campagnes déployées, qui continuent côté Instantly).
- Composants réutilisables, tous vérifiés et testés : découverte multi-sources
  (Serper, DataForSEO, OSM…) avec estimation des coûts et plafond ; crawler/profilage
  des sites ; recherche de contacts ; vérification d'emails (Reoon/ZeroBounce/Hunter,
  `guess` jamais envoyé) ; rédaction Claude ; outbox avec approbation
  (`require_approval: true`), plafond quotidien, warmup, fenêtres d'envoi, gate
  déterministe ; désinscriptions, liste do-not-contact, stop-on-reply par société,
  détection des rebonds + coupe-circuit ; Precleared (règles par pays) ; analyste.

## 2. Problèmes détectés

| # | Problème | Gravité |
|---|---|---|
| 1 | Rien n'empêchait un produit retiré (QRIBLY) de redémarrer (config restaurée, file d'attente ancienne, campagne Instantly active) | critique |
| 2 | Les emails déjà en file (pending/approved) d'une ancienne campagne partaient au prochain cycle | critique |
| 3 | Un `product_knowledge.md` entraîné sur QRIBLY aurait été injecté dans tous les prompts | élevée |
| 4 | Les prospects QRIBLY au statut `new` auraient reçu des emails écrits pour le nouveau produit | élevée |
| 5 | Le Handler aurait répondu automatiquement aux anciens prospects QRIBLY avec le nouveau pitch | moyenne |
| 6 | Pas de qualification par produit : le Writer écrivait pour tout prospect avec un email | moyenne |
| 7 | Email 1 générique « sans pitch ni nom de produit », pas de lien suivi, pas de mesure par angle | moyenne |
| 8 | Aucun suivi clic → inscription → client | moyenne |
| 9 | (trouvé par les tests) relancer la rédaction pouvait créer un 2ᵉ premier email à la même personne dans une autre campagne | moyenne — corrigé |

## 3. Fichiers modifiés / créés

Créés : `harvey/commercial.py`, `harvey/ultima/{__init__,knowledge,qualify,links,writer,discovery,funnel,activate}.py`,
`harvey/ultima_seo_ai_product_knowledge.md`, `profiles/ultima_seo_ai.yaml`,
`prompts/writer_ultima.md`, `tests/test_ultima_commercial.py`, ce document.

Modifiés : `harvey/state.py` (migration v15 + fonctions), `harvey/config.py`
(`commercial:`), `harvey/main.py`, `harvey/agents/{sender,writer,handler}.py`,
`harvey/brain.py`, `harvey/cli.py`, `harvey/collectors/discover.py`,
`harvey/models/{company,prospect,campaign}.py`, `harvey/web/app.js`,
`pyproject.toml`, `.gitignore`.

**Non modifiés** : paramètres SMTP/Gmail/IMAP, limites d'envoi, warmup,
`require_approval` (reste `true`, l'activation le force s'il manquait).

## 4. Fonctions créées ou améliorées

- **Verrou commercial** (`harvey/commercial.py`) : un seul produit autorisé
  (`ultima_seo_ai`). QRIBLY est bloqué *en dur* (impossible à réactiver par la config).
  `config_problem`, `row_allowed`, `mentions_blocked`, `neutralize`.
- **Migration v15** : colonne `project` sur companies/prospects/campaigns ; toutes les
  lignes existantes → `legacy` (ou `qribly` si la campagne nomme QRIBLY). Nouvelles
  tables `qualifications`, `message_meta`, `campaign_results`. Rien n'est supprimé.
- **Qualification** (`harvey/ultima/qualify.py`, `harvey qualify`, et automatique
  dans la boucle) : segment (agence SEO, marketing digital, web, communication,
  freelance SEO, multi-sites), pays, langue, services vus sur le site, vend déjà du
  SEO ou non, décideur *uniquement s'il a été trouvé*, constats vérifiables sur la page
  d'accueil (title, meta description, H1, blog, lang), raisons, score 0-100 ; exclusion
  des annuaires/marketplaces, éditeurs SEO concurrents, sites parqués, hors cible.
- **Découverte internationale** (`--preset ultima`) : agences d'abord (phase 1), puis
  freelances (2), puis PME multi-sites (3) ; chaque marché cherché dans sa langue
  (« agence SEO Lyon », « SEO agency London »). US, UK, CA, AU, FR, BE, CH, Québec, Maroc
  par défaut ; ES, DE, AE, IE disponibles.
- **Rédaction Claude** (`harvey/ultima/writer.py` + `prompts/writer_ultima.md`) :
  Claude répond d'abord aux 5 questions (ce que fait l'entreprise, ses clients, SEO
  déjà vendu, besoin réel, avantage pour le dirigeant), puis écrit UN email dans la
  langue du prospect, avec l'angle choisi selon son profil (8 angles, rotation pour ne
  pas envoyer le même argument à tous). Contrôles en code : fonctionnalités non
  livrées (Shopify/Webflow, garanties, page 1, backlinks, QR…), autre produit, lien
  suivi unique, longueur ; un brouillon refusé est réécrit une fois avec la raison.
- **Liens suivis** : `https://www.ultimaseoai.com/en/` (ou `/fr/`) + `utm_source=harvey`,
  `utm_medium=email`, `utm_campaign=ultima-<segment>-<langue>-<mois>`,
  `utm_content=<angle>`. Pas de redirection, pas de domaine tiers.
- **Funnel** (`harvey funnel`, `--import CSV`, `--json`) : découvertes → évaluées →
  qualifiées → contacts → emails vérifiés → rédigés → approuvés → envoyés → délivrés
  (envoyés − rebonds détectés, libellé « estimate ») → réponses → désinscriptions →
  clics → visites → inscriptions → clients payants. Taux calculés ; une donnée non
  importée reste « n/a », jamais 0. Ventilation par campagne × angle × langue.
- **Activation** (`harvey project activate ultima_seo_ai`) : réécrit produit/ICP,
  garde l'identité d'envoi et tous les réglages d'envoi, sauvegarde l'ancien fichier
  (`harvey.local.yaml.archive-<date>`) et met de côté les skills QRIBLY.
- `harvey project status|neutralize` : archive par projet, file d'attente par statut.
- Anti-doublon renforcé : jamais un 2ᵉ premier email à une même personne.

## 5. Mécanismes QRIBLY neutralisés

| Mécanisme | Neutralisation |
|---|---|
| Boucle `heartbeat` | refuse de démarrer si la config vend QRIBLY ; neutralise à chaque cycle |
| Emails en file (pending_review / approved) | `cancelled` avec raison `project_blocked`, conservés |
| Campagnes draft/active | `archived` ; Instantly : mise en pause via l'API au même moment |
| Envoi (`Sender._blocked`) | dernier verrou : projet ≠ Ultima ou texte citant QRIBLY → annulé |
| Approbation (CLI/dashboard) | `approve_outbox` neutralise d'abord : un email QRIBLY ne peut plus être approuvé |
| Writer | n'écrit jamais pour un prospect `legacy`/`qribly` |
| Handler | lit toujours les réponses (désinscriptions, rebonds, stop-on-reply) mais ne génère plus de réponse automatique pour un ancien prospect |
| Skills | un skill qui décrit QRIBLY n'entre plus dans aucun prompt |
| `harvey discover`, `harvey qualify`, `harvey train <url qribly>` | refus explicite |

Données QRIBLY conservées : entreprises, prospects, campagnes, emails envoyés,
conversations, statistiques, actions — consultables (dashboard, `harvey project status`).

## 6. Tests exécutés

- Suite existante avant modifications : **2610 passés, 26 ignorés**.
- Après modifications : **2637 passés, 26 ignorés** (2610 anciens inchangés + 27 nouveaux
  dans `tests/test_ultima_commercial.py`).
- Couverture des nouveaux tests : QRIBLY bloqué même si retiré de la config ; config QRIBLY
  refusée (boucle, discover, train) ; migration qui archive sans rien supprimer ;
  neutralisation idempotente ; aucun email QRIBLY envoyable ni approuvable ; email Ultima
  citant QRIBLY bloqué ; campagnes QRIBLY archivées ; Writer muet pour les anciens prospects ;
  skill QRIBLY ignoré ; découverte multilingue ; qualification (score expliqué, décideur jamais
  inventé, exclusions) ; rotation des angles ; lien UTM ; contrôles de brouillon ; rédaction →
  file d'approbation → approbation → envoi (fournisseur factice) ; disqualification sans appel
  modèle ; doublons bloqués ; désinscription respectée ; funnel sans confusion clic/inscription/
  client ; activation qui préserve SMTP et sauvegarde.
- Simulation CLI de bout en bout (base et config factices QRIBLY, aucun email) : statut →
  refus de `discover` → activation → neutralisation (2 emails annulés, 2 campagnes archivées,
  l'email déjà envoyé conservé) → estimation `--preset ultima` : 75 requêtes Serper ≈ 0,075 $.
- **Rédaction réelle par Claude** sur 2 agences fictives (`.example`), base temporaire,
  aucun envoi : un email FR (agence SEO, angle reporting client, score 83) et un email EN
  (agence web, angle upsell SEO, score 53), liens suivis corrects, statut `pending_review`.
- Aucun email réel envoyé, aucune campagne lancée, SMTP non touché.

## 7. Ce qui manque encore

- La base réelle n'a pas été vue : la migration v15 et la neutralisation s'appliqueront
  au premier lancement sur ta machine (`harvey project status` montre le résultat).
- Le site ultimaseoai.com n'était pas joignable depuis l'environnement de build : la
  fiche produit est vérifiée sur le code de l'application ; prix à revérifier sur la page
  Pricing avant la première campagne.
- Clics / visites / inscriptions / clients : Harvey ne les voit pas seul. Il faut exporter
  GA4 (par `utm_campaign`/`utm_content`) et les inscriptions/abonnements de l'app, puis
  `harvey funnel --import`. Une connexion directe (API GA4 ou endpoint de l'app) reste à faire.
- Le mode rédaction Ultima personnalisé exige un fournisseur natif (Gmail / Microsoft / SMTP).
  Sur Instantly, Harvey reste sur l'ancien Writer générique.
- Dashboard : statuts « Archived » et « Not a fit » affichés, mais pas encore d'onglet
  Funnel/Qualification (CLI uniquement).
- Taux de délivrabilité = estimation (envoyés − rebonds détectés) : pas d'accusés de remise.
- Plaintes spam : non visibles (pas de feedback loop) ; seuls rebonds et désinscriptions le sont.

## 8. Prochaines étapes pour lancer la prospection

1. `git pull` sur ta machine, puis `source .venv/bin/activate && pip install -e .`
2. `harvey project status` (voir l'archive QRIBLY) puis `harvey project activate ultima_seo_ai`
3. Vérifier `persona.name` / `persona.email` / adresse postale du footer dans `harvey.local.yaml`
4. `harvey project neutralize` puis `harvey outbox` (doit être vide de QRIBLY)
5. `harvey discover --preset ultima --provider serper --estimate`, puis sans `--estimate`
6. `harvey qualify --limit 50`, puis `harvey run` (ou dashboard) : rédaction → Outbox
7. Relire et approuver un premier lot à la main (`harvey outbox`), 10-20 emails/jour au début
8. Chaque semaine : export GA4 + inscriptions → `harvey funnel --import resultats.csv`
