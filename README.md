# Kids Shorts — catalogue massif GitHub Actions + GitHub Pages (V07)

Paquet gratuit (dépôt public, sans carte bancaire) : chaque jour, GitHub
Actions fait grandir puis maintient un catalogue YouTube Kids Shorts
jusqu'à **5 000 vidéos uniques**, et le publie sur GitHub Pages.
L'application Android lit `catalog.json` en HTTPS. Aucune clé API sur le
téléphone, aucun serveur à héberger, aucun secret nouveau (seul le secret
existant `YOUTUBE_API_KEY`).

**Pour mettre à jour : suivre [GUIDE_GITHUB_PAGES.md](GUIDE_GITHUB_PAGES.md)
pas à pas.** L'archive V07 ne contient volontairement ni
`docs/catalog.json` (graine actuelle à conserver) ni `docs/state.json`
(créé à la première exécution).

## Contenu

| Chemin | Rôle |
|---|---|
| `.github/workflows/catalog.yml` | Workflow quotidien (04:17 UTC) + lancement manuel avec budgets optionnels : génération, commit catalogue+état, déploiement Pages officiel |
| `scripts/generate_catalog.py` | Générateur V07, bibliothèque standard uniquement |
| `config/trusted_channels.json` | Chaînes approuvées parents côté générateur (livré vide, format enrichi catégorie/langue/âges) |
| `config/blocked_channels.json` | Chaînes bloquées (livré vide) |
| `docs/index.html` | Page d'état publique, sans vidéo |
| `docs/catalog.json` | Catalogue publié (dans le dépôt, remplacé chaque jour ; absent de l'archive V07) |
| `docs/state.json` | État de rotation publié (créé par le générateur) |
| `tests/test_generate_catalog.py` | Tests `unittest`, transports simulés, simulation synthétique 5 000 |
| `GUIDE_GITHUB_PAGES.md` | Guide de mise à jour pas à pas pour Ali |

## Fonctionnement (chaque exécution)

1. Relit le catalogue précédent (fichier local commité + catalogue publié
   sur Pages) et l'état de rotation (`docs/state.json` local + publié),
   fusionne et dédoublonne strictement par `videoId`.
2. Valide/actualise **tout** le catalogue conservé via `videos.list`
   (lots de 50 ; 5 000 vidéos = 100 unités) : métadonnées rafraîchies,
   supprimées/privées/non intégrables/bloquées/exclues retirées,
   reclassification auto ↔ review prudente. Échec de cette validation =
   rien n'est publié, job rouge, ancien catalogue en ligne.
3. Découverte chaînes approuvées d'abord (playlist uploads,
   `channels.list` + `playlistItems.list` paginé, 1 unité/page).
4. Découverte recherche : 63 combinaisons (7 catégories × FR/EN/AR ×
   2–4/5–7/8–12 ans), variantes de requêtes, priorité aux cases
   déficitaires, rotation quotidienne déterministe, pagination
   `pageToken` (`maxResults=50`, `safeSearch=strict`,
   `videoEmbeddable=true`, `videoDuration=short`), arrêt si rendement
   faible. Budget par défaut 90 `search.list`/jour (plafond officiel
   100), jamais dépassé (compteur interne).
5. Validation des nouveautés, classification prudente inchangée
   (auto seulement si tout est confirmé, review au moindre doute,
   exclues jamais écrites), fusion catégories/langues, élagage au
   plafond 5 000 (auto/approuvées/équilibre/fraîcheur d'abord), garde
   anti-régression, écriture atomique compacte, résumé chiffré dans
   `GITHUB_STEP_SUMMARY`.
6. Quota atteint pendant la découverte : publication de la fusion valide
   avec avertissement, rotation reprise à l'exécution suivante.

Budgets configurables par variables d'environnement / inputs manuels :
`SEARCH_BUDGET_PER_DAY` (90, plafond dur 100), `TARGET_CATALOG_SIZE`
(5000), `UNIT_BUDGET_PER_DAY` (1000, quota officiel 10 000),
`MAX_RESULTS_PER_PAGE`, `PAGES_PER_QUERY`, `MIN_NEW_UNIQUE_PER_PAGE`,
`TRUSTED_PAGES_PER_CHANNEL`, `MAX_REGRESSION_RATIO`,
`PREVIOUS_CATALOG_URL`, `PREVIOUS_STATE_URL`. Détail simple dans le guide.

Schéma catalogue : champs historiques inchangés (`schemaVersion=1`,
`generatedAt`, `generated_at`, `lastRefreshAt`, `stale`,
`counts {total, auto, review}`, `videos[]` avec catégorie/langue
primaires et tranches d'âge) + ajouts rétrocompatibles : `meta {…}`
(progression, nouvelles/supprimées, doublons, recherches, unités
estimées, distribution, partial/quota) et par vidéo `categories[]` /
`languages[]` fusionnées. Format exact documenté dans le rapport V07.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Aucun appel réel YouTube ni Pages : transports simulés. Inclut une
simulation synthétique 5 000 vidéos (temps, taille JSON, fusion, élagage).

## Limites honnêtes

- Dépôt **public** requis pour GitHub Pages gratuit : code, catalogue et
  listes de chaînes visibles par tous ; la clé reste dans les secrets.
- Catalogue **quotidien**, pas temps réel ; heure planifiée retardable.
- Le budget interne borne chaque exécution ; des relances manuelles
  multiples le même jour partagent le même quota journalier YouTube.
- Classification prudente et tranches d'âge heuristiques : pas une
  garantie, le parent garde le dernier mot dans l'application.
- GitHub Pages n'est pas prévu pour un usage commercial/SaaS.
