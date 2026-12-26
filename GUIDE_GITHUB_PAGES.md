# Kids Shorts V04 — Guide GitHub Actions + GitHub Pages (gratuit, sans carte)

Ce guide met en place, une seule fois, la génération quotidienne du catalogue
Kids Shorts sur GitHub : chaque jour vers 05:17 (heure du Maroc), GitHub
interroge YouTube avec ta clé, classe les vidéos prudemment et publie
`catalog.json` sur GitHub Pages. L'application Android lira ce fichier en
HTTPS. **Aucun serveur, aucun abonnement, aucune carte bancaire, aucune clé
sur le téléphone.**

> ⚠️ Règle d'or : ta clé YouTube ne doit **jamais** être écrite dans un
> fichier du dépôt, ni envoyée à Muse, ni montrée en capture d'écran.
> Elle va uniquement dans les *Secrets* GitHub (étape 5), où personne ne
> peut la relire, pas même toi.

À chaque étape : **ce que tu dois voir**, et **quoi envoyer à Muse si tu es
bloqué** (jamais la clé).

---

## Étape 1 — Compte GitHub gratuit

- Si tu as déjà un compte GitHub, connecte-toi et passe à l'étape 2.
- Sinon : va sur `github.com`, clique **Sign up**, crée le compte avec ton
  e-mail. Choisis le plan **Free**. **Si une carte bancaire est demandée,
  arrête-toi** : le plan gratuit n'en demande pas, tu es sur un mauvais écran.

**Tu dois voir :** ton tableau de bord GitHub, sans demande de paiement.
**Si bloqué :** envoie à Muse le texte de l'écran (sans mot de passe).

## Étape 2 — Ton dépôt existant : public obligatoire en gratuit

On utilise ton dépôt existant :
**https://github.com/alivisionssteam-hub/kids-shorts-server**

L'application Android V04 contient déjà l'adresse du catalogue qui en
résultera : `https://alivisionssteam-hub.github.io/kids-shorts-server/catalog.json`.
C'est donc **ce dépôt-ci** qu'il faut configurer, sans le renommer.

GitHub Pages est gratuit **uniquement pour les dépôts publics**. Le code et
le catalogue (métadonnées de vidéos publiques : titres, chaînes, miniatures)
seront donc visibles par tout le monde. La clé API, elle, reste secrète dans
les Secrets GitHub.

⚠️ **Vérifications faites le 26 décembre 2026 :** sans connexion, l'adresse
du dépôt affiche publiquement « 404 — Page not found » — y compris après
qu'Ali a dit l'avoir rendu public. Le dépôt n'est donc **toujours pas public
à cette adresse exacte**, ou l'adresse diffère (pseudo ou nom de dépôt).
Tant que ce point n'est pas réglé, GitHub Pages ne publiera rien à
l'adresse intégrée à l'application V04. Commence donc par ceci, connecté à
ton compte GitHub :

0. **Copie l'URL depuis la barre d'adresse** de ton navigateur, sur la page
   du dépôt, et envoie-la à Muse — ou envoie une capture montrant le
   propriétaire, le nom du dépôt et le badge **Public**. C'est le moyen le
   plus sûr de repérer une différence d'orthographe.

1. **Vérifie l'orthographe exacte** : compte `alivisionssteam-hub`, dépôt
   `kids-shorts-server` (avec les tirets, tout en minuscules). Si ton dépôt
   porte un autre nom, dis-le à Muse avant de continuer : l'adresse
   intégrée à la V04 suppose exactement ce nom.
2. **Si le dépôt n'existe pas encore** : crée-le avec **New repository**,
   nom exactement `kids-shorts-server`, visibilité **Public**, sans README
   initial (pour déposer l'archive sans conflit à l'étape 3).
3. **Si le dépôt existe et est privé** (badge **Private**) : il faudra le
   passer en public pour que Pages gratuit fonctionne et que l'adresse
   intégrée à la V04 réponde : **Settings → General → Danger Zone →
   Change visibility → Public**. ⚠️ **Avant de le faire**, vérifie qu'aucun
   secret (clé YouTube, jeton, mot de passe, fichier `.env`…) n'a **jamais**
   été commité dans son historique, même supprimé ensuite : tout
   l'historique devient visible par tous.
   - Si un secret a pu y passer un jour : **ne passe pas ce dépôt en
     public**. Préviens Muse : il faudra un autre dépôt public dédié et
     reconstruire l'APK avec sa nouvelle adresse.
   - En cas de doute, demande à Muse avant de changer la visibilité.
4. **Si le dépôt est déjà public** (badge **Public**) → parfait, passe à
   l'étape 3.

**Tu dois voir :** la page du dépôt `alivisionssteam-hub/kids-shorts-server`
avec le badge **Public**, accessible même sans être connecté.
**Si bloqué :** dis à Muse ce que tu vois dans ton compte (nom exact du
dépôt, badge Public ou Private, ou dépôt introuvable), et si tu as un doute
sur d'anciens secrets dans l'historique.

## Étape 3 — Déposer le contenu de l'archive à la racine du dépôt

Décompresse `kids-shorts-github.zip` sur ton ordinateur. Son contenu va **à
la racine du dépôt**, sans écraser tes fichiers existants :

```
.github/workflows/catalog.yml
scripts/generate_catalog.py
config/trusted_channels.json
config/blocked_channels.json
docs/catalog.json
docs/index.html
docs/.nojekyll
tests/test_generate_catalog.py
README.md
GUIDE_GITHUB_PAGES.md
.gitignore
```

- **Dépôt neuf et vide :** sur la page du dépôt, lien **uploading an existing
  file** (ou Add file → Upload files), glisse tout le contenu décompressé
  (dossiers compris), puis **Commit changes**. Vérifie ensuite que les
  dossiers `.github`, `docs`, `scripts`, `config` apparaissent bien.
  ⚠️ Le dossier `.github` commence par un point : assure-toi qu'il a bien été
  envoyé (il doit apparaître dans la liste des fichiers du dépôt).
- **Dépôt existant avec déjà des fichiers — ne rien écraser :**
  - `.github/workflows/` existe déjà → ajoute simplement `catalog.yml` à côté
    des autres workflows. Si un `catalog.yml` existe déjà, **arrête-toi et
    demande à Muse** avant de le remplacer.
  - `docs/` existe déjà → les fichiers `catalog.json`, `index.html`,
    `.nojekyll` s'y ajoutent. Si un `docs/index.html` existe déjà, renomme
    celui de l'archive en `kids-shorts.html` avant l'envoi et préviens Muse
    (le catalogue reste `docs/catalog.json`, c'est lui qui compte).
  - `README.md` ou `.gitignore` existent déjà → garde les tiens, n'envoie pas
    ceux de l'archive (ou fusionne les lignes du `.gitignore`).
  - `scripts/generate_catalog.py`, `config/*.json` existent déjà → arrête-toi
    et demande à Muse.

**Tu dois voir :** à la racine du dépôt, les dossiers `.github`, `config`,
`docs`, `scripts` et ce guide.
**Si bloqué :** envoie à Muse une capture ou la liste des fichiers visibles
à la racine du dépôt.

## Étape 4 — Clé Google Cloud YouTube Data API v3 restreinte

Si tu as déjà créé une clé pour Kids Shorts, tu peux la réutiliser. Sinon :

1. Va sur `console.cloud.google.com`, connecte-toi avec ton compte Google.
   Aucune carte bancaire n'est requise pour YouTube Data API v3.
2. Crée un projet (nom par exemple `kids-shorts`) ou sélectionne un projet
   existant.
3. Menu **APIs et services → Bibliothèque**, cherche **YouTube Data API v3**,
   clique **Activer**.
4. Menu **APIs et services → Identifiants → Créer des identifiants → Clé API**.
5. Clique sur la clé créée pour la **restreindre** :
   - **Restrictions d'API :** « Restreindre la clé » → coche uniquement
     **YouTube Data API v3**.
   - **Restrictions d'application :** laisse « Aucune » (les serveurs GitHub
     n'ont pas d'adresse IP fixe ; la restriction d'API ci-dessus est la
     protection importante).
6. Copie la clé. Elle ne servira qu'à l'étape 5, puis tu pourras fermer
   l'onglet. Ne la colle nulle part ailleurs.

Quota gratuit : 100 recherches `search.list` par jour ; le catalogue en
utilise 21 par jour. Largement suffisant, aucun coût.

**Tu dois voir :** une clé API restreinte à YouTube Data API v3.
**Si bloqué :** envoie à Muse le message d'erreur exact (jamais la clé).

## Étape 5 — Mettre la clé dans les Secrets GitHub

1. Dans ton dépôt GitHub : **Settings → Secrets and variables → Actions**.
2. Bouton **New repository secret**.
3. **Name :** `YOUTUBE_API_KEY` (exactement, en majuscules).
4. **Secret :** colle la clé de l'étape 4.
5. **Add secret**.

**Tu dois voir :** `YOUTUBE_API_KEY` dans la liste des secrets (la valeur
n'est plus jamais affichée, c'est normal).
**Si bloqué :** envoie à Muse le nom des menus que tu vois (jamais la clé).

## Étape 6 — Activer GitHub Pages avec la source « GitHub Actions »

1. Dans le dépôt : **Settings → Pages**.
2. Section **Build and deployment → Source** : choisis **GitHub Actions**.

C'est tout : pas de branche à choisir. La publication se fera par le workflow
officiel Pages à chaque génération réussie. (Un simple commit ne suffirait
pas : les commits poussés par le robot GitHub ne déclenchent pas de build
Pages — c'est pour cela que le workflow déploie explicitement, en plus de
commiter le catalogue pour l'historique.)

**Tu dois voir :** Source = **GitHub Actions**.
**Si bloqué :** si « GitHub Actions » n'apparaît pas dans la liste, envoie à
Muse ce que la liste propose et si le dépôt est public.

## Étape 7 — Première publication (lancement manuel)

1. Onglet **Actions** du dépôt. Si GitHub demande d'activer les workflows
   (« I understand my workflows, go ahead and enable them »), clique le bouton.
2. Dans la liste à gauche, clique **Kids Shorts — catalogue quotidien**.
3. Bouton **Run workflow** → branche par défaut (en général `main`) →
   **Run workflow**.
4. Attends 1 à 3 minutes, puis clique sur l'exécution pour suivre les étapes :
   génération → commit du catalogue → déploiement Pages.

**Tu dois voir :** une coche verte ✅ sur l'exécution, et dans le dépôt un
nouveau commit « Kids Shorts : catalogue du … » par `github-actions[bot]`.
**Si bloqué (croix rouge ❌) :** clique l'étape en échec et envoie à Muse le
**message d'erreur** affiché (il ne contient jamais la clé). Causes fréquentes :
secret absent ou mal nommé (étape 5), API non activée ou clé trop restreinte
(étape 4), Pages pas encore configuré (étape 6). Corrige, puis relance
**Run workflow** : rien n'est cassé, l'ancien catalogue reste en ligne.

## Étape 8 — Vérifier l'URL Pages et le catalogue

1. **Settings → Pages** doit afficher l'adresse du site :
   `https://alivisionssteam-hub.github.io/kids-shorts-server/`
2. Ouvre cette adresse : tu dois voir la page d'état « Kids Shorts —
   catalogue ».
3. Ouvre l'adresse du catalogue, celle déjà intégrée à l'application V04 :
   `https://alivisionssteam-hub.github.io/kids-shorts-server/catalog.json`
   Tu dois voir le catalogue JSON, avec `"stale": false`, une date
   `generatedAt` du jour et des compteurs `counts` supérieurs à 0.

**Tu dois voir :** la page d'état, puis le JSON du catalogue à jour.
**Si bloqué :** envoie à Muse l'adresse exacte affichée par Settings → Pages
et ce que le navigateur montre (404, page vide, ancien catalogue…).

## Étape 9 — Installer la V04 et tester

L'APK **V04** contient déjà l'adresse
`https://alivisionssteam-hub.github.io/kids-shorts-server/catalog.json` :
rien à saisir sur le téléphone.

1. Installe la V04 sur ton Redmi (par-dessus la précédente, tes réglages et
   le code PIN parent sont conservés).
2. Ouvre l'application : le catalogue doit se charger tout seul. Teste les
   catégories, la lecture verticale et l'espace parent.
3. Dis à Muse ce que tu vois. Si le catalogue ne charge pas alors que
   l'étape 8 fonctionne dans le navigateur, envoie une capture du message
   affiché dans l'application (jamais la clé).

À partir de là, tout est automatique : génération chaque jour vers 05:17
(heure du Maroc, avec retards possibles côté GitHub), commit du catalogue et
déploiement Pages. Tu n'as plus rien à faire, sauf relancer **Run workflow**
à la main si tu veux un catalogue frais immédiatement.

---

## Limites honnêtes

- **Public :** code et catalogue (métadonnées de vidéos publiques) visibles
  par tous. La clé API reste dans les Secrets GitHub, jamais exposée.
- **Quotidien, pas temps réel :** le catalogue se régénère une fois par jour ;
  GitHub peut retarder l'heure planifiée.
- **60 jours sans activité :** GitHub désactive les plannings des dépôts
  publics inactifs. Le commit quotidien du catalogue compte comme activité
  et évite cela tant que le workflow tourne ; si le workflow échoue plusieurs
  semaines de suite, vérifie l'onglet Actions.
- **Échec = ancien catalogue conservé :** clé invalide, quota dépassé ou
  panne réseau → le job échoue visiblement, rien n'est écrasé ni déployé.
- **Pages gratuit :** site ≤ 1 Go, bande passante souple de 100 Go/mois —
  très au-dessus des besoins d'un petit fichier JSON. GitHub Pages n'est pas
  prévu pour un usage commercial/SaaS.
- **Classification prudente, pas une garantie :** `auto` exige
  `madeForKids=true` (ou chaîne de confiance) et aucun signal douteux ;
  le reste part en `review`, invisible pour l'enfant sans ta validation dans
  l'espace parent. Tu gardes toujours le dernier mot (blocage vidéo/chaîne).
