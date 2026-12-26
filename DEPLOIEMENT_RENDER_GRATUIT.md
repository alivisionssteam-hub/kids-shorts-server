# Kids Shorts — déployer le serveur sur Render GRATUIT (guide pas à pas)

Ce guide met en ligne le serveur Kids Shorts sur l'offre **gratuite** de
Render, pour la **phase de test**. Aucune étape ne doit coûter d'argent :
si un écran demande une carte bancaire, un plan payant ou une option
payante, **arrêtez-vous et signalez-le à Muse** (capture d'écran sans
secret) au lieu de valider.

- Nom du service imposé, exact, partout : **`kids-shorts-ali-server`**
- Adresse prévue (pas encore en ligne, **pas garantie** — voir étape 5) :
  `https://kids-shorts-ali-server.onrender.com`
- Durée estimée : 20 à 40 minutes, sans coder.
- Vous aurez besoin de : un compte Google, un compte GitHub gratuit
  (à créer si besoin), un compte Render gratuit (à créer), et l'archive
  `kids-shorts-server-render.zip` fournie par Muse, décompressée sur
  votre ordinateur.

> **Règle d'or des secrets.** Deux secrets existent : la **clé YouTube**
> (étape 1) et le **jeton admin** (étape 4). Ne les envoyez **jamais**
> à Muse, ne les mettez **jamais** dans GitHub, dans l'APK, dans une
> capture d'écran ou dans un message. Ils ne sont collés qu'à un seul
> endroit : les champs prévus par Render à l'étape 4. En cas de
> blocage, envoyez à Muse l'URL exacte, le message d'erreur ou une
> capture — **jamais** la clé ni le jeton.

## Ce que « gratuit » veut dire ici (limites vérifiées le 26/12/2026)

Sources officielles Render : <https://render.com/docs/free>,
<https://render.com/docs/blueprint-spec>,
<https://render.com/docs/web-services>,
<https://render.com/docs/regions>.

- **Veille** : après **15 minutes sans visite**, le service s'endort.
  La première visite suivante le réveille en **environ 1 minute**
  (page de chargement dans le navigateur pendant le réveil). C'est
  normal, ce n'est pas une panne.
- **Catalogue perdu à la veille** : le disque gratuit est éphémère
  (perdu à chaque veille, redémarrage ou redéploiement, pas de disque
  persistant). À chaque réveil, le catalogue repart vide puis se
  reconstruit tout seul à la première demande de l'application
  (recherche YouTube en arrière-plan). L'application garde entre-temps
  son cache local.
- **750 heures d'instance gratuites par mois** et par workspace ; le
  service en veille ne consomme pas. Au-delà, suspension jusqu'au mois
  suivant (pas de facture surprise sans moyen de paiement : sans carte,
  un dépassement suspend les services gratuits / désactive les builds
  plutôt que de facturer).
- Bande passante sortante et minutes de build comptent dans les montants
  inclus du workspace (Hobby 0 $ : 5 Go de bande passante et 500 minutes
  de pipeline inclus). Pour un usage familial, on reste très en dessous.
- Petite machine : **0,1 CPU / 512 Mo**, **une seule instance**, pas
  d'accès shell SSH, pas de tâches ponctuelles, redémarrage possible à
  tout moment par Render.
- Région choisie : **frankfurt** (la plus proche du Maroc parmi oregon,
  ohio, virginia, frankfurt, singapore). La région **ne peut plus être
  changée** après création.
- Selon un article officiel Render, le gratuit ne demande **pas de
  carte** (<https://render.com/articles/platforms-with-a-real-free-tier-for-developers-in-2026>).
  Formulation prudente : si Render vous demande quand même une carte à
  l'inscription, **arrêtez-vous, n'ajoutez rien, et signalez-le à
  Muse**.
- Ce n'est **pas une offre de production** : c'est un test. Aucun
  paiement, aucune option payante, sans votre accord explicite et les
  coûts présentés avant.

Côté YouTube : le quota gratuit est de **100 recherches/jour** (remise à
zéro à minuit heure du Pacifique). Une reconstruction complète du
catalogue consomme 21 recherches. Le serveur se limite lui-même à 42
recherches par jour et par « vie » du processus ; mais comme le compteur
est perdu à chaque veille, des réveils répétés le même jour (espacés de
plus de 15 minutes) peuvent consommer davantage, jusqu'à épuiser les
100 recherches gratuites. Conséquence réelle : plus de nouveau catalogue
jusqu'à minuit Pacifique, **aucun coût financier**, et l'application
continue avec son cache local. C'est la limite honnête du gratuit sans
disque persistant.

---

## Étape 1 — Clé Google Cloud (YouTube Data API v3)

1. Allez sur <https://console.cloud.google.com/> avec votre compte
   Google. Créez un projet (menu du haut → « Nouveau projet »), par
   exemple nommé `kids-shorts`. **N'activez pas la facturation** : elle
   n'est pas nécessaire pour ce quota gratuit. Si un écran l'exige,
   arrêtez-vous et signalez-le à Muse.
2. Menu « API et services » → « Bibliothèque » → cherchez
   **YouTube Data API v3** → cliquez **Activer**.
3. « API et services » → « Identifiants » → « Créer des identifiants »
   → **Clé API**. Copiez la clé affichée dans un endroit sûr
   (gestionnaire de mots de passe). Ne l'envoyez à personne.
4. **Restreignez la clé** (important) : cliquez sur la clé créée →
   « Restrictions relatives aux API » → « Restreindre la clé » →
   cochez uniquement **YouTube Data API v3** → Enregistrer.

**Résultat attendu :** une clé API restreinte à YouTube Data API v3,
conservée chez vous. **En cas de blocage :** envoyez à Muse le message
d'erreur exact ou une capture **sans la clé visible**.

## Étape 2 — Dépôt GitHub gratuit avec le contenu de l'archive

Render déploie depuis un dépôt Git. On met donc le contenu de l'archive
sur GitHub (gratuit), en dépôt **privé** de préférence.

1. Si vous n'avez pas de compte GitHub, créez-en un gratuitement sur
   <https://github.com/> (aucune carte, aucun plan payant : choisissez
   l'offre gratuite si elle est proposée).
2. Décompressez `kids-shorts-server-render.zip` sur votre ordinateur.
   Vous obtenez des fichiers et dossiers, dont `render.yaml` et
   `Dockerfile`.
3. Sur GitHub : bouton **New** (nouveau dépôt). Nom suggéré :
   `kids-shorts-server`. Visibilité : **Private**. Ne cochez pas
   d'options payantes. Créez le dépôt (sans README initial si GitHub le
   propose, pour partir d'un dépôt vide).
4. Dans le dépôt vide : **Add file → Upload files**. Déposez le
   **contenu** du dossier décompressé (tous les fichiers et dossiers),
   **pas** le fichier `.zip` lui-même, et **pas** un dossier parent :
   `render.yaml` et `Dockerfile` doivent se retrouver **à la racine**
   du dépôt, visibles dans la liste des fichiers, pas dans un
   sous-dossier.
5. Validez l'envoi (« Commit changes »), puis vérifiez la liste à la
   racine du dépôt. Vous devez voir notamment :
   `render.yaml`, `Dockerfile`, `main.py`, `README.md`,
   `DEPLOIEMENT_RENDER_GRATUIT.md`, `.env.example`, `.gitignore`,
   `docker-compose.yml`, et les dossiers `app/`, `config/`, `tests/`,
   `data/`. (Si `.env.example` ou `.gitignore` manquent parce que votre
   ordinateur masque les fichiers commençant par un point, ce n'est pas
   bloquant : signalez-le simplement à Muse. En revanche, `render.yaml`
   et `Dockerfile` à la racine sont indispensables.)
6. **Ne déposez jamais** de fichier `.env`, ni la clé YouTube, ni le
   jeton admin dans GitHub. L'archive n'en contient aucun : si vous
   voyez un fichier `.env` (sans `.example`), ne l'envoyez pas et
   signalez-le à Muse.

**Résultat attendu :** dépôt privé avec `render.yaml` et `Dockerfile`
visibles à la racine. **En cas de blocage :** capture de la liste des
fichiers du dépôt (aucun secret n'y figure) ou message d'erreur exact.

## Étape 3 — Compte Render gratuit (sans carte)

1. Allez sur <https://render.com/> et créez un compte gratuit (vous
   pouvez vous inscrire avec GitHub, ce qui simplifie l'étape 4).
2. **N'ajoutez aucune carte bancaire.** Si Render demande une carte, un
   plan payant ou une option payante à un moment quelconque :
   **arrêtez-vous et signalez-le à Muse**. Ne souscrivez rien.
3. Vérifiez que votre workspace est bien sur l'offre gratuite
   (Hobby 0 $) si l'écran l'affiche.

**Résultat attendu :** accès au tableau de bord Render, sans carte
ajoutée. **En cas de blocage :** capture de l'écran qui bloque (sans
secret) ou message exact.

## Étape 4 — Créer le service avec le Blueprint

1. Dans Render : **New → Blueprint**.
2. Connectez votre compte GitHub si Render le demande, et autorisez
   l'accès au dépôt `kids-shorts-server` (dépôt privé : c'est normal
   que Render demande cette autorisation ; limitez-la à ce dépôt si
   GitHub propose le choix).
3. Sélectionnez le dépôt. Render lit le fichier `render.yaml` à la
   racine et propose de créer le service. **Avant de valider, vérifiez
   à l'écran :**
   - nom du service : exactement **`kids-shorts-ali-server`** ;
   - plan : **Free** (gratuit) — si autre chose est affiché,
     arrêtez-vous et signalez-le à Muse ;
   - région : **frankfurt** si elle est affichée.
4. Render demande alors les deux valeurs secrètes prévues par le
   Blueprint :
   - `YOUTUBE_API_KEY` : collez la clé de l'étape 1.
   - `ADMIN_TOKEN` : collez un **jeton long et aléatoire** que vous
     générez vous-même, par exemple avec le générateur de mots de passe
     de votre gestionnaire de mots de passe (32 caractères ou plus, sans
     espaces). Conservez-le dans votre gestionnaire : il sert uniquement
     à forcer une actualisation manuelle. Ne l'envoyez jamais à Muse,
     ne le mettez jamais dans GitHub. N'utilisez pas un site « générateur
     de mots de passe » au hasard.
   Les autres réglages (budget quota prudent, cooldown, etc.) sont déjà
   dans `render.yaml` : rien d'autre à remplir.
5. Validez la création (bouton du type « Apply » / « Create »). Le
   premier déploiement démarre : construction de l'image Docker puis
   démarrage. Comptez quelques minutes.

**Résultat attendu :** un service `kids-shorts-ali-server` en plan Free,
en cours de déploiement puis « Live ». **En cas de blocage :** message
d'erreur exact ou capture **sans les champs de secrets remplis** ;
précisez à quelle sous-étape vous êtes bloqué.

## Étape 5 — Vérifier l'adresse exacte du service

1. Sur la page du service, Render affiche son URL publique. Notez-la
   **exactement**.
2. Elle doit être : `https://kids-shorts-ali-server.onrender.com`
3. **Si l'URL diffère** (par exemple un suffixe ajouté parce que le nom
   était déjà pris chez Render) : **arrêtez-vous là**. Ne renommez pas
   le service au hasard, ne créez pas un deuxième service. Envoyez
   l'URL exacte affichée à Muse : l'application Android devra être
   reconstruite avec cette vraie adresse (version V04). L'URL prévue
   n'était pas garantie, c'est le cas prévu.

**Résultat attendu :** URL exacte confirmée identique à celle prévue,
ou URL réelle envoyée à Muse. **En cas de blocage :** l'URL affichée
par Render (elle n'est pas secrète) et une capture de la page du service.

## Étape 6 — Vérifier que le serveur répond

Dans votre navigateur, ouvrez successivement (remplacez le domaine si
l'étape 5 a donné une autre URL — mais dans ce cas, attendez d'abord la
V04 de Muse) :

1. `https://kids-shorts-ali-server.onrender.com/health`
   - Si le service dormait, une page de chargement Render peut
     s'afficher environ 1 minute : attendez, puis la réponse arrive.
   - **Résultat attendu :** un petit texte JSON du type
     `{"status":"ok","service":"kids-shorts-server","version":"0.3.0",...}`.
     Cette page ne déclenche aucune recherche YouTube.
2. `https://kids-shorts-ali-server.onrender.com/api/v1/status`
   - **Résultat attendu :** `"configured": true` (la clé YouTube est
     bien prise en compte), `"refreshing": false` au repos,
     `"catalogCount": 0` au tout début (normal : rien n'a encore été
     cherché), `"lastError": null`, et les compteurs quota à 0.
   - Si `"configured": false` : la clé n'a pas été enregistrée dans
     Render. Ne l'envoyez pas à Muse ; signalez simplement ce résultat,
     Muse vous dira où la recoller dans Render.
3. Première actualisation : elle part **automatiquement** à la première
   demande de catalogue. Ouvrez
   `https://kids-shorts-ali-server.onrender.com/api/v1/catalog` :
   réponse immédiate, éventuellement vide avec `"refreshing": true` et
   `"stale": true` pendant que la recherche tourne en arrière-plan
   (21 recherches, de quelques secondes à environ une minute selon la
   machine gratuite). Réouvrez `/api/v1/status` après une minute :
   `"catalogCount"` doit être devenu supérieur à 0, avec des compteurs
   `"autoCount"` / `"reviewCount"`, et `"lastError": null`.
   - Si `"lastError"` contient un code (par exemple
     `youtube_api_key_invalid` ou `youtube_quota_exceeded`), envoyez à
     Muse ce code et le message affiché — **jamais la clé**.
4. Optionnel, seulement si vous voulez forcer une actualisation
   manuelle (l'admin contourne le délai d'attente, pas le budget
   quota) : dans un terminal, avec votre jeton à la place de
   `<VOTRE_JETON_ADMIN>` :

   ```bash
   curl -X POST -H "Authorization: Bearer <VOTRE_JETON_ADMIN>" https://kids-shorts-ali-server.onrender.com/api/v1/admin/refresh
   ```

   **Ne partagez jamais cette commande une fois le jeton collé dedans**
   (ni capture, ni message). En cas d'erreur, envoyez uniquement le
   code/message renvoyé, sans la commande remplie.

**Résultat attendu :** `/health` OK, `configured: true`, catalogue
rempli après la première demande. **En cas de blocage :** URL testée,
réponse affichée (ou capture) et heure approximative — sans secret.

## Étape 7 — Installer l'APK V03 et tester

1. Installez l'APK Kids Shorts V03 fourni par Muse (zéro configuration :
   aucune clé, aucune adresse à saisir dans le téléphone).
2. Première ouverture : soyez patient. Si le serveur dormait, le réveil
   prend environ 1 minute, puis la première recherche du catalogue
   tourne en arrière-plan ; l'application peut d'abord montrer son
   cache local ou un catalogue en cours de chargement.
3. Vérifiez ensuite le flux : vidéos proposées selon vos réglages
   parentaux (langue, catégories, âge), lecture verticale, blocages,
   minuteur, code PIN parent.
4. Testez aussi un deuxième lancement après plus de 15 minutes sans
   utiliser l'application : c'est le cas « réveil + catalogue
   reconstruit », normal sur le gratuit.
5. Rapportez à Muse ce que vous voyez exactement : délais, nombre de
   vidéos, messages d'erreur éventuels (sans secret), modèle de
   téléphone. Ne validez aucune option payante Render ou Google en
   chemin.

---

## Rappels de sécurité et de coût

- **Gratuit uniquement** : vérifiez « Free » avant chaque validation ;
  aucune carte, aucun plan payant, aucune option payante sans accord
  explicite de votre part et coûts présentés avant.
- La clé YouTube et le jeton admin ne vivent que dans Render (et dans
  votre gestionnaire de mots de passe). Jamais dans GitHub, l'APK, un
  message ou une capture.
- Chaque nouveau commit sur le dépôt GitHub redéploie automatiquement
  le service (`autoDeployTrigger: commit`) : ne déposez donc jamais de
  secret dans le dépôt, même « juste pour tester ».
- Veille après 15 minutes, réveil ≈ 1 minute, catalogue reconstruit à
  la demande : c'est le comportement normal du gratuit, pas une panne.
- Si le quota YouTube du jour est épuisé (réveils répétés), attendez le
  lendemain (minuit Pacifique) : aucun coût, l'app garde son cache.
