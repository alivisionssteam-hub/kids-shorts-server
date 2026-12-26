# Kids Shorts — catalogue GitHub Actions + GitHub Pages

Paquet gratuit (dépôt public, sans carte bancaire) qui remplace le serveur :
chaque jour, GitHub Actions génère le catalogue YouTube de Kids Shorts et le
publie sur GitHub Pages. L'application Android lit ensuite `catalog.json` en
HTTPS. Aucune clé API sur le téléphone, aucun serveur à héberger.

**Pour installer : suivre [GUIDE_GITHUB_PAGES.md](GUIDE_GITHUB_PAGES.md)
pas à pas.** Rien n'est en ligne tant que ces étapes ne sont pas faites.

## Contenu

| Chemin | Rôle |
|---|---|
| `.github/workflows/catalog.yml` | Workflow quotidien (04:17 UTC) + lancement manuel : génération, commit du catalogue, déploiement Pages officiel |
| `scripts/generate_catalog.py` | Générateur Python, bibliothèque standard uniquement (aucune dépendance) |
| `config/trusted_channels.json` | Chaînes de confiance (livré vide) |
| `config/blocked_channels.json` | Chaînes bloquées (livré vide) |
| `docs/catalog.json` | Catalogue publié (vide et valide au départ, remplacé chaque jour) |
| `docs/index.html` | Page d'état publique, sans vidéo |
| `tests/test_generate_catalog.py` | Tests `unittest`, transport YouTube simulé |
| `GUIDE_GITHUB_PAGES.md` | Guide d'installation pas à pas pour Ali |

## Fonctionnement

1. Le workflow lance le générateur avec le secret d'Actions
   `YOUTUBE_API_KEY` (jamais dans un fichier, jamais affichée).
2. Le générateur fait 21 recherches `search.list` (7 catégories ×
   français/anglais/arabe, `safeSearch=strict`, `videoEmbeddable=true`,
   `videoDuration=short`), déduplique, vérifie durée/intégrabilité/
   `madeForKids` via `videos.list`, puis classe prudemment :
   `auto` seulement si tout est confirmé, `review` au moindre doute
   (invisible pour l'enfant sans validation parentale), exclues jamais
   écrites. Métadonnées uniquement, aucun téléchargement.
3. En cas de succès complet seulement, `docs/catalog.json` est écrit de
   façon atomique, commité dans le dépôt, puis le dossier `docs/` est
   déployé sur GitHub Pages par le workflow officiel.
4. En cas d'échec (clé absente/invalide, quota, réseau, résultat vide),
   le job échoue visiblement : aucun commit, aucun déploiement, le dernier
   catalogue valide reste en ligne.

Schéma du catalogue : `schemaVersion`, `generatedAt`, `generated_at`
(même valeur), `lastRefreshAt`, `stale`, `counts {total, auto, review}`,
`videos[]` (videoId, titre, chaîne, catégorie, langue, tranches d'âge,
durée, madeForKids, embeddable, miniature, date, classification, raison).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Aucun appel réel YouTube : le transport est simulé.

## Limites honnêtes

- Dépôt **public** requis pour GitHub Pages gratuit : le code et le
  catalogue (métadonnées de vidéos publiques) sont visibles par tous.
  La clé API, elle, reste dans les secrets GitHub et n'est jamais exposée.
- Catalogue **quotidien**, pas en temps réel ; l'heure planifiée peut être
  retardée par GitHub.
- Le planning se désactive après 60 jours sans activité du dépôt public ;
  le commit quotidien du catalogue évite cela tant que le workflow tourne.
- GitHub Pages n'est pas prévu pour un usage commercial/SaaS.
