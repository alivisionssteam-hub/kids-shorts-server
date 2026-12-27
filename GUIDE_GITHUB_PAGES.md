# Kids Shorts V07 — Guide de mise à jour du générateur massif (objectif 5 000 vidéos)

Ce guide met à jour le générateur déjà en place dans ton dépôt
**https://github.com/alivisionssteam-hub/kids-shorts-server** : le catalogue
passe de 200 vidéos (graine actuelle en ligne) à un objectif progressif de
**5 000 vidéos uniques**, avec de nouvelles vidéos chaque jour, conservation
des anciennes valides, suppression des vidéos supprimées/indisponibles,
répartition 7 catégories × 3 langues (FR/EN/AR) × 3 tranches d'âge
(2–4, 5–7, 8–12).

**Rien ne change côté argent ni côté secret :** gratuit, aucune carte
bancaire, aucun nouveau secret, aucune clé sur le téléphone. Ton secret
`YOUTUBE_API_KEY` déjà ajouté reste tel quel — **ne le modifie pas, ne le
recopie nulle part.**

> ⚠️ Règle d'or inchangée : ta clé YouTube ne doit **jamais** être écrite
> dans un fichier du dépôt, ni envoyée à Muse, ni montrée en capture.

---

## Étape 1 — Décompresser l'archive V07

Décompresse `kids-shorts-github-v07.zip` sur ton ordinateur. Contenu :

```
.github/workflows/catalog.yml      ← à remplacer dans le dépôt
scripts/generate_catalog.py        ← à remplacer
config/trusted_channels.json       ← à remplacer (liste vide, format enrichi)
config/blocked_channels.json       ← à remplacer (liste vide)
docs/index.html                    ← à remplacer (page d'état)
docs/.nojekyll                     ← déjà présent, inchangé
tests/test_generate_catalog.py     ← à remplacer (tests, optionnel mais recommandé)
README.md                          ← à remplacer
GUIDE_GITHUB_PAGES.md              ← ce guide
.gitignore                         ← déjà présent, inchangé
```

⚠️ **L'archive ne contient volontairement PAS `docs/catalog.json` ni
`docs/state.json`** : ton catalogue actuel de 200 vidéos dans le dépôt est
la graine du catalogue massif, il ne doit **pas** être écrasé. Le générateur
le relira, le validera, le fusionnera avec les nouveautés, et créera
`docs/state.json` (état de rotation) à la première exécution.

**Tu dois voir :** les dossiers `.github`, `config`, `docs`, `scripts`,
`tests` dans le dossier décompressé.
**Si bloqué :** envoie à Muse la liste des fichiers que tu vois.

## Étape 2 — Remplacer les fichiers dans ton dépôt GitHub

Dans ton dépôt `alivisionssteam-hub/kids-shorts-server` (connecté à ton
compte) :

1. **Add file → Upload files**.
2. Glisse le contenu décompressé (dossiers compris) : GitHub proposera de
   remplacer les fichiers existants de même chemin — c'est voulu pour les
   fichiers listés à l'étape 1.
3. Vérifie dans la liste des fichiers à commiter qu'il n'y a **aucun**
   `docs/catalog.json` (il ne doit pas être touché).
4. **Commit changes** (message libre, par exemple « Kids Shorts V07 »).

⚠️ Le dossier `.github` commence par un point : vérifie après l'envoi que
`.github/workflows/catalog.yml` existe bien dans le dépôt et contient le mot
« V07 » en commentaire en haut du fichier.

**Tu dois voir :** le commit dans le dépôt, et `docs/catalog.json` toujours
présent avec son contenu actuel (200 vidéos).
**Si bloqué :** envoie à Muse une capture de la liste des fichiers ou le
message d'erreur (jamais la clé).

## Étape 3 — Ne rien changer aux réglages

- **Secret** `YOUTUBE_API_KEY` : inchangé, ne pas y toucher.
- **Settings → Pages → Source : GitHub Actions** : déjà réglé, inchangé.
- Aucun nouveau compte, aucun paiement, aucune carte.

## Étape 4 — Première exécution massive (lancement manuel)

1. Onglet **Actions** du dépôt.
2. À gauche, clique **Kids Shorts — catalogue quotidien**.
3. Bouton **Run workflow**. Trois champs optionnels apparaissent
   (budget de recherches, objectif, budget d'unités) : **laisse-les vides**
   pour la première exécution — les valeurs par défaut sont 90 recherches,
   objectif 5 000, 1 000 unités (voir explication simple plus bas).
4. **Run workflow** (branche `main`), puis attends quelques minutes et
   clique sur l'exécution pour suivre les étapes.

**Tu dois voir :** une coche verte ✅, un nouveau commit « Kids Shorts :
catalogue du … » par `github-actions[bot]`, et dans le dépôt un nouveau
fichier `docs/state.json`.
**Si croix rouge ❌ :** clique l'étape en échec et envoie à Muse le
**message d'erreur** (il ne contient jamais la clé). Rien n'est cassé :
l'ancien catalogue reste en ligne.

## Étape 5 — Lire le résumé de l'exécution (uniques / recherches / quota)

Sur la page de l'exécution terminée, GitHub affiche un **résumé**
(« Summary ») écrit par le générateur. Tu y lis notamment :

- **Vidéos uniques : X / 5000** et le pourcentage de l'objectif ;
- **Auto** (visibles par l'enfant) et **À vérifier** (review, invisibles
  sans ta validation dans l'espace parent) ;
- **Précédent / nouvelles / supprimées retirées / élaguées** ;
- **Doublons écartés** ;
- **Recherches search.list : X / budget 90** (plafond officiel 100/jour)
  et combinaisons couvertes sur 63 ;
- **Unités estimées : X / budget 1000** (quota officiel 10 000/jour) ;
- répartition par catégorie, langue et tranche d'âge ;
- un avertissement explicite si le **quota YouTube a été atteint** pendant
  la découverte : dans ce cas le catalogue publié reste valide (anciens
  validés + nouveautés obtenues) et la suite reprendra le lendemain —
  ce n'est pas une panne, ne relance pas en boucle le même jour.

Envoie à Muse ce résumé (copie du texte ou capture) après la première
exécution : c'est lui qui dira le rendement réel de la première journée.

## Étape 6 — Vérifier le catalogue publié

Ouvre :
`https://alivisionssteam-hub.github.io/kids-shorts-server/catalog.json`

Tu dois voir, en début de fichier : `"stale":false`, une date
`generatedAt` du jour, `counts` avec un total supérieur aux 200 de départ
(sauf quota atteint très tôt), et un bloc `meta` avec
`"generatorVersion":"v07"`, la progression et les recherches utilisées.
L'adresse `…/state.json` doit aussi répondre (état de rotation).

**Si bloqué :** dis à Muse ce que le navigateur affiche (404, ancien
catalogue, date ancienne…) et le résumé de l'étape 5.

Ensuite, tout est automatique : exécution chaque jour vers 05:17 (heure du
Maroc, retards possibles côté GitHub), validation complète du catalogue,
nouvelles vidéos, remplacement des supprimées, publication Pages.

---

## Les variables de budget, simplement

Elles sont dans `.github/workflows/catalog.yml` (valeurs par défaut) et
modifiables au lancement manuel. Le générateur ne dépasse **jamais** les
plafonds officiels, même si tu tapes un nombre plus grand.

| Variable | Défaut | Plafond | En clair |
|---|---:|---:|---|
| `SEARCH_BUDGET_PER_DAY` | 90 | 100 | Nombre de recherches YouTube par jour (chaque page compte pour 1). 90 laisse une marge de 10 sous le quota gratuit officiel de 100/jour. |
| `TARGET_CATALOG_SIZE` | 5000 | 5000 | Objectif/plafond de vidéos uniques. Au-delà, les moins prioritaires (review anciennes, cases sur-représentées) sont élaguées. |
| `UNIT_BUDGET_PER_DAY` | 1000 | 10000 | Budget pour vérifier les vidéos (durée, intégrabilité, madeForKids…) et lire les chaînes approuvées. Valider 5 000 vidéos coûte 100 unités : 1 000 est très confortable et très inférieur au quota. |
| `MAX_RESULTS_PER_PAGE` | 50 | 50 | Vidéos par page de recherche (maximum YouTube). |
| `PAGES_PER_QUERY` | 3 | 10 | Pages maximum par combinaison catégorie/langue/âge, dans la limite du budget de recherches. |
| `MIN_NEW_UNIQUE_PER_PAGE` | 5 | — | Si une page rapporte moins de 5 nouvelles vidéos uniques, on arrête de paginer cette requête (rendement faible). |
| `TRUSTED_PAGES_PER_CHANNEL` | 2 | 20 | Pages de vidéos récentes lues par chaîne approuvée (50 vidéos/page). |
| `MAX_REGRESSION_RATIO` | 0.20 | 1 | Garde anti-régression : refuse de publier si le catalogue chute de plus de 20 % sans suppressions validées qui l'expliquent. |
| `PREVIOUS_CATALOG_URL` / `PREVIOUS_STATE_URL` | tes URL Pages | — | Où relire le catalogue/état publiés la veille. Ne pas changer sauf si le dépôt change d'adresse. |

## Chaînes approuvées par les parents (côté générateur)

Le fichier `config/trusted_channels.json` est livré **vide** : aucune
chaîne n'est présentée comme approuvée. Si tu veux qu'une chaîne que tu
as vérifiée toi-même soit prioritaire, ajoute une entrée :

```json
{"channelId": "UCxxxxxxxxxxxxxxxxxxxxxx", "name": "Nom exact de la chaîne",
 "category": "musique", "language": "fr", "ageBrackets": ["2-4", "5-7"]}
```

- `channelId` : l'identifiant `UC…` de la chaîne (visible dans l'URL de sa
  page YouTube quand elle n'utilise pas de pseudo, ou via « Partager »).
  Requis pour lire ses vidéos récentes (playlist uploads) en priorité.
- `category` / `language` / `ageBrackets` : optionnels mais recommandés,
  ils classent les vidéos découvertes.
- Même approuvée, une vidéo doit passer tous les autres critères prudents
  (intégrable, durée, aucun signal douteux) pour être « auto ».

⚠️ **Deux listes différentes, à ne pas confondre :** cette liste-ci vit
dans le dépôt GitHub (publique, comme le code). Les chaînes de confiance
que tu choisis **dans l'application sur ton téléphone** restent locales au
téléphone, sont prioritaires dans l'app, et **ne remontent jamais vers
GitHub**. N'écris dans le dépôt que des chaînes que tu acceptes de rendre
publiques.

De même, `config/blocked_channels.json` (livré vide) exclut définitivement
des chaînes du catalogue, y compris lors de la validation quotidienne.

## À quelle vitesse le catalogue va-t-il grandir ? (estimation, pas promesse)

Chiffres réels de départ : **200 vidéos uniques en ligne** (115 auto,
85 à vérifier, vérifié le 2026-12-26). Première exécution massive :
**90 recherches** (budget par défaut) × 50 résultats = jusqu'à
**4 500 candidates brutes**, avant dédoublonnage, exclusions prudentes et
vidéos déjà connues.

Le rendement réel (combien de nouvelles uniques valides par jour) est
**inconnu avant la première exécution** : il dépend des doublons entre
requêtes et de la proportion de vidéos classées auto/review/exclues.
À titre d'**estimation étiquetée comme telle** : si chaque journée ajoute
entre 300 et 1 500 nouvelles uniques nettes au début (rendement qui
baissera en approchant du plafond, quand les requêtes retomberont sur des
vidéos déjà connues), l'objectif de 5 000 serait atteint en **quelques
jours à quelques semaines**. Aucune date n'est promise : le résumé
quotidien (étape 5) donnera les chiffres réels, et la rotation des
requêtes (variantes, ordres, fenêtres de dates, priorité aux cases
déficitaires) est là pour continuer à trouver du nouveau sans baisser la
qualité — les incertaines restent en « À vérifier », jamais promues pour
faire du volume.

Une fois à 5 000, le catalogue se maintient : chaque jour, validation
complète (100 unités), retrait des supprimées/indisponibles, nouvelles
vidéos en remplacement, élagage au plafond.

## Limites honnêtes

- **Public :** code, catalogue (métadonnées de vidéos publiques) et listes
  de chaînes du dépôt sont visibles par tous. La clé reste secrète.
- **Quotidien, pas temps réel ;** GitHub peut retarder l'heure planifiée.
  Le quota YouTube se réinitialise à minuit, heure du Pacifique : un
  lancement manuel le même jour après le cron consomme le même quota
  journalier (le budget interne protège chaque exécution, pas la somme
  des exécutions du jour — évite les relances multiples le même jour).
- **Échec de validation = ancien catalogue conservé** et job rouge visible.
  Si les échecs duraient des semaines, les métadonnées vieilliraient :
  signale-le à Muse (les règles YouTube demandent un rafraîchissement
  régulier, assuré ici chaque jour où l'exécution réussit).
- **Classification prudente, pas une garantie :** « auto » exige
  `madeForKids=true` (ou chaîne approuvée) et aucun signal douteux ; le
  reste est « À vérifier ». Les tranches d'âge sont une heuristique
  prudente, pas une certification. Tu gardes le dernier mot dans l'app
  (validation, blocage vidéo/chaîne, PIN, minuteurs).
- **Taille :** à 5 000 vidéos, `catalog.json` compact fait environ
  2,3 Mo (mesuré en simulation synthétique) — le téléphone le téléchargera
  à chaque synchronisation du catalogue.
- **60 jours sans activité :** le commit quotidien compte comme activité
  et évite la désactivation du planning tant que le workflow tourne.
- GitHub Pages n'est pas prévu pour un usage commercial/SaaS.
