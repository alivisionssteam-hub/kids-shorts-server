# Kids Shorts — serveur central V03 (Render gratuit)

Serveur qui détient la clé YouTube Data API v3 (elle n'est plus sur le
téléphone), recherche des vidéos courtes adaptées aux enfants à la demande,
les classifie prudemment (« auto » / « review ») et sert un catalogue JSON
que l'application Android Kids Shorts récupère puis filtre selon les
préférences parentales locales (langue, catégories, tranche d'âge,
validation manuelle, chaînes bloquées par les parents…).

- **Python bibliothèque standard uniquement, zéro dépendance pip** : pas
  d'installation, pas de chaîne d'approvisionnement à surveiller, image
  Docker minimale, audit facile. Le besoin (HTTP JSON, appels API REST,
  JSON sur disque) est entièrement couvert par la stdlib
  (`http.server`, `urllib`, `json`, `zoneinfo`).
- **Métadonnées uniquement** : API officielle YouTube Data API v3,
  aucun scraping, aucun téléchargement de vidéo.
- **Aucun secret dans le code** : `YOUTUBE_API_KEY` et `ADMIN_TOKEN`
  viennent uniquement des variables d'environnement.
- Catalogue initial **vide mais valide** : aucune fausse vidéo n'est
  servie par défaut.
- **Adapté à Render gratuit** (choix d'Ali pour la phase de test) :
  mémoire d'abord, disque best-effort, actualisation à la demande en
  arrière-plan single-flight. Blueprint `render.yaml` (service
  `kids-shorts-ali-server`, plan free, région frankfurt, URL prévue
  `https://kids-shorts-ali-server.onrender.com`, **non garantie** tant
  que le déploiement réel n'a pas confirmé le nom) et guide pas à pas
  [`DEPLOIEMENT_RENDER_GRATUIT.md`](DEPLOIEMENT_RENDER_GRATUIT.md).
  Archive prête à déposer sur GitHub : `kids-shorts-server-render.zip`
  (contenu à la racine, aucun secret).

## Endpoints

| Méthode | Chemin | Description |
|---|---|---|
| GET | `/health` | `{"status":"ok","service":"kids-shorts-server","version":"0.3.0","time":"<ISO8601 UTC>"}` — répond vite, ne déclenche **jamais** de recherche |
| GET | `/api/v1/catalog` | Catalogue, filtres optionnels `?language=fr\|en\|ar&category=<slug>&age=2-4\|5-7\|8-12`. Si vide/périmé et clé configurée : actualisation arrière-plan single-flight déclenchée, réponse **immédiate** |
| GET | `/api/v1/status` | Configuration, `refreshing`, `stale`, quota du jour, compteurs, dernière erreur (sans secret). Ne déclenche rien |
| POST | `/api/v1/admin/refresh` | Actualisation immédiate, en-tête `Authorization: Bearer <ADMIN_TOKEN>` (ou `X-Admin-Token`) |

Slugs de catégories exacts : `animaux`, `dessins-animes`, `sciences`,
`dessin`, `musique`, `espace`, `apprentissage`.

Réponse catalogue :

```json
{
  "generatedAt": "2026-12-26T20:00:00Z",
  "lastRefreshAt": "2026-12-26T06:00:00Z",
  "stale": false,
  "refreshing": false,
  "count": 1,
  "videos": [{
    "videoId": "…", "title": "…", "channelId": "…", "channelTitle": "…",
    "category": "animaux", "language": "fr",
    "ageBrackets": ["2-4", "5-7", "8-12"],
    "durationSeconds": 45, "madeForKids": true, "embeddable": true,
    "thumbnailUrl": "https://…", "publishedAt": "…",
    "classification": "auto", "reason": "auto_made_for_kids"
  }]
}
```

`stale=true` signifie : catalogue jamais actualisé, ou dernière
actualisation en échec (le dernier catalogue valide reste servi), ou
catalogue plus vieux que `CATALOG_STALE_HOURS` (12 h par défaut).
`refreshing` (additif V03, booléen, présent au catalogue **et** au
statut) vaut `true` pendant une actualisation auto ou admin : la
réponse catalogue est immédiate avec le catalogue actuel, éventuellement
vide après un réveil Render ; l'app garde son cache local et
réinterroge plus tard. Tous les champs V02 sont conservés.

Réponse statut (quota : voir section dédiée) :

```json
{
  "configured": true,
  "refreshing": false, "stale": false,
  "lastRefreshAt": "…", "nextRefreshAt": "…",
  "quota": {
    "dailyBudget": 42, "usedToday": 21, "remainingEstimate": 21,
    "searchCallsToday": 21, "unitsToday": 5,
    "searchDailyLimit": 100, "unitsDailyLimit": 10000,
    "searchDailyBudget": 42, "unitsDailyBudget": 100,
    "autoSearchCallsToday": 21, "autoSearchDailyBudget": 42
  },
  "catalogCount": 120, "autoCount": 40, "reviewCount": 80,
  "lastError": null
}
```

`POST /api/v1/admin/refresh` en cas de succès renvoie un résumé
`{searched, searches, added, auto, review, excluded, duplicates,
quotaUsed, searchCallsUsed, unitsUsed}` où `searched` = candidates
retournées par `search.list`, `searches` = nombre de recherches (21),
`quotaUsed` = appels `search.list` consommés (ressource limitante).

Erreurs, toujours au format `{"error":{"code":"…","message":"…"}}`,
sans jamais exposer de secret : `401 unauthorized` (jeton absent/faux),
`503 admin_disabled` (pas d'`ADMIN_TOKEN` sur le serveur),
`503 youtube_not_configured` (pas de clé YouTube),
`429 quota_budget_exceeded` / `youtube_quota_exceeded`,
`409 refresh_in_progress`, `400 invalid_filter`, `404 not_found`,
`413 request_too_large`, `429 rate_limited`.

## Classification prudente

Reprise et durcie des critères Android V01. Recherche officielle
uniquement : `search.list` (`part=snippet`, `type=video`,
`safeSearch=strict`, `videoEmbeddable=true`, `videoDuration=short`,
`relevanceLanguage`, termes enfants par catégorie/langue, **sans
pagination**), puis `videos.list`
(`part=snippet,contentDetails,status`, lots de 50) pour vérifier durée,
`status.embeddable` et `status.madeForKids`. Déduplication par
`videoId`, première catégorie/langue trouvée conservée.

**« auto »** uniquement si **tout** est vrai :

1. `embeddable=true` confirmé par `videos.list` ;
2. durée connue et ≤ 180 secondes ;
3. aucun signal inapproprié ni ambigu dans le titre/la chaîne
   (listes FR/EN/AR dans `app/classification.py`, reprises de la V01) ;
4. chaîne non bloquée côté serveur ;
5. **et** (`madeForKids=true` **ou** chaîne de confiance côté serveur).

**« review »** (invisible pour l'enfant tant qu'un parent ne valide pas
dans l'app), avec `reason` parmi : `review_duration_unknown`,
`review_duration_too_long`, `review_ambiguous_signal`,
`review_not_made_for_kids`, `review_made_for_kids_unknown`.

**Exclues** (jamais servies) : non intégrables ou statut d'intégration
inconnu (le contrat ne sert que `embeddable=true`), chaînes bloquées
côté serveur, signaux inappropriés évidents (horreur, violence, armes,
contenu sexuel, drogue/alcool, paris… en FR/EN/AR).

Codes `reason` des « auto » : `auto_made_for_kids`,
`auto_trusted_channel`.

**Tranches d'âge (`ageBrackets`) — heuristique, pas une garantie :**

- `2-4` uniquement pour une vidéo « auto » (donc `madeForKids` ou chaîne
  de confiance, sans signal ambigu, ≤ 180 s) **et** soit un signal
  tout-petits explicite (comptine, berceuse, bébé, toddler, nursery
  rhyme…), soit une catégorie douce (animaux, dessins animés, musique,
  apprentissage) avec durée ≤ 120 s ;
- un signal « plus grands » (expérience, quiz, documentaire…) retire le
  `2-4` ; en « review » il ne reste alors que `8-12` ;
- « review » sans signal particulier : `5-7` et `8-12`, jamais `2-4` ;
- « auto » sans signal particulier : `5-7` et `8-12`.

C'est un filtre de métadonnées : les parents gardent le dernier mot dans
l'app (validation manuelle possible, blocage vidéo/chaîne immédiat).

### Chaînes de confiance / bloquées

Fichiers éditables, livrés **vides** (aucune vraie chaîne n'est présentée
comme approuvée), relus à chaque actualisation sans redémarrage :

- `config/trusted_channels.json`
- `config/blocked_channels.json`

Format : `{"channels": [{"channelId": "UC…", "name": "Nom exact"}]}`
(`channelId` et/ou `name`, correspondance exacte uniquement).

## Quota YouTube Data API (modèle officiel)

Modèle vérifié le 2026-12-26 sur la documentation officielle Google :
<https://developers.google.com/youtube/data/determine_quota_cost>

- Allocation par défaut d'un projet : **100 appels `search.list`/jour**
  (bucket séparé, coût 1 par appel, chaque page supplémentaire
  compterait un appel — ce serveur ne pagine jamais) et **10 000
  unités/jour** pour les autres endpoints (`videos.list` = 1
  unité/appel).
- **Reset à minuit heure du Pacifique** : le comptage persistant du
  serveur utilise donc le jour à Los Angeles (`zoneinfo`
  America/Los_Angeles ; repli UTC documenté si la base tzdata est
  absente de l'environnement, ce qui reste prudent).

Plan d'actualisation par défaut : 7 catégories × 3 langues = **21
appels `search.list`** + `videos.list` par lots de 50 sur les candidates
dédupliquées (au plus 210 candidates avec `maxResults=10`, donc au plus
**5 appels = 5 unités**). Une actualisation consomme donc 21/100 appels
search et ≤ 5/10 000 unités : très confortable, y compris avec quelques
actualisations manuelles.

Garde-fous serveur (adaptés à l'éphémère Render gratuit) :

- budget **dur** configurable `SEARCH_DAILY_BUDGET` (défaut **42**
  appels search/jour Pacifique **et par vie de processus** : 2
  actualisations complètes, auto + admin inclus, sous la limite Google
  de 100), plafond automatique `AUTO_SEARCH_DAILY_BUDGET` (défaut 42,
  borné en plus par le budget dur) et `UNITS_DAILY_BUDGET` (défaut code
  9000, **100 dans `render.yaml`**, très au-dessus des ≤ 10 unités
  réelles de 2 actualisations) ;
- une actualisation automatique ne démarre que si le budget restant
  couvre les **21 recherches entières** (pas d'actualisation partielle
  qui gaspillerait du quota) ;
- catalogue vide/jamais actualisé après un réveil = actualisation
  autorisée immédiatement (parcours normal, première utilisation
  préservée) ; renouvellement d'un catalogue non vide périmé seulement
  après **cooldown minimal** (défaut 6 h depuis la dernière tentative,
  succès ou échec) **et** dans une nouvelle **fenêtre déterministe de
  6 h UTC** (00/06/12/18 h, au plus une tentative auto par fenêtre) ;
- comptage séparé `searchCallsToday` / `unitsToday` /
  `autoSearchCallsToday` en **mémoire d'abord**, incrémenté **avant**
  chaque appel, persisté en best-effort dans `data/state.json` quand le
  disque le permet (local/Docker) ;
- contrôle du budget avant chaque appel, arrêt propre avant dépassement ;
  l'admin contourne cooldown et fenêtre, jamais le budget dur ni l'auth ;
- aucun retry en boucle sur erreur quota/clé : première erreur = arrêt,
  dernier catalogue valide conservé et servi avec `stale=true`, erreur
  visible dans `/api/v1/status` (`lastError`, sans secret), cooldown
  après échec aussi ;
- **risque résiduel honnête** : le compteur mémoire est perdu à chaque
  veille Render ; des réveils répétés espacés de plus de 15 min le même
  jour Pacifique peuvent consommer plus que 42 recherches (borne
  théorique : 21 par réveil suivi d'une demande de catalogue, jusqu'aux
  100 gratuites). Conséquence réelle : quota YouTube épuisé jusqu'à
  minuit Pacifique, **aucun coût financier**, cache local Android en
  relais. Aucune garantie plus forte n'est possible sans persistance ;
- dans `/api/v1/status`, `quota.dailyBudget` / `usedToday` /
  `remainingEstimate` désignent les **appels `search.list`** (ressource
  limitante) ; les champs `searchCallsToday`, `unitsToday`,
  `searchDailyLimit=100`, `unitsDailyLimit=10000` donnent le détail.

## Variables d'environnement

Voir `.env.example` (copier en `.env`, jamais versionné ni partagé) :

| Variable | Défaut | Rôle |
|---|---|---|
| `YOUTUBE_API_KEY` | vide | Clé Data API v3. Vide = non configuré (catalogue servi, aucune recherche) |
| `ADMIN_TOKEN` | vide | Jeton admin. Vide = endpoint admin désactivé (503) |
| `HOST` / `PORT` | `127.0.0.1` / `8080` | Écoute. Sur Render : `HOST=0.0.0.0`, `PORT` fourni par Render (défaut 10000), jamais figé dans `render.yaml` ni le `Dockerfile` |
| `DATA_DIR` / `CONFIG_DIR` | `data` / `config` | Persistance / listes de chaînes |
| `SEARCH_DAILY_BUDGET` | `42` | Budget dur appels search/jour Pacifique et par vie de processus (auto + admin) |
| `AUTO_SEARCH_DAILY_BUDGET` | `42` | Plafond des actualisations automatiques (borné par le budget dur) |
| `UNITS_DAILY_BUDGET` | `9000` (100 sur Render) | Unités/jour max côté serveur |
| `MAX_RESULTS_PER_SEARCH` | `10` | Résultats par recherche (1–50) |
| `CATALOG_STALE_HOURS` | `12` | Âge après lequel un catalogue non vide est périmé |
| `AUTO_REFRESH_COOLDOWN_HOURS` | `6` | Cooldown minimal entre tentatives automatiques (+ fenêtre 6 h UTC) |
| `REFRESH_INTERVAL_HOURS` | `24` (0 sur Render) | Planificateur interne de vérification optionnel (0 = à la demande uniquement) |
| `INITIAL_REFRESH_DELAY_SECONDS` | `3600` | Délai avant la 1re vérification du planificateur (l'à-la-demande n'attend pas) |
| `RATE_LIMIT_PER_MINUTE` | `120` | Limitation de débit par IP (`/health` exempté) |
| `CORS_ALLOWED_ORIGINS` | vide | Origines CORS exactes ; vide = aucune (l'app Android n'en a pas besoin) |

La clé YouTube est envoyée à Google en en-tête `X-Goog-Api-Key`,
jamais dans l'URL, jamais journalisée, jamais renvoyée au client.
Les journaux ne contiennent que méthode et chemin (sans requête).

## Guide pas à pas : clé Google Cloud

1. Aller sur <https://console.cloud.google.com/> avec un compte Google,
   créer un projet (par exemple « kids-shorts »).
2. Menu « API et services » → « Bibliothèque » → chercher
   **YouTube Data API v3** → **Activer**.
3. « API et services » → « Identifiants » → « Créer des identifiants »
   → **Clé API**. Copier la clé (elle ne sera mise que dans le `.env`
   du serveur, jamais dans l'app ni dans le code).
4. **Restreindre la clé** (fortement recommandé) : ouvrir la clé →
   « Restrictions relatives aux API » → limiter à **YouTube Data API
   v3** uniquement. Si l'hébergeur a une IP fixe, ajouter aussi une
   restriction d'adresse IP serveur.
5. Générer un jeton admin long et aléatoire, par exemple
   `openssl rand -hex 32`.
6. Renseigner `YOUTUBE_API_KEY` et `ADMIN_TOKEN` dans le `.env` du
   serveur (voir ci-dessous), redémarrer, puis vérifier `/health`,
   `/api/v1/status` (`configured: true`) et lancer la première
   actualisation.

## Lancer en local (sans Docker)

Prérequis : Python 3.11+ (testé avec 3.12), rien à installer.

```bash
cd kids-shorts-server
cp .env.example .env   # puis remplir YOUTUBE_API_KEY et ADMIN_TOKEN
set -a; . ./.env; set +a
python3 main.py
```

Sans clé ni jeton, le serveur démarre quand même : `/health`,
`/api/v1/catalog` (vide, valide) et `/api/v1/status`
(`configured: false`) répondent ; l'actualisation admin répond 503/401
avec un code clair. C'est le mode de test local livré.

Vérifications :

```bash
curl http://127.0.0.1:8080/health
curl http://127.0.0.1:8080/api/v1/status
curl "http://127.0.0.1:8080/api/v1/catalog?language=fr&category=animaux&age=5-7"
curl -X POST -H "Authorization: Bearer VOTRE_ADMIN_TOKEN" \
     http://127.0.0.1:8080/api/v1/admin/refresh
```

## Déployer avec Docker

```bash
cd kids-shorts-server
cp .env.example .env   # remplir les deux secrets
docker compose up -d --build
curl http://127.0.0.1:8080/health
docker compose logs -f
```

Le `Dockerfile` ne fige pas `PORT` (Render le fournit) et ne déclare
aucun `VOLUME` (éphémère sur Render gratuit) ; son `HEALTHCHECK` suit
`$PORT`. Le `docker-compose.yml` (local) publie le port en
`127.0.0.1:8080` uniquement :
pour un accès depuis Internet (le téléphone), mettre un **reverse proxy
HTTPS** devant (Caddy, Nginx, Traefik…) avec un nom de domaine, et ne
jamais exposer l'endpoint admin sans HTTPS. Les données persistent dans
`./data` (volume), les listes de chaînes dans `./config` (lecture
seule dans le conteneur). L'image tourne en utilisateur non-root et
inclut un `HEALTHCHECK` sur `/health`.

## Actualisation : à la demande d'abord (Render gratuit)

**Mécanisme principal** : `GET /api/v1/catalog` avec catalogue vide
(après veille) ou périmé déclenche une actualisation en arrière-plan
**single-flight** (les demandes simultanées ne doublent jamais le
refresh) et répond immédiatement avec `refreshing=true`. `/health` et
`/api/v1/status` ne déclenchent jamais de recherche. Sur Render gratuit
le processus dort après 15 min sans trafic : aucun cron quotidien
interne fiable n'est prétendu, `render.yaml` met donc
`REFRESH_INTERVAL_HOURS=0`.

Voies complémentaires, au choix :

1. **Planificateur interne optionnel** (local/Docker toujours éveillé,
   `REFRESH_INTERVAL_HOURS>0`) : vérification périodique appliquant la
   même décision prudente (cooldown, fenêtre 6 h, budget), première
   vérification différée de `INITIAL_REFRESH_DELAY_SECONDS`. Il ne
   contourne rien.
2. **Cron** (planificateur interne désactivé,
   `REFRESH_INTERVAL_HOURS=0`) :

   ```cron
   15 6 * * * curl -fsS -X POST -H "Authorization: Bearer VOTRE_ADMIN_TOKEN" https://votre-domaine.example/api/v1/admin/refresh
   ```

3. **systemd timer** : un service `oneshot` lançant le même `curl`,
   déclenché par un `.timer` quotidien (`OnCalendar=daily`,
   `Persistent=true`). Le jeton doit alors vivre dans un fichier
   protégé (`EnvironmentFile=` en `chmod 600`), pas dans l'unité
   versionnée.

## Données : mémoire d'abord, disque best-effort

- Source de vérité pendant la vie du processus : **mémoire** (catalogue,
  quota, dernière erreur). Démarrage rapide, aucune erreur si `data/`
  est absent, vide, en lecture seule ou réinitialisé.
- `data/catalog.json` / `data/state.json` : cache best-effort en écriture
  atomique, relu au démarrage s'il existe encore (local/Docker avec
  volume). Sur Render gratuit le disque est éphémère : catalogue et
  compteur repartent de zéro à chaque veille, puis reconstruction à la
  demande (risque quota résiduel ci-dessus).
- Sauvegarde locale : copier le dossier `data/` (et `config/`) ;
  restauration : remettre les fichiers, redémarrer. Le `.env` se
  sauvegarde à part, en lieu sûr, jamais dans un dépôt Git
  (`.gitignore` couvre `.env`, `data/*` sauf `.gitkeep`, et `*.zip`).

## Sécurité

Limitation de débit par IP, en-têtes de sécurité (`nosniff`, `DENY`,
`Referrer-Policy: no-referrer`, CSP `default-src 'none'`,
`Cache-Control: no-store`), CORS restreint aux origines exactes
configurées (aucune par défaut), taille de requête limitée (16 Kio),
timeouts sortants (15 s), comparaison du jeton admin en temps constant,
erreurs JSON sans secret, journaux sans en-têtes. Le catalogue et le
statut sont publics en lecture (aucune donnée personnelle) ; seul
l'endpoint admin exige le jeton. En production : HTTPS obligatoire via
reverse proxy.

## Déployer sur Render gratuit (phase de test, choix d'Ali)

Guide complet pas à pas pour Ali (non développeur) :
[`DEPLOIEMENT_RENDER_GRATUIT.md`](DEPLOIEMENT_RENDER_GRATUIT.md) — clé
Google Cloud restreinte, dépôt GitHub privé avec le contenu de
`kids-shorts-server-render.zip` à la racine (`render.yaml` et
`Dockerfile` visibles), compte Render sans carte, **New → Blueprint**,
vérification plan **Free** et nom exact `kids-shorts-ali-server`, saisie
de `YOUTUBE_API_KEY` et `ADMIN_TOKEN` dans Render uniquement, contrôle
de l'URL exacte puis `/health` et `/api/v1/status`.

Limites du gratuit vérifiées le 26/12/2026 sur la doc officielle Render
(<https://render.com/docs/free>, blueprint-spec, web-services, regions) :
veille après 15 min sans trafic entrant, réveil ≈ 1 minute avec page de
chargement navigateur ; système de fichiers éphémère perdu à chaque
veille/redémarrage/redéploiement, pas de disque persistant ; 750 heures
d'instance gratuites/workspace/mois calendaire (la veille ne consomme
pas), suspension ensuite jusqu'au mois suivant ; bande passante sortante
et minutes pipeline dans les montants inclus du workspace (Hobby 0 $ :
5 Go + 500 minutes), sans moyen de paiement un dépassement suspend les
services gratuits / désactive les builds plutôt que de facturer ;
0,1 CPU / 512 Mo, une seule instance, pas de shell SSH ni de one-off
jobs, redémarrage possible à tout moment ; région frankfurt choisie
(plus proche du Maroc), non modifiable après création. Selon un article
officiel Render, pas de carte requise pour le free ; si Render en
demande une, Ali s'arrête et le signale, rien n'est souscrit. URL prévue
`https://kids-shorts-ali-server.onrender.com` **non garantie** : si
Render attribue un suffixe différent, l'URL réelle part à Muse pour une
V04 Android, sans renommage au hasard. Aucun compte n'a été créé et rien
n'a été déployé par Muse : ces étapes appartiennent à Ali.

## Frais d'hébergement

Prix vérifiés le **26 décembre 2026** sur les pages officielles des
fournisseurs. Les taxes éventuelles, les frais bancaires et la
conversion en dirhams ne sont pas inclus ; l'acceptation d'une carte
émise au Maroc n'est garantie par aucune des pages officielles lues
(activer les paiements internationaux/e-commerce auprès de la banque).

### Recommandé, le plus simple : Render payant minimal — 7,25 $/mois

- Workspace Hobby 0 $/mois + instance `0.5c-512mb` (0,5 CPU / 512 Mo)
  **7 $/mois** + disque persistant **0,25 $/Go/mois** (1 Go suffit) =
  **7,25 $/mois** vérifiés. Bande passante sortante Hobby : 5 Go/mois
  inclus, puis 0,15 $/Go (le trafic familial reste très en dessous).
- Service toujours actif (pas d'endormissement), URL
  `https://…onrender.com` avec HTTPS automatique : **aucun domaine à
  acheter**. Disque persistant à attacher au dossier `data/`.
- Paiement par carte de crédit/débit majeure, avec un contrôle de 1 $
  remboursé à l'ajout de la carte.
- Le palier gratuit Render (0 $), **choisi par Ali pour la phase de
  test** et adapté ci-dessus (à-la-demande, mémoire d'abord), s'endort
  après 15 minutes sans trafic (réveil ≈ 1 minute) et son système de
  fichiers est éphémère : catalogue reconstruit à chaque réveil, risque
  quota résiduel borné et documenté. Le payant ci-dessus reste l'option
  « toujours actif + persistant » si le test convainc, à décider avec
  Ali, coûts présentés avant tout engagement.
- Sources officielles : https://render.com/pricing#compute-pricing ,
  https://render.com/docs/free , https://render.com/docs/disks ,
  https://render.com/docs/your-first-deploy

### Alternative 0 € : Oracle Cloud Always Free

- **0 €/mois sans limite de durée** pour les ressources Always Free
  (VM ARM Ampere A1 jusqu'à 2 OCPU / 12 Go RAM, ou VM AMD Micro ;
  200 Go de stockage bloc au total). L'essai séparé de 300 $/30 jours
  ne doit pas servir à créer de ressources payantes.
- Conditions vérifiées : carte de crédit (ou débit fonctionnant comme
  un crédit) exigée à l'inscription, cartes prépayées/virtuelles
  refusées, retenue d'autorisation temporaire possible (montant non
  indiqué officiellement, levée typiquement sous 3 à 5 jours) ; VM
  limitée à la région d'origine du compte ; risque documenté d'erreur
  « out of host capacity » ; une VM jugée inactive (CPU/réseau/mémoire
  < 20 % sur 7 jours) peut être récupérée par Oracle — risque réel
  pour un serveur familial peu sollicité.
- Aucun sous-domaine HTTPS fourni : il faut administrer la VM
  (Docker, reverse proxy, certificat) et probablement un nom de
  domaine (prix non vérifié ici, poste optionnel).
- Sources officielles :
  https://www.oracle.com/africa/cloud/free/ ,
  https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm

### Écarté pour l'instant : Hetzner Cloud

Techniquement adapté, mais le 26/12/2026 la page officielle indiquait
le plus petit serveur (CPX02, 1 vCPU / 1 Go / 20 Go) comme
**actuellement non commandable**, et son prix mensuel n'a pas pu être
vérifié sur la page officielle récupérée (IPv4 primaire vérifiée :
0,50 €/mois HT en supplément ; facturation EUR/USD uniquement, prix
HT, facture sans TVA pour un résident du Maroc selon la doc Hetzner).
À réévaluer seulement si la disponibilité revient, en reconfirmant le
prix dans la console avant commande. Sources :
https://www.hetzner.com/cloud/ ,
https://docs.hetzner.com/cloud/servers/overview/ ,
https://docs.hetzner.com/general/billing-and-account-management/billing-at-hetzner/value-added-tax/

### Quota YouTube : gratuit et confortable

Allocation par défaut d'un projet : **100 appels `search.list`/jour**
(bucket séparé) et **10 000 unités/jour** pour les autres endpoints
(`videos.list` = 1 unité), reset à minuit heure du Pacifique
(source : https://developers.google.com/youtube/data/determine_quota_cost).
Une actualisation quotidienne consomme 21 appels search et au plus
5 unités : aucun audit d'augmentation de quota n'est nécessaire
(https://developers.google.com/youtube/data/guides/quota_and_compliance_audits).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

**45 tests** : unitaires (classification auto/review/exclu FR/EN/AR,
doublons, quota et jour Pacifique, durée ISO 8601, construction des
requêtes, `ageBrackets`), intégration locale réelle (serveur sans clé
sur port libre : `/health`, catalogue vide valide, statut
`configured=false`, admin 401/503) et adaptation Render gratuit
(`tests/test_render_free.py` : réveil catalogue vide → un seul refresh
malgré 5 demandes concurrentes, réponse immédiate `refreshing=true`,
cooldown/fenêtre 6 h/budget dur et auto, admin contourne le cooldown
mais pas le budget, `PORT` personnalisé écouté sur 0.0.0.0, démarrage
sans `data/` et `data/` inscriptible impossible — simulé par un chemin
bloqué, valable même en root —, fichiers de données corrompus ignorés,
`/health` et `/status` sans recherche, erreur quota → catalogue stale
servi sans retry, contenu du `render.yaml`). Le chemin de recherche
complet est testé avec un **transport HTTP mocké et des réponses API
simulées** (`tests/fixtures/`) : **aucun appel réel à YouTube** n'est
effectué par les tests, et aucune vraie clé n'est nécessaire.

## Limites connues

- Non testé avec une vraie clé YouTube (aucune fournie) ni en
  déploiement réel : endpoints, paramètres et gestion d'erreurs sont
  implémentés et testés sur réponses simulées, mais aucun appel réel
  `search.list`/`videos.list` n'a été observé. Déploiement Render réel,
  cold start réel et disponibilité du nom `kids-shorts-ali-server` chez
  Render : inconnus tant qu'Ali n'a pas fait les étapes du guide.
- Sur Render gratuit, compteur quota et catalogue sont perdus à chaque
  veille : le risque quota résiduel (réveils répétés) est borné par les
  100 recherches gratuites/jour et sans coût financier, mais aucune
  garantie plus forte n'existe sans persistance (voir section quota).
- La classification repose sur les métadonnées (titre, chaîne,
  `madeForKids`) : elle ne « voit » pas la vidéo. Le mode validation
  manuelle et le blocage parental dans l'app restent la protection
  finale.
- `madeForKids` peut être absent de la réponse API : la vidéo part
  alors en « review », jamais en « auto » (sauf chaîne de confiance).
