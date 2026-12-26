"""Classification prudente des vidéos candidates.

Reprend et durcit les critères Android V01 (Catalog.kt) :
- « auto » uniquement si TOUT est vrai : embeddable=true confirmé par
  videos.list, durée connue et <= 180 s, aucun signal inapproprié ni ambigu
  dans le titre/la chaîne, chaîne non bloquée, ET (madeForKids=true OU
  chaîne de confiance côté serveur).
- « review » dans tous les cas de doute restants (invisible pour l'enfant
  tant qu'un parent ne l'a pas validée dans l'app).
- Exclues (jamais servies dans le catalogue) : embeddable=false ou inconnu
  (le contrat API ne sert que embeddable=true), chaîne bloquée côté serveur,
  signal inapproprié évident.

Les listes de mots-clés FR/EN/AR sont reprises de la V01 et légèrement
étendues (pluriels, alcool/drogue en arabe, etc.). C'est un filtre de
métadonnées, pas une garantie de contenu : le parent garde le dernier mot
dans l'application.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CATEGORIES = (
    "animaux",
    "dessins-animes",
    "sciences",
    "dessin",
    "musique",
    "espace",
    "apprentissage",
)
LANGUAGES = ("fr", "en", "ar")
AGE_BRACKETS = ("2-4", "5-7", "8-12")
MAX_AUTO_DURATION_SECONDS = 180

# Signaux inappropriés évidents -> exclusion (repris/étendus de V01).
EXCLUSION_KEYWORDS = (
    "horror", "horreur", "scary", "effrayant", "terreur", "gore",
    "sanglant", "sang", "blood", "violence", "violent", "violente",
    "gun", "guns", "arme", "armes", "pistolet", "fusil", "weapon",
    "kill", "killing", "tuer", "meurtre", "murder", "suicide",
    "sexy", "sex", "sexe", "porn", "porno", "nude", "nudité", "nudite",
    "drogue", "drogues", "drug", "drugs", "alcool", "alcohol",
    "bière", "biere", "beer", "casino", "paris sportif", "betting",
    "prank dangereux", "dangerous prank",
    "رعب", "مخيف", "عنف", "سلاح", "قتل", "كحول", "مخدرات", "انتحار",
)

# Signaux ambigus -> « review » (repris/étendus de V01).
REVIEW_KEYWORDS = (
    "prank", "farce", "challenge", "défi", "defi", "crying", "pleure",
    "pleurs", "angry", "colère", "colere", "fight", "bagarre", "spider",
    "araignée", "araignee", "snake", "serpent", "danger", "dangereux",
    "stunt", "cascade", "chute", "tombe", "fail", "accident", "hurle",
    "scream", "مقلب", "تحدي", "خطر", "بكاء", "غضب",
)

# Signaux « tout-petits » pour l'heuristique d'âge (voir age_brackets).
TODDLER_KEYWORDS = (
    "tout-petit", "tout-petits", "tout petit", "bébé", "bebe", "comptine",
    "berceuse", "toddler", "toddlers", "baby", "nursery rhyme", "lullaby",
    "للأطفال الصغار", "رضيع", "تهويدة", "أغاني أطفال",
)

# Signaux « plus grands » pour l'heuristique d'âge.
OLDER_KEYWORDS = (
    "expérience", "experience", "experiment", "quiz", "documentaire",
    "documentary", "astronomie", "astronomy", "physique", "physics",
    "chimie", "chemistry", "histoire", "history", "géographie",
    "geography", "mathématiques", "mathematics", "تجربة", "اختبار",
)


@dataclass(frozen=True)
class Classification:
    decision: str  # "auto" | "review" | "exclude"
    reason: str  # code court, jamais de texte libre issu des métadonnées


def _contains_keyword(haystack: str, keyword: str) -> bool:
    """Mot entier pour l'alphabet latin (évite « sex » dans « Essex »),
    sous-chaîne pour l'arabe et les expressions (pas de frontières fiables)."""
    if keyword.isascii() and " " not in keyword and "-" not in keyword:
        return re.search(rf"(?<!\w){re.escape(keyword)}(?!\w)", haystack) is not None
    return keyword in haystack


def _first_signal(haystack: str, keywords: tuple[str, ...]) -> str | None:
    for keyword in keywords:
        if _contains_keyword(haystack, keyword):
            return keyword
    return None


def _normalize(value: str) -> str:
    return " ".join((value or "").strip().casefold().split())


def channel_matches(channel_id: str, channel_title: str, entries) -> bool:
    """Correspondance chaîne : channelId exact (insensible à la casse)
    ou nom de chaîne exact (normalisé). Aucune correspondance partielle."""
    cid = _normalize(channel_id)
    title = _normalize(channel_title)
    for entry in entries or ():
        if isinstance(entry, str):
            candidate = _normalize(entry)
            if candidate and candidate in (cid, title):
                return True
        elif isinstance(entry, dict):
            entry_id = _normalize(str(entry.get("channelId") or ""))
            entry_name = _normalize(str(entry.get("name") or entry.get("channelTitle") or ""))
            if entry_id and cid and entry_id == cid:
                return True
            if entry_name and title and entry_name == title:
                return True
    return False


def classify(
    *,
    title: str,
    channel_title: str,
    channel_id: str,
    duration_seconds: int | None,
    embeddable: bool | None,
    made_for_kids: bool | None,
    trusted_channels=(),
    blocked_channels=(),
) -> Classification:
    haystack = f"{title or ''} {channel_title or ''}".casefold()

    if channel_matches(channel_id, channel_title, blocked_channels):
        return Classification("exclude", "excluded_blocked_channel")
    if embeddable is not True:
        # False = non intégrable ; None = inconnu. Le contrat ne sert que
        # embeddable=true : dans les deux cas, jamais dans le catalogue.
        reason = "excluded_not_embeddable" if embeddable is False else "excluded_embeddable_unknown"
        return Classification("exclude", reason)
    if _first_signal(haystack, EXCLUSION_KEYWORDS):
        return Classification("exclude", "excluded_inappropriate_signal")

    if duration_seconds is None:
        return Classification("review", "review_duration_unknown")
    if duration_seconds > MAX_AUTO_DURATION_SECONDS:
        return Classification("review", "review_duration_too_long")
    if _first_signal(haystack, REVIEW_KEYWORDS):
        return Classification("review", "review_ambiguous_signal")

    if made_for_kids is True:
        return Classification("auto", "auto_made_for_kids")
    if channel_matches(channel_id, channel_title, trusted_channels):
        return Classification("auto", "auto_trusted_channel")
    if made_for_kids is False:
        return Classification("review", "review_not_made_for_kids")
    return Classification("review", "review_made_for_kids_unknown")


def age_brackets(
    *,
    title: str,
    channel_title: str,
    category: str,
    duration_seconds: int | None,
    classification: str,
) -> list[str]:
    """Heuristique d'âge prudente — une indication, PAS une garantie.

    Règles (documentées aussi dans le README) :
    - « 2-4 » uniquement pour une vidéo « auto » (donc madeForKids=true ou
      chaîne de confiance, sans signal ambigu, durée <= 180 s) ET soit un
      signal tout-petits explicite, soit une catégorie douce (animaux,
      dessins animés, musique, apprentissage) avec durée <= 120 s.
    - Un signal « plus grands » (expérience, quiz, documentaire…) retire
      le 2-4 ; en « review » il ne reste alors que « 8-12 ».
    - « review » sans signal particulier : « 5-7 » et « 8-12 », jamais 2-4.
    - « auto » sans signal particulier : « 5-7 » et « 8-12 ».
    L'app filtre ensuite selon la tranche choisie par les parents, qui
    peuvent toujours bloquer une vidéo ou une chaîne.
    """
    haystack = f"{title or ''} {channel_title or ''}".casefold()
    has_older = _first_signal(haystack, OLDER_KEYWORDS) is not None
    has_toddler = _first_signal(haystack, TODDLER_KEYWORDS) is not None
    has_ambiguous = _first_signal(haystack, REVIEW_KEYWORDS) is not None

    if classification != "auto":
        if has_older or has_ambiguous:
            return ["8-12"]
        return ["5-7", "8-12"]

    if has_older:
        return ["5-7", "8-12"]
    gentle_category = category in ("animaux", "dessins-animes", "musique", "apprentissage")
    short_enough = duration_seconds is not None and duration_seconds <= 120
    if has_toddler or (gentle_category and short_enough):
        return ["2-4", "5-7", "8-12"]
    return ["5-7", "8-12"]


def dedupe_by_video_id(items, id_of):
    """Déduplication par videoId, première occurrence conservée
    (donc première catégorie/langue trouvée)."""
    seen: set[str] = set()
    result = []
    for item in items:
        video_id = id_of(item)
        if video_id and video_id not in seen:
            seen.add(video_id)
            result.append(item)
    return result
