#!/usr/bin/env python3
"""Générateur massif du catalogue Kids Shorts V07 (GitHub Actions + Pages).

Python bibliothèque standard uniquement (aucune dépendance pip).
Métadonnées uniquement : aucun téléchargement de vidéo, aucun scraping,
aucune clé API sur le téléphone.

Objectif : faire grandir progressivement le catalogue jusqu'à 5 000 vidéos
uniques, puis le maintenir (nouvelles vidéos chaque jour, remplacement des
vidéos supprimées/indisponibles), gratuitement, dans les quotas officiels
YouTube Data API v3 vérifiés le 2026-12-26 :
- search.list : bucket séparé de 100 appels/jour par défaut, chaque page
  compte pour 1 appel. Budget interne par défaut : 90/jour (plafond dur 100).
- autres endpoints (videos.list, channels.list, playlistItems.list) :
  10 000 unités/jour, 1 unité par appel. Budget interne par défaut :
  1 000 unités/jour (10 % du quota), très inférieur au plafond.
- réinitialisation quotidienne à minuit, heure du Pacifique.

Principe de chaque exécution :
1. Récupérer le catalogue précédent (fichier local commité dans le dépôt
   ET/OU catalogue publié sur GitHub Pages, URL configurable) et l'état de
   rotation (docs/state.json local et/ou publié). Fusion des sources,
   dédoublonnage strict par videoId.
2. Valider/actualiser TOUT le catalogue conservé via videos.list par lots
   de 50 (5 000 vidéos = 100 appels = 100 unités) : titre, chaîne,
   miniature, durée, embeddable, madeForKids rafraîchis ; vidéos
   supprimées/privées (absentes de la réponse), non intégrables, bloquées
   ou exclues par les règles prudentes retirées ; reclassification
   auto <-> review selon les mêmes règles prudentes qu'en V04.
   Si cette validation échoue (quota, réseau, clé), RIEN n'est publié :
   le catalogue précédent reste en ligne, le job échoue visiblement.
3. Découverte, chaînes approuvées d'abord : pour chaque chaîne de
   confiance avec channelId, playlist « uploads » (channels.list) puis
   playlistItems.list paginé (1 unité/page de 50), mêmes filtres et même
   classification prudente.
4. Découverte par recherche : matrice 7 catégories x 3 langues x 3 tranches
   d'âge = 63 combinaisons, variantes de requêtes (synonymes FR/EN/AR),
   priorité aux combinaisons déficitaires par rapport à la distribution
   cible, rotation quotidienne déterministe (variante, ordre
   relevance/date/viewCount, fenêtre publishedAfter), pagination par
   pageToken (maxResults=50, safeSearch=strict, videoEmbeddable=true,
   videoDuration=short, relevanceLanguage), arrêt de pagination d'une
   requête si le rendement en nouvelles vidéos uniques est faible.
   Le budget de recherches n'est jamais dépassé (compteur interne).
5. Validation des nouvelles candidates via videos.list (lots de 50),
   classification prudente inchangée : « auto » seulement si tout est
   confirmé, « review » (À vérifier) au moindre doute, exclues jamais
   écrites. Le volume ne baisse jamais la qualité.
6. Fusion anciens + nouveaux (catégories/langues fusionnées en listes,
   catégorie/langue primaires conservées), élagage au plafond cible
   (priorité : auto, chaîne approuvée, cases déficitaires, fraîcheur ;
   retrait d'abord des review anciennes des cases sur-représentées),
   garde anti-régression, écriture atomique compacte de docs/catalog.json
   et docs/state.json, résumé dans GITHUB_STEP_SUMMARY.

Quota atteint pendant la découverte (recherche ou validation des
nouveautés) : arrêt propre, publication de la fusion valide (anciens
validés + nouveautés déjà obtenues/validées), avertissement explicite dans
le résumé Actions, la rotation reprend à l'exécution suivante.
Clé absente/invalide : aucun écrasement, échec visible (comme en V04).

La clé YOUTUBE_API_KEY vient de l'environnement (secret GitHub Actions),
part uniquement en en-tête X-Goog-Api-Key, n'apparaît jamais dans les
messages, les URL ni le catalogue.

Transport injectable pour les tests : aucun appel réel en test.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA_VERSION = 1  # inchangé : compatibilité Android V06/V07
GENERATOR_VERSION = "v07"
API_BASE = "https://www.googleapis.com/youtube/v3"
OUTBOUND_TIMEOUT_SECONDS = 15
DEFAULT_PREVIOUS_CATALOG_URL = (
    "https://alivisionssteam-hub.github.io/kids-shorts-server/catalog.json"
)
DEFAULT_PREVIOUS_STATE_URL = (
    "https://alivisionssteam-hub.github.io/kids-shorts-server/state.json"
)

# Plafonds durs (quotas officiels) et valeurs par défaut prudentes.
SEARCH_HARD_CAP_PER_DAY = 100
UNIT_HARD_CAP_PER_DAY = 10_000
TARGET_HARD_CAP = 5_000
DEFAULT_SEARCH_BUDGET = 90
DEFAULT_TARGET_SIZE = 5_000
DEFAULT_UNIT_BUDGET = 1_000
DEFAULT_MAX_RESULTS_PER_PAGE = 50
DEFAULT_PAGES_PER_QUERY = 3
DEFAULT_MIN_NEW_UNIQUE_PER_PAGE = 5
DEFAULT_MAX_REGRESSION_RATIO = 0.20
DEFAULT_TRUSTED_PAGES_PER_CHANNEL = 2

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

# ---------------------------------------------------------------------------
# Classification prudente (inchangée depuis V04)
# ---------------------------------------------------------------------------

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

REVIEW_KEYWORDS = (
    "prank", "farce", "challenge", "défi", "defi", "crying", "pleure",
    "pleurs", "angry", "colère", "colere", "fight", "bagarre", "spider",
    "araignée", "araignee", "snake", "serpent", "danger", "dangereux",
    "stunt", "cascade", "chute", "tombe", "fail", "accident", "hurle",
    "scream", "مقلب", "تحدي", "خطر", "بكاء", "غضب",
)

TODDLER_KEYWORDS = (
    "tout-petit", "tout-petits", "tout petit", "bébé", "bebe", "comptine",
    "berceuse", "toddler", "toddlers", "baby", "nursery rhyme", "lullaby",
    "للأطفال الصغار", "رضيع", "تهويدة", "أغاني أطفال",
)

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


def _word_set(haystack: str) -> set:
    return set(re.findall(r"\w+", haystack))


def _contains_keyword(haystack: str, keyword: str, words=None) -> bool:
    """Mot entier pour l'alphabet latin (évite « sex » dans « Essex »),
    sous-chaîne pour l'arabe et les expressions. `words` (ensemble des
    mots du texte) accélère les grandes validations (5 000 vidéos)."""
    if " " not in keyword and "-" not in keyword and not re.search(
            r"[\u0600-\u06FF]", keyword):
        if words is not None:
            return keyword in words
        return re.search(rf"(?<!\w){re.escape(keyword)}(?!\w)", haystack) is not None
    return keyword in haystack


def _first_signal(haystack: str, keywords, words=None) -> str | None:
    for keyword in keywords:
        if _contains_keyword(haystack, keyword, words):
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
    words = _word_set(haystack)

    if channel_matches(channel_id, channel_title, blocked_channels):
        return Classification("exclude", "excluded_blocked_channel")
    if embeddable is not True:
        reason = "excluded_not_embeddable" if embeddable is False else "excluded_embeddable_unknown"
        return Classification("exclude", reason)
    if _first_signal(haystack, EXCLUSION_KEYWORDS, words):
        return Classification("exclude", "excluded_inappropriate_signal")

    if duration_seconds is None:
        return Classification("review", "review_duration_unknown")
    if duration_seconds > MAX_AUTO_DURATION_SECONDS:
        return Classification("review", "review_duration_too_long")
    if _first_signal(haystack, REVIEW_KEYWORDS, words):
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
    « 2-4 » uniquement pour une vidéo « auto » avec signal tout-petits
    explicite, ou catégorie douce avec durée <= 120 s ; jamais en review."""
    haystack = f"{title or ''} {channel_title or ''}".casefold()
    words = _word_set(haystack)
    has_older = _first_signal(haystack, OLDER_KEYWORDS, words) is not None
    has_toddler = _first_signal(haystack, TODDLER_KEYWORDS, words) is not None
    has_ambiguous = _first_signal(haystack, REVIEW_KEYWORDS, words) is not None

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
    seen: set[str] = set()
    result = []
    for item in items:
        video_id = id_of(item)
        if video_id and video_id not in seen:
            seen.add(video_id)
            result.append(item)
    return result


# ---------------------------------------------------------------------------
# Configuration (variables d'environnement du workflow)
# ---------------------------------------------------------------------------

@dataclass
class GeneratorConfig:
    search_budget: int = DEFAULT_SEARCH_BUDGET
    target_size: int = DEFAULT_TARGET_SIZE
    unit_budget: int = DEFAULT_UNIT_BUDGET
    max_results_per_page: int = DEFAULT_MAX_RESULTS_PER_PAGE
    pages_per_query: int = DEFAULT_PAGES_PER_QUERY
    min_new_unique_per_page: int = DEFAULT_MIN_NEW_UNIQUE_PER_PAGE
    max_regression_ratio: float = DEFAULT_MAX_REGRESSION_RATIO
    trusted_pages_per_channel: int = DEFAULT_TRUSTED_PAGES_PER_CHANNEL
    previous_catalog_url: str = DEFAULT_PREVIOUS_CATALOG_URL
    previous_state_url: str = DEFAULT_PREVIOUS_STATE_URL
    warnings: list = field(default_factory=list)

    def __post_init__(self):
        # Plafonds durs : jamais au-delà des quotas officiels / de la cible.
        if self.search_budget > SEARCH_HARD_CAP_PER_DAY:
            self.warnings.append("search_budget_clamped_to_100")
            self.search_budget = SEARCH_HARD_CAP_PER_DAY
        self.search_budget = max(0, int(self.search_budget))
        if self.unit_budget > UNIT_HARD_CAP_PER_DAY:
            self.warnings.append("unit_budget_clamped_to_10000")
            self.unit_budget = UNIT_HARD_CAP_PER_DAY
        self.unit_budget = max(0, int(self.unit_budget))
        if self.target_size > TARGET_HARD_CAP:
            self.warnings.append("target_clamped_to_5000")
            self.target_size = TARGET_HARD_CAP
        self.target_size = max(1, int(self.target_size))
        self.max_results_per_page = max(1, min(50, int(self.max_results_per_page)))
        self.pages_per_query = max(1, min(10, int(self.pages_per_query)))
        self.min_new_unique_per_page = max(0, int(self.min_new_unique_per_page))
        self.max_regression_ratio = max(0.0, min(1.0, float(self.max_regression_ratio)))
        self.trusted_pages_per_channel = max(0, min(20, int(self.trusted_pages_per_channel)))


def _env_int(env, name, default):
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(
            f"Variable {name} invalide : « {raw} » n'est pas un nombre entier."
        ) from None


def _env_float(env, name, default):
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw.replace(",", "."))
    except ValueError:
        raise ValueError(
            f"Variable {name} invalide : « {raw} » n'est pas un nombre."
        ) from None


def config_from_env(env) -> GeneratorConfig:
    """Lit les budgets depuis l'environnement. Une valeur vide = défaut.
    PREVIOUS_CATALOG_URL / PREVIOUS_STATE_URL vides explicites via « none »
    désactivent la lecture distante (le fichier local reste lu)."""
    def _url(name, default):
        raw = env.get(name)
        if raw is None:
            return default
        raw = raw.strip()
        if raw.casefold() in ("", "none", "off", "disabled"):
            return ""
        return raw

    return GeneratorConfig(
        search_budget=_env_int(env, "SEARCH_BUDGET_PER_DAY", DEFAULT_SEARCH_BUDGET),
        target_size=_env_int(env, "TARGET_CATALOG_SIZE", DEFAULT_TARGET_SIZE),
        unit_budget=_env_int(env, "UNIT_BUDGET_PER_DAY", DEFAULT_UNIT_BUDGET),
        max_results_per_page=_env_int(env, "MAX_RESULTS_PER_PAGE", DEFAULT_MAX_RESULTS_PER_PAGE),
        pages_per_query=_env_int(env, "PAGES_PER_QUERY", DEFAULT_PAGES_PER_QUERY),
        min_new_unique_per_page=_env_int(
            env, "MIN_NEW_UNIQUE_PER_PAGE", DEFAULT_MIN_NEW_UNIQUE_PER_PAGE),
        max_regression_ratio=_env_float(
            env, "MAX_REGRESSION_RATIO", DEFAULT_MAX_REGRESSION_RATIO),
        trusted_pages_per_channel=_env_int(
            env, "TRUSTED_PAGES_PER_CHANNEL", DEFAULT_TRUSTED_PAGES_PER_CHANNEL),
        previous_catalog_url=_url("PREVIOUS_CATALOG_URL", DEFAULT_PREVIOUS_CATALOG_URL),
        previous_state_url=_url("PREVIOUS_STATE_URL", DEFAULT_PREVIOUS_STATE_URL),
    )


# ---------------------------------------------------------------------------
# Requêtes de recherche : variantes par catégorie/langue, termes par âge
# ---------------------------------------------------------------------------

# 3 variantes de sujet par catégorie et par langue (synonymes enfants).
# La variante tourne chaque jour : le même budget explore des résultats
# différents au lieu de re-demander toujours la même première page.
SEARCH_VARIANTS = {
    "fr": {
        "animaux": ("animaux mignons", "bébés animaux", "animaux de la ferme"),
        "dessins-animes": ("dessin animé", "cartoon rigolo", "personnages animés"),
        "sciences": ("sciences amusantes", "expériences faciles", "pourquoi comment"),
        "dessin": ("apprendre à dessiner", "dessin facile étape par étape", "coloriage dessin"),
        "musique": ("chansons", "comptines", "musique douce"),
        "espace": ("espace planètes", "fusée étoiles", "système solaire"),
        "apprentissage": ("apprendre couleurs chiffres lettres", "apprendre les formes",
                          "mots et vocabulaire"),
    },
    "en": {
        "animaux": ("cute animals", "baby animals", "farm animals"),
        "dessins-animes": ("cartoon", "funny cartoon", "animated characters"),
        "sciences": ("fun science", "easy experiments", "why and how"),
        "dessin": ("learn to draw", "easy drawing step by step", "coloring drawing"),
        "musique": ("songs", "nursery rhymes", "gentle music"),
        "espace": ("space planets", "rocket stars", "solar system"),
        "apprentissage": ("learn colors numbers letters", "learn shapes", "words vocabulary"),
    },
    "ar": {
        "animaux": ("حيوانات لطيفة", "صغار الحيوانات", "حيوانات المزرعة"),
        "dessins-animes": ("رسوم متحركة", "كرتون مضحك", "شخصيات كرتونية"),
        "sciences": ("علوم ممتعة", "تجارب سهلة", "لماذا وكيف"),
        "dessin": ("تعلم الرسم", "رسم سهل خطوة بخطوة", "تلوين ورسم"),
        "musique": ("أغاني", "أناشيد أطفال", "موسيقى هادئة"),
        "espace": ("الفضاء والكواكب", "صاروخ ونجوم", "المجموعة الشمسية"),
        "apprentissage": ("تعلم الألوان والأرقام والحروف", "تعلم الأشكال", "كلمات ومفردات"),
    },
}

AGE_TERMS = {
    "fr": {"2-4": "pour bébés tout-petits", "5-7": "pour enfants",
           "8-12": "expliqué aux enfants curieux"},
    "en": {"2-4": "for toddlers babies", "5-7": "for kids",
           "8-12": "explained for curious kids"},
    "ar": {"2-4": "للأطفال الصغار", "5-7": "للأطفال", "8-12": "شرح للأطفال الفضوليين"},
}

SEARCH_ORDERS = ("relevance", "date", "viewCount")


def build_search_query(category: str, language: str, age: str = "5-7",
                       variant: int = 0) -> str:
    topics = SEARCH_VARIANTS[language][category]
    topic = topics[variant % len(topics)]
    return f"{topic} {AGE_TERMS[language][age]} #shorts"


def build_search_url(category: str, language: str, max_results: int,
                     query: str | None = None, page_token: str | None = None,
                     order: str | None = None,
                     published_after: str | None = None) -> str:
    params = {
        "part": "snippet",
        "type": "video",
        "safeSearch": "strict",
        "videoEmbeddable": "true",
        "videoDuration": "short",
        "relevanceLanguage": language,
        "maxResults": str(max(1, min(50, int(max_results)))),
        "q": query or build_search_query(category, language),
    }
    if order in SEARCH_ORDERS:
        params["order"] = order
    if published_after:
        params["publishedAfter"] = published_after
    if page_token:
        params["pageToken"] = page_token
    return f"{API_BASE}/search?{urllib.parse.urlencode(params)}"


def build_videos_url(video_ids: list[str]) -> str:
    params = {"part": "snippet,contentDetails,status", "id": ",".join(video_ids[:50])}
    return f"{API_BASE}/videos?{urllib.parse.urlencode(params)}"


def build_channels_url(channel_ids: list[str]) -> str:
    params = {"part": "contentDetails,snippet", "id": ",".join(channel_ids[:50])}
    return f"{API_BASE}/channels?{urllib.parse.urlencode(params)}"


def build_playlist_items_url(playlist_id: str, max_results: int,
                             page_token: str | None = None) -> str:
    params = {
        "part": "snippet,contentDetails",
        "playlistId": playlist_id,
        "maxResults": str(max(1, min(50, int(max_results)))),
    }
    if page_token:
        params["pageToken"] = page_token
    return f"{API_BASE}/playlistItems?{urllib.parse.urlencode(params)}"


_DURATION_RE = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$"
)


def parse_iso_duration_seconds(value) -> int | None:
    if not value or not isinstance(value, str):
        return None
    match = _DURATION_RE.match(value.strip())
    if not match:
        return None
    days, hours, minutes, seconds = match.groups()
    if days is None and hours is None and minutes is None and seconds is None:
        return None
    return (
        int(days or 0) * 86400
        + int(hours or 0) * 3600
        + int(minutes or 0) * 60
        + int(float(seconds or 0))
    )


class YouTubeError(Exception):
    """Erreur API traduite en code court, sans secret ni corps brut."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class BudgetExhausted(Exception):
    """Budget interne atteint (recherches ou unités) : arrêt propre,
    jamais un dépassement du quota officiel."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind  # "search" | "units"


def _error_from_response(status: int, payload: dict) -> YouTubeError:
    reason = ""
    try:
        errors = payload.get("error", {}).get("errors", [])
        if errors:
            reason = str(errors[0].get("reason") or "")
    except AttributeError:
        reason = ""
    lowered = reason.casefold()
    if status == 403 and ("quota" in lowered or "dailylimit" in lowered or "ratelimit" in lowered):
        return YouTubeError(
            "youtube_quota_exceeded",
            "Quota YouTube Data API dépassé pour aujourd'hui ; "
            "le dernier catalogue valide reste en place.",
        )
    if status in (400, 401) or "keyinvalid" in lowered or "apikey" in lowered:
        return YouTubeError(
            "youtube_api_key_invalid",
            "Clé YouTube Data API refusée par Google ; vérifiez le secret "
            "YOUTUBE_API_KEY et les restrictions de la clé.",
        )
    if status == 403:
        return YouTubeError(
            "youtube_forbidden",
            "Accès refusé par YouTube Data API ; vérifiez l'activation de "
            "l'API et les restrictions de la clé.",
        )
    return YouTubeError("youtube_api_error", f"Erreur YouTube Data API (HTTP {status}).")


def default_transport(url: str, headers: dict, timeout: float):
    """Transport réel YouTube (urllib). Retourne (statut HTTP, dict JSON)."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(4_000_000)
            return response.status, json.loads(body.decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(200_000)
            payload = json.loads(body.decode("utf-8", "replace") or "{}")
        except Exception:
            payload = {}
        return exc.code, payload
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise YouTubeError(
            "youtube_network_error",
            "Impossible de joindre YouTube Data API (réseau ou délai dépassé).",
        ) from exc


def default_fetch_json(url: str, timeout: float = 20.0):
    """Lecture du catalogue/état précédent publié (Pages). AUCUNE clé API
    n'est envoyée : c'est un fichier public. Retourne (statut, dict|None).
    Lève OSError/ValueError en cas d'échec réseau ou JSON illisible."""
    request = urllib.request.Request(
        url, headers={"Accept": "application/json",
                      "User-Agent": "kids-shorts-catalog-generator"}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(32_000_000)
            return response.status, json.loads(body.decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return exc.code, None


def _thumbnail_url(snippet: dict, video_id: str) -> str:
    thumbnails = snippet.get("thumbnails") or {}
    for key in ("high", "medium", "default"):
        entry = thumbnails.get(key) or {}
        url = entry.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _candidate_from_snippet(video_id: str, snippet: dict) -> dict:
    return {
        "videoId": video_id,
        "title": html.unescape(str(snippet.get("title") or "")),
        "channelId": str(snippet.get("channelId") or ""),
        "channelTitle": html.unescape(str(snippet.get("channelTitle") or "")),
        "publishedAt": snippet.get("publishedAt"),
        "thumbnailUrl": _thumbnail_url(snippet, video_id),
    }


class YouTubeClient:
    """Client avec compteurs de budget internes : chaque appel est compté
    AVANT émission ; le budget configuré n'est jamais dépassé."""

    def __init__(self, api_key: str, transport=None,
                 timeout: float = OUTBOUND_TIMEOUT_SECONDS,
                 search_budget: int = DEFAULT_SEARCH_BUDGET,
                 unit_budget: int = DEFAULT_UNIT_BUDGET):
        self._api_key = (api_key or "").strip()
        self._transport = transport or default_transport
        self._timeout = timeout
        self.search_budget = max(0, int(search_budget))
        self.unit_budget = max(0, int(unit_budget))
        self.search_calls = 0
        self.unit_calls = 0  # 1 unité par appel non-search

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    @property
    def search_remaining(self) -> int:
        return self.search_budget - self.search_calls

    @property
    def units_remaining(self) -> int:
        return self.unit_budget - self.unit_calls

    def _get(self, url: str, kind: str) -> dict:
        if kind == "search":
            if self.search_calls >= self.search_budget:
                raise BudgetExhausted("search")
            self.search_calls += 1
        else:
            if self.unit_calls >= self.unit_budget:
                raise BudgetExhausted("units")
            self.unit_calls += 1
        # La clé part en en-tête uniquement ; l'URL ne la contient jamais.
        headers = {"Accept": "application/json", "X-Goog-Api-Key": self._api_key}
        status, payload = self._transport(url, headers, self._timeout)
        if status != 200:
            raise _error_from_response(status, payload if isinstance(payload, dict) else {})
        return payload if isinstance(payload, dict) else {}

    def search_page(self, *, category: str, language: str, max_results: int,
                    query: str | None = None, page_token: str | None = None,
                    order: str | None = None,
                    published_after: str | None = None):
        """Une page de search.list. Retourne (candidates, nextPageToken|None)."""
        payload = self._get(
            build_search_url(category, language, max_results, query=query,
                             page_token=page_token, order=order,
                             published_after=published_after),
            kind="search",
        )
        candidates = []
        for item in payload.get("items") or []:
            if not isinstance(item, dict):
                continue
            video_id = str((item.get("id") or {}).get("videoId") or "").strip()
            if not video_id:
                continue
            cand = _candidate_from_snippet(video_id, item.get("snippet") or {})
            cand["category"] = category
            cand["language"] = language
            candidates.append(cand)
        next_token = payload.get("nextPageToken")
        return candidates, (next_token if isinstance(next_token, str) and next_token else None)

    def search(self, category: str, language: str, max_results: int) -> list[dict]:
        candidates, _ = self.search_page(
            category=category, language=language, max_results=max_results)
        return candidates

    def videos_details_chunk(self, video_ids: list[str]) -> dict[str, dict]:
        """Un seul appel videos.list (<= 50 id, 1 unité)."""
        payload = self._get(build_videos_url(video_ids[:50]), kind="units")
        details: dict[str, dict] = {}
        for item in payload.get("items") or []:
            if not isinstance(item, dict):
                continue
            video_id = str(item.get("id") or "").strip()
            if not video_id:
                continue
            snippet = item.get("snippet") or {}
            status = item.get("status") or {}
            content = item.get("contentDetails") or {}
            detail = _candidate_from_snippet(video_id, snippet)
            detail.update({
                "durationSeconds": parse_iso_duration_seconds(content.get("duration")),
                "embeddable": status.get("embeddable") if isinstance(status.get("embeddable"), bool) else None,
                "madeForKids": status.get("madeForKids") if isinstance(status.get("madeForKids"), bool) else None,
            })
            details[video_id] = detail
        return details

    def videos_details(self, video_ids: list[str]) -> dict[str, dict]:
        details: dict[str, dict] = {}
        for start in range(0, len(video_ids), 50):
            details.update(self.videos_details_chunk(video_ids[start:start + 50]))
        return details

    def channels_uploads(self, channel_ids: list[str]) -> dict[str, dict]:
        """channels.list par lots de 50 (1 unité/appel) :
        channelId -> {uploadsPlaylistId, channelTitle}."""
        result: dict[str, dict] = {}
        ids = [c for c in channel_ids if c]
        for start in range(0, len(ids), 50):
            payload = self._get(build_channels_url(ids[start:start + 50]), kind="units")
            for item in payload.get("items") or []:
                if not isinstance(item, dict):
                    continue
                channel_id = str(item.get("id") or "").strip()
                related = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {})
                uploads = related.get("uploads")
                if channel_id and isinstance(uploads, str) and uploads:
                    result[channel_id] = {
                        "uploadsPlaylistId": uploads,
                        "channelTitle": html.unescape(
                            str((item.get("snippet") or {}).get("title") or "")),
                    }
        return result

    def playlist_items_page(self, playlist_id: str, max_results: int,
                            page_token: str | None = None):
        """Une page de playlistItems.list (1 unité). Retourne
        (candidates, nextPageToken|None)."""
        payload = self._get(
            build_playlist_items_url(playlist_id, max_results, page_token),
            kind="units",
        )
        candidates = []
        for item in payload.get("items") or []:
            if not isinstance(item, dict):
                continue
            snippet = item.get("snippet") or {}
            video_id = str(
                ((item.get("contentDetails") or {}).get("videoId"))
                or ((snippet.get("resourceId") or {}).get("videoId"))
                or ""
            ).strip()
            if not video_id:
                continue
            candidates.append(_candidate_from_snippet(video_id, snippet))
        next_token = payload.get("nextPageToken")
        return candidates, (next_token if isinstance(next_token, str) and next_token else None)


# ---------------------------------------------------------------------------
# Chaînes de confiance / bloquées + catalogue précédent + état
# ---------------------------------------------------------------------------

def load_channel_list(config_dir: str | Path, filename: str) -> list:
    """Charge config/trusted_channels.json ou blocked_channels.json.
    Entrée de confiance enrichie V07 :
    {"channelId": "UC…", "name": "Nom exact",
     "category": "musique", "language": "fr", "ageBrackets": ["2-4","5-7"]}
    category/language/ageBrackets sont optionnels (recommandés : ils
    classent les vidéos découvertes via la playlist uploads de la chaîne).
    Fichier absent/illisible -> liste vide."""
    path = Path(config_dir) / filename
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        channels = data.get("channels")
        return channels if isinstance(channels, list) else []
    return data if isinstance(data, list) else []


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_categories(values, fallback: str) -> list[str]:
    result = []
    for value in values or ():
        if value in CATEGORIES and value not in result:
            result.append(value)
    if fallback in CATEGORIES and fallback not in result:
        result.insert(0, fallback)
    return result or [fallback if fallback in CATEGORIES else "apprentissage"]


def _valid_languages(values, fallback: str) -> list[str]:
    result = []
    for value in values or ():
        if value in LANGUAGES and value not in result:
            result.append(value)
    if fallback in LANGUAGES and fallback not in result:
        result.insert(0, fallback)
    return result or [fallback if fallback in LANGUAGES else "fr"]


def _valid_age_brackets(values) -> list[str]:
    result = [a for a in AGE_BRACKETS if a in (values or ())]
    return result or ["5-7", "8-12"]


def sanitize_previous_videos(raw_videos) -> list[dict]:
    """Nettoie les vidéos d'un catalogue précédent (local ou publié) :
    videoId obligatoire, dédoublonnage strict avec fusion des
    catégories/langues/tranches en cas de doublon."""
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for raw in raw_videos or ():
        if not isinstance(raw, dict):
            continue
        video_id = str(raw.get("videoId") or "").strip()
        if not video_id:
            continue
        category = raw.get("category") if raw.get("category") in CATEGORIES else "apprentissage"
        language = raw.get("language") if raw.get("language") in LANGUAGES else "fr"
        video = {
            "videoId": video_id,
            "title": str(raw.get("title") or ""),
            "channelId": str(raw.get("channelId") or ""),
            "channelTitle": str(raw.get("channelTitle") or ""),
            "category": category,
            "language": language,
            "categories": _valid_categories(raw.get("categories"), category),
            "languages": _valid_languages(raw.get("languages"), language),
            "ageBrackets": _valid_age_brackets(raw.get("ageBrackets")),
            "durationSeconds": raw.get("durationSeconds")
                if isinstance(raw.get("durationSeconds"), int) else None,
            "madeForKids": raw.get("madeForKids")
                if isinstance(raw.get("madeForKids"), bool) else None,
            "embeddable": True,
            "thumbnailUrl": str(raw.get("thumbnailUrl") or ""),
            "publishedAt": raw.get("publishedAt"),
            "classification": raw.get("classification")
                if raw.get("classification") in ("auto", "review") else "review",
            "reason": str(raw.get("reason") or "review_made_for_kids_unknown"),
        }
        if video_id in by_id:
            existing = by_id[video_id]
            existing["categories"] = _valid_categories(
                existing["categories"] + video["categories"], existing["category"])
            existing["languages"] = _valid_languages(
                existing["languages"] + video["languages"], existing["language"])
            existing["ageBrackets"] = _valid_age_brackets(
                existing["ageBrackets"] + video["ageBrackets"])
        else:
            by_id[video_id] = video
            order.append(video_id)
    return [by_id[video_id] for video_id in order]


def merge_previous_catalogs(catalogs) -> tuple[list[dict], dict]:
    """Fusionne plusieurs sources de catalogue précédent (local + publié).
    Retourne (vidéos uniques nettoyées, meta fusionnée la plus récente)."""
    all_videos: list = []
    best_meta: dict = {}
    best_generated = ""
    for catalog in catalogs or ():
        if not isinstance(catalog, dict):
            continue
        videos = catalog.get("videos")
        if isinstance(videos, list):
            all_videos.extend(videos)
        generated = str(catalog.get("generatedAt") or "")
        if generated >= best_generated and isinstance(catalog.get("meta"), dict):
            best_generated = generated
            best_meta = catalog["meta"]
    return sanitize_previous_videos(all_videos), best_meta



def load_previous_sources(local_path: Path | None, remote_url: str,
                          fetch=None) -> tuple[list[dict], list[str], bool]:
    """Retourne (liste de dicts sources valides, avertissements,
    local_illisible). Aucune source valide n'est pas une erreur en soi
    (première exécution) ; c'est l'appelant qui décide avec la garde
    anti-régression."""
    sources: list[dict] = []
    warnings: list[str] = []
    local_unreadable = False
    if local_path is not None and Path(local_path).exists():
        try:
            raw = Path(local_path).read_bytes()
            if raw.strip():
                parsed = json.loads(raw.decode("utf-8"))
                if isinstance(parsed, dict):
                    sources.append(parsed)
                else:
                    local_unreadable = True
                    warnings.append("previous_local_invalid")
        except (OSError, ValueError):
            local_unreadable = True
            warnings.append("previous_local_unreadable")
    if remote_url:
        fetch_fn = fetch or default_fetch_json
        try:
            status, remote = fetch_fn(remote_url)
        except Exception:
            status, remote = None, None
            warnings.append("previous_remote_unreachable")
        if status == 200 and isinstance(remote, dict):
            sources.append(remote)
        elif status == 404:
            warnings.append("previous_remote_not_found")
        elif status is not None:
            warnings.append(f"previous_remote_http_{status}")
    return sources, warnings, local_unreadable


def merge_previous_states(states, catalog_meta: dict | None = None) -> dict:
    """État de rotation fusionné : la source avec le plus grand runCount
    (ou updatedAt le plus récent) gagne ; repli sur meta du catalogue
    précédent (rotationIndex) si aucun state.json n'existe encore."""
    best: dict = {}
    best_key = (-1, "")
    for state in states or ():
        if not isinstance(state, dict):
            continue
        try:
            run_count = int(state.get("runCount") or 0)
        except (TypeError, ValueError):
            run_count = 0
        key = (run_count, str(state.get("updatedAt") or ""))
        if key >= best_key:
            best_key, best = key, state
    if not best and isinstance(catalog_meta, dict) and "rotationIndex" in catalog_meta:
        best = {"rotationIndex": catalog_meta.get("rotationIndex")}
    first_seen = best.get("firstSeen") if isinstance(best.get("firstSeen"), dict) else {}
    cumulative = best.get("cumulative") if isinstance(best.get("cumulative"), dict) else {}
    try:
        rotation = int(best.get("rotationIndex") or 0) % 63
    except (TypeError, ValueError):
        rotation = 0
    try:
        run_count = int(best.get("runCount") or 0)
    except (TypeError, ValueError):
        run_count = 0
    return {
        "rotationIndex": rotation,
        "runCount": run_count,
        "firstSeen": {str(k): str(v) for k, v in first_seen.items() if k and v},
        "cumulative": cumulative,
    }


# ---------------------------------------------------------------------------
# Distribution, plan équilibré 7 x 3 x 3, rotation
# ---------------------------------------------------------------------------

def distribution(videos) -> dict:
    """Distribution par catégorie primaire, langue primaire (sommes = total)
    et par tranche d'âge en appartenance (une vidéo peut compter dans
    plusieurs tranches : la somme peut dépasser le total)."""
    categories = {c: 0 for c in CATEGORIES}
    languages = {lang: 0 for lang in LANGUAGES}
    ages = {a: 0 for a in AGE_BRACKETS}
    for video in videos:
        if video.get("category") in categories:
            categories[video["category"]] += 1
        if video.get("language") in languages:
            languages[video["language"]] += 1
        for age in video.get("ageBrackets") or ():
            if age in ages:
                ages[age] += 1
    return {"categories": categories, "languages": languages, "ageBrackets": ages}


def cell_counts(videos) -> dict[tuple, int]:
    counts: dict[tuple, int] = {}
    for video in videos:
        for age in video.get("ageBrackets") or ("5-7",):
            key = (video.get("category"), video.get("language"), age)
            counts[key] = counts.get(key, 0) + 1
    return counts


@dataclass
class SearchCombo:
    index: int
    category: str
    language: str
    age: str
    query: str
    order: str
    published_after: str | None
    deficit: float
    rotation_distance: int
    rank: int = 0


def build_plan(retained_videos, target_size: int, rotation_index: int,
               now: datetime) -> list[SearchCombo]:
    """Plan des 63 combinaisons, triées : déficit décroissant d'abord
    (cases sous le plancher cible/63), puis distance de rotation.
    Variante de requête, ordre et fenêtre publishedAfter tournent de façon
    déterministe selon le jour et la combinaison."""
    counts = cell_counts(retained_videos)
    cell_floor = max(1, target_size // 63)
    day_number = now.date().toordinal()
    combos: list[SearchCombo] = []
    index = 0
    for category in CATEGORIES:
        for language in LANGUAGES:
            for age in AGE_BRACKETS:
                count = counts.get((category, language, age), 0)
                deficit = max(0.0, 1.0 - count / cell_floor)
                phase = (day_number + index) % 4
                if phase == 0:
                    order, published_after = "relevance", None
                elif phase == 1:
                    order, published_after = "date", None
                elif phase == 2:
                    order, published_after = "viewCount", None
                else:
                    order = "relevance"
                    published_after = iso_utc(now - timedelta(days=180))
                combos.append(SearchCombo(
                    index=index, category=category, language=language, age=age,
                    query=build_search_query(category, language, age,
                                             variant=day_number + index),
                    order=order, published_after=published_after,
                    deficit=round(deficit, 4),
                    rotation_distance=(index - rotation_index) % 63,
                ))
                index += 1
    combos.sort(key=lambda c: (-c.deficit, c.rotation_distance, c.index))
    for rank, combo in enumerate(combos):
        combo.rank = rank
    return combos


# ---------------------------------------------------------------------------
# Validation / actualisation et construction des vidéos du catalogue
# ---------------------------------------------------------------------------

def _build_video(*, video_id, detail, fallback, category, language,
                 categories, languages, previous_age_brackets,
                 trusted_channels, blocked_channels,
                 age_hint=None) -> tuple[dict | None, Classification]:
    title = detail["title"] or fallback.get("title") or ""
    channel_title = detail["channelTitle"] or fallback.get("channelTitle") or ""
    channel_id = detail["channelId"] or fallback.get("channelId") or ""
    result = classify(
        title=title, channel_title=channel_title, channel_id=channel_id,
        duration_seconds=detail["durationSeconds"],
        embeddable=detail["embeddable"], made_for_kids=detail["madeForKids"],
        trusted_channels=trusted_channels, blocked_channels=blocked_channels,
    )
    if result.decision == "exclude":
        return None, result
    brackets = age_brackets(
        title=title, channel_title=channel_title, category=category,
        duration_seconds=detail["durationSeconds"],
        classification=result.decision,
    )
    if result.decision == "auto":
        # Fusion prudente des tranches : uniquement en auto, et l'indice
        # d'âge d'une chaîne approuvée ne peut qu'ajouter des tranches
        # >= 5-7 ou confirmer ; « 2-4 » exige l'heuristique tout-petits
        # ou la catégorie douce courte (déjà dans brackets).
        merged = list(brackets)
        for age in previous_age_brackets or ():
            if age in AGE_BRACKETS and age not in merged:
                merged.append(age)
        for age in age_hint or ():
            if age in ("5-7", "8-12") and age not in merged:
                merged.append(age)
        brackets = [a for a in AGE_BRACKETS if a in merged]
    video = {
        "videoId": video_id,
        "title": title,
        "channelId": channel_id,
        "channelTitle": channel_title,
        "category": category,
        "language": language,
        "categories": _valid_categories(categories, category),
        "languages": _valid_languages(languages, language),
        "ageBrackets": brackets,
        "durationSeconds": detail["durationSeconds"],
        "madeForKids": detail["madeForKids"],
        "embeddable": True,
        "thumbnailUrl": detail["thumbnailUrl"] or fallback.get("thumbnailUrl") or "",
        "publishedAt": detail["publishedAt"] or fallback.get("publishedAt"),
        "classification": result.decision,
        "reason": result.reason,
    }
    return video, result


def validate_existing(client: YouTubeClient, previous_videos,
                      trusted_channels, blocked_channels) -> dict:
    """Valide/actualise tout le catalogue précédent. Lève YouTubeError /
    BudgetExhausted à la moindre erreur : l'appelant ne publie rien.
    Retourne retained, removed (supprimées/exclues), reclassified."""
    retained: list[dict] = []
    removed = 0
    reclassified = 0
    ids = [v["videoId"] for v in previous_videos]
    for start in range(0, len(ids), 50):
        chunk = previous_videos[start:start + 50]
        details = client.videos_details_chunk([v["videoId"] for v in chunk])
        for previous in chunk:
            detail = details.get(previous["videoId"])
            if detail is None:
                removed += 1  # supprimée, privée ou indisponible
                continue
            video, result = _build_video(
                video_id=previous["videoId"], detail=detail, fallback=previous,
                category=previous["category"], language=previous["language"],
                categories=previous.get("categories"),
                languages=previous.get("languages"),
                previous_age_brackets=previous.get("ageBrackets"),
                trusted_channels=trusted_channels,
                blocked_channels=blocked_channels,
            )
            if video is None:
                removed += 1
                continue
            if video["classification"] != previous.get("classification"):
                reclassified += 1
            retained.append(video)
    return {"retained": retained, "removed": removed, "reclassified": reclassified}


# ---------------------------------------------------------------------------
# Découverte : chaînes approuvées d'abord, puis recherches paginées
# ---------------------------------------------------------------------------

_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_CATEGORY_HINTS = {
    "animaux": ("animal", "chat", "chien", "cat", "dog", "حيوان"),
    "dessins-animes": ("cartoon", "dessin animé", "كرتون", "رسوم"),
    "sciences": ("science", "expérience", "experiment", "علوم", "تجربة"),
    "dessin": ("dessin", "draw", "coloriage", "رسم", "تلوين"),
    "musique": ("chanson", "comptine", "song", "music", "أغاني", "أناشيد"),
    "espace": ("espace", "planète", "space", "planet", "فضاء", "كواكب"),
}


def _infer_category_language(title: str, channel_title: str) -> tuple[str, str]:
    """Repli uniquement quand une chaîne approuvée ne déclare ni catégorie
    ni langue. La déclaration explicite dans trusted_channels.json est
    recommandée et prioritaire."""
    haystack = f"{title} {channel_title}".casefold()
    language = "ar" if _ARABIC_RE.search(haystack) else "fr"
    for category, hints in _CATEGORY_HINTS.items():
        if any(hint in haystack for hint in hints):
            return category, language
    return "apprentissage", language


class CandidatePool:
    """Candidates découvertes, dédoublonnées par videoId avec fusion des
    catégories/langues/âges visés. Compte doublons et déjà-connues."""

    def __init__(self, known_ids):
        self.known_ids = set(known_ids)
        self.by_id: dict[str, dict] = {}
        self.raw = 0
        self.duplicates = 0
        self.already_known = 0
        # Redécouvertes de vidéos déjà au catalogue : catégories/langues
        # à fusionner dans la vidéo conservée.
        self.known_merges: dict[str, dict] = {}

    def add(self, candidate: dict, *, category: str, language: str,
            age: str | None = None, age_hint=None, trusted: bool = False,
            rank: int = 999) -> bool:
        """Retourne True si nouvelle candidate unique ajoutée."""
        self.raw += 1
        video_id = candidate["videoId"]
        if video_id in self.known_ids:
            self.already_known += 1
            merge = self.known_merges.setdefault(
                video_id, {"categories": [], "languages": []})
            if category not in merge["categories"]:
                merge["categories"].append(category)
            if language not in merge["languages"]:
                merge["languages"].append(language)
            return False
        existing = self.by_id.get(video_id)
        if existing is not None:
            self.duplicates += 1
            if category not in existing["categories"]:
                existing["categories"].append(category)
            if language not in existing["languages"]:
                existing["languages"].append(language)
            if age and age not in existing["ages"]:
                existing["ages"].append(age)
            existing["trusted"] = existing["trusted"] or trusted
            existing["rank"] = min(existing["rank"], rank)
            return False
        entry = dict(candidate)
        entry.update({
            "category": category, "language": language,
            "categories": [category], "languages": [language],
            "ages": [age] if age else [],
            "ageHint": list(age_hint or ()),
            "trusted": trusted, "rank": rank,
        })
        self.by_id[video_id] = entry
        return True

    def candidates(self) -> list[dict]:
        # Chaînes approuvées d'abord, puis priorité du plan de recherche.
        return sorted(self.by_id.values(),
                      key=lambda c: (0 if c["trusted"] else 1, c["rank"],
                                     c["videoId"]))


def discover_trusted(client: YouTubeClient, trusted_channels,
                     config: GeneratorConfig, pool: CandidatePool) -> dict:
    """Playlists uploads des chaînes approuvées (channelId requis).
    Retourne {partial, quota, warnings, candidates_new}."""
    result = {"partial": False, "quota": False, "warnings": [], "new": 0,
              "channels": 0}
    entries = [e for e in trusted_channels or ()
               if isinstance(e, dict) and str(e.get("channelId") or "").strip()]
    if not entries or config.trusted_pages_per_channel == 0:
        return result
    by_channel_id = {str(e["channelId"]).strip(): e for e in entries}
    try:
        uploads = client.channels_uploads(list(by_channel_id))
    except BudgetExhausted:
        result.update(partial=True, warnings=["unit_budget_reached_trusted"])
        return result
    except YouTubeError as exc:
        if exc.code in ("youtube_api_key_invalid", "youtube_forbidden"):
            raise
        result.update(partial=True, quota=exc.code == "youtube_quota_exceeded",
                      warnings=[f"trusted_discovery_{exc.code}"])
        return result
    result["channels"] = len(uploads)
    for channel_id, info in uploads.items():
        entry = by_channel_id.get(channel_id, {})
        declared_category = entry.get("category") if entry.get("category") in CATEGORIES else None
        declared_language = entry.get("language") if entry.get("language") in LANGUAGES else None
        age_hint = [a for a in (entry.get("ageBrackets") or ()) if a in AGE_BRACKETS]
        page_token = None
        for _page in range(config.trusted_pages_per_channel):
            try:
                candidates, page_token = client.playlist_items_page(
                    info["uploadsPlaylistId"], config.max_results_per_page,
                    page_token)
            except BudgetExhausted:
                result.update(partial=True)
                result["warnings"].append("unit_budget_reached_trusted")
                return result
            except YouTubeError as exc:
                if exc.code in ("youtube_api_key_invalid", "youtube_forbidden"):
                    raise
                result.update(partial=True,
                              quota=exc.code == "youtube_quota_exceeded")
                result["warnings"].append(f"trusted_discovery_{exc.code}")
                return result
            for candidate in candidates:
                category, language = declared_category, declared_language
                if category is None or language is None:
                    inferred_category, inferred_language = _infer_category_language(
                        candidate["title"], candidate["channelTitle"])
                    category = category or inferred_category
                    language = language or inferred_language
                if pool.add(candidate, category=category, language=language,
                            age_hint=age_hint, trusted=True, rank=-1):
                    result["new"] += 1
            if not page_token:
                break
    return result


def discover_search(client: YouTubeClient, plan: list[SearchCombo],
                    config: GeneratorConfig, pool: CandidatePool) -> dict:
    """Première page de chaque combinaison par ordre de priorité (dans le
    budget), puis pages suivantes pour les combinaisons au meilleur
    rendement en nouvelles uniques, jusqu'au budget ou PAGES_PER_QUERY.
    Quota/budget atteint : arrêt propre, partial=True si le plan n'a pas
    pu être couvert comme prévu à cause du quota (le budget pleinement
    utilisé par conception n'est pas une anomalie)."""
    result = {"partial": False, "quota": False, "warnings": [],
              "combos_covered": 0, "pages": 0, "new": 0}
    pagination: list[dict] = []  # combos éligibles à une page suivante

    def run_page(combo: SearchCombo, page_token):
        candidates, next_token = client.search_page(
            category=combo.category, language=combo.language,
            max_results=config.max_results_per_page, query=combo.query,
            page_token=page_token, order=combo.order,
            published_after=combo.published_after)
        result["pages"] += 1
        new_unique = 0
        for candidate in candidates:
            if pool.add(candidate, category=combo.category,
                        language=combo.language, age=combo.age,
                        rank=combo.rank):
                new_unique += 1
        result["new"] += new_unique
        return next_token, new_unique

    # Première passe : une page par combinaison, priorité décroissante.
    for combo in plan:
        if client.search_remaining <= 0:
            break
        try:
            next_token, new_unique = run_page(combo, None)
        except BudgetExhausted:
            break
        except YouTubeError as exc:
            if exc.code in ("youtube_api_key_invalid", "youtube_forbidden"):
                raise
            if exc.code == "youtube_quota_exceeded":
                result.update(partial=True, quota=True)
                result["warnings"].append("search_quota_exceeded")
                return result
            result["partial"] = True
            result["warnings"].append(f"search_{exc.code}")
            continue
        result["combos_covered"] += 1
        if next_token and config.pages_per_query > 1:
            pagination.append({"combo": combo, "token": next_token,
                               "pages_done": 1, "last_yield": new_unique})

    # Pagination : meilleur déficit puis meilleur rendement d'abord ;
    # arrêt d'une requête si rendement faible.
    while client.search_remaining > 0:
        eligible = [p for p in pagination
                    if p["token"] and p["pages_done"] < config.pages_per_query
                    and p["last_yield"] >= config.min_new_unique_per_page]
        if not eligible:
            break
        # Équilibre : toutes les combinaisons prioritaires reçoivent leur
        # page 2 avant qu'une combinaison reçoive sa page 3.
        eligible.sort(key=lambda p: (p["pages_done"], -p["combo"].deficit,
                                     -p["last_yield"], p["combo"].rank))
        chosen = eligible[0]
        try:
            next_token, new_unique = run_page(chosen["combo"], chosen["token"])
        except BudgetExhausted:
            break
        except YouTubeError as exc:
            if exc.code in ("youtube_api_key_invalid", "youtube_forbidden"):
                raise
            if exc.code == "youtube_quota_exceeded":
                result.update(partial=True, quota=True)
                result["warnings"].append("search_quota_exceeded")
            else:
                result["partial"] = True
                result["warnings"].append(f"search_{exc.code}")
            break
        chosen["token"] = next_token
        chosen["pages_done"] += 1
        chosen["last_yield"] = new_unique
    return result


def validate_new(client: YouTubeClient, candidates, trusted_channels,
                 blocked_channels) -> dict:
    """Valide les candidates (chaînes approuvées d'abord). Le nombre
    validé est borné par le budget d'unités restant (50 vidéos/unité).
    Quota/erreur en cours : publication partielle des déjà-validées."""
    result = {"videos": [], "excluded": 0, "partial": False, "quota": False,
              "warnings": [], "not_validated": 0}
    max_validatable = client.units_remaining * 50
    if len(candidates) > max_validatable:
        result["not_validated"] = len(candidates) - max_validatable
        result["partial"] = True
        result["warnings"].append("unit_budget_limits_new_validation")
        candidates = candidates[:max_validatable]
    for start in range(0, len(candidates), 50):
        chunk = candidates[start:start + 50]
        try:
            details = client.videos_details_chunk([c["videoId"] for c in chunk])
        except BudgetExhausted:
            result["partial"] = True
            result["warnings"].append("unit_budget_reached_new_validation")
            result["not_validated"] += len(candidates) - start
            break
        except YouTubeError as exc:
            if exc.code in ("youtube_api_key_invalid", "youtube_forbidden"):
                raise
            result["partial"] = True
            result["quota"] = exc.code == "youtube_quota_exceeded"
            result["warnings"].append(f"new_validation_{exc.code}")
            result["not_validated"] += len(candidates) - start
            break
        for candidate in chunk:
            detail = details.get(candidate["videoId"])
            if detail is None:
                result["excluded"] += 1
                continue
            video, _result = _build_video(
                video_id=candidate["videoId"], detail=detail, fallback=candidate,
                category=candidate["category"], language=candidate["language"],
                categories=candidate.get("categories"),
                languages=candidate.get("languages"),
                previous_age_brackets=None,
                trusted_channels=trusted_channels,
                blocked_channels=blocked_channels,
                age_hint=candidate.get("ageHint"),
            )
            if video is None:
                result["excluded"] += 1
            else:
                result["videos"].append(video)
    return result


# ---------------------------------------------------------------------------
# Élagage au plafond et garde anti-régression
# ---------------------------------------------------------------------------

def _freshness_timestamp(video: dict, first_seen: dict) -> float:
    for value in (video.get("publishedAt"), first_seen.get(video["videoId"])):
        if isinstance(value, str) and value:
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.timestamp()
            except ValueError:
                continue
    return 0.0


def prune_to_target(videos, target_size: int, trusted_channels,
                    first_seen: dict) -> tuple[list[dict], int]:
    """Élagage glouton jusqu'au plafond. Retire d'abord : review avant
    auto, non-approuvées avant approuvées, cases sur-représentées
    (catégorie/langue/âge) avant cases déficitaires, anciennes avant
    récentes. Retourne (conservées, nombre élaguées)."""
    kept = list(videos)
    pruned = 0
    if len(kept) <= target_size:
        return kept, 0
    static = {
        v["videoId"]: (
            1 if v["classification"] == "auto" else 0,
            1 if channel_matches(v["channelId"], v["channelTitle"],
                                 trusted_channels) else 0,
            _freshness_timestamp(v, first_seen),
        )
        for v in kept
    }
    dist = distribution(kept)
    cat_counts, lang_counts, age_counts = (
        dist["categories"], dist["languages"], dist["ageBrackets"])
    while len(kept) > target_size:
        total = max(1, len(kept))

        def keep_priority(video):
            is_auto, is_trusted, freshness = static[video["videoId"]]
            overrep = (
                cat_counts.get(video["category"], 0) / (total / len(CATEGORIES))
                + lang_counts.get(video["language"], 0) / (total / len(LANGUAGES))
                + sum(age_counts.get(a, 0) / total
                      for a in video.get("ageBrackets") or ())
            )
            return (is_auto, is_trusted, -overrep, freshness, video["videoId"])

        worst = min(kept, key=keep_priority)
        kept.remove(worst)
        if worst["category"] in cat_counts:
            cat_counts[worst["category"]] -= 1
        if worst["language"] in lang_counts:
            lang_counts[worst["language"]] -= 1
        for age in worst.get("ageBrackets") or ():
            if age in age_counts:
                age_counts[age] -= 1
        pruned += 1
    return kept, pruned


def anti_regression_ok(previous_total: int, final_total: int,
                       removed_validated: int, pruned: int,
                       max_regression_ratio: float) -> bool:
    """Refuse une chute inexpliquée : le catalogue final ne peut pas être
    inférieur au précédent au-delà du seuil, sauf suppressions validées
    (vidéos réellement supprimées/exclues lors de la validation) et
    élagage au plafond. Un résultat vide ne remplace jamais un catalogue
    non vide."""
    if previous_total <= 0:
        return final_total > 0 or previous_total == 0
    if final_total == 0:
        return False
    unexplained = previous_total - removed_validated - pruned - final_total
    if unexplained <= 0:
        return True
    return final_total >= previous_total * (1.0 - max_regression_ratio)


# ---------------------------------------------------------------------------
# Génération complète
# ---------------------------------------------------------------------------

def generate_catalog(
    *,
    api_key: str,
    transport=None,
    trusted_channels=(),
    blocked_channels=(),
    config: GeneratorConfig | None = None,
    previous_videos=(),
    previous_state: dict | None = None,
    previous_warnings=(),
    max_results: int | None = None,
    now: datetime | None = None,
) -> tuple[dict, dict, dict]:
    """Génère catalogue + statistiques + nouvel état, en mémoire.
    Lève YouTubeError si la validation du catalogue existant échoue, si la
    clé est invalide, ou si la garde anti-régression refuse le résultat :
    dans ces cas l'appelant n'écrit rien et l'ancien catalogue reste.
    Quota/budget atteint pendant la découverte : retour normal avec
    stats["partial"]=True et publication de la fusion valide."""
    config = config or GeneratorConfig()
    if max_results is not None:  # compatibilité ancien paramètre
        config.max_results_per_page = max(1, min(50, int(max_results)))
    now = now or utc_now()
    generated_at = iso_utc(now)
    state_in = merge_previous_states([previous_state] if previous_state else [])
    first_seen_in = state_in["firstSeen"]
    rotation_index = state_in["rotationIndex"]
    warnings: list[str] = list(config.warnings) + list(previous_warnings)

    client = YouTubeClient(api_key, transport=transport,
                           search_budget=config.search_budget,
                           unit_budget=config.unit_budget)
    if not client.configured:
        raise YouTubeError(
            "youtube_not_configured",
            "YOUTUBE_API_KEY est absente ou vide ; génération impossible, "
            "le catalogue existant reste en place.",
        )

    previous = sanitize_previous_videos(list(previous_videos))
    previous_total = len(previous)

    # Budget d'unités : la validation de l'existant est réservée en premier.
    # Si le budget configuré ne permet même pas de valider le catalogue
    # conservé, on échoue visiblement plutôt que publier un catalogue
    # dégradé/non actualisé.
    validation_units_needed = (previous_total + 49) // 50
    if validation_units_needed > config.unit_budget:
        raise YouTubeError(
            "unit_budget_too_low_for_validation",
            f"UNIT_BUDGET_PER_DAY={config.unit_budget} ne permet pas de "
            f"valider les {previous_total} vidéos conservées "
            f"({validation_units_needed} unités nécessaires). "
            "Aucun catalogue écrit ; augmentez le budget d'unités.",
        )

    # 1) Validation/actualisation complète de l'existant (échec = rien).
    try:
        validation = validate_existing(client, previous, trusted_channels,
                                       blocked_channels)
    except BudgetExhausted as exc:
        raise YouTubeError(
            "unit_budget_too_low_for_validation",
            "Budget d'unités épuisé pendant la validation du catalogue "
            "existant. Aucun catalogue écrit.",
        ) from exc
    retained = validation["retained"]
    removed_validated = validation["removed"]

    # 2) Découverte : chaînes approuvées, puis recherches paginées.
    pool = CandidatePool([v["videoId"] for v in retained])
    partial = False
    quota_exceeded = False

    trusted_result = discover_trusted(client, trusted_channels, config, pool)
    partial = partial or trusted_result["partial"]
    quota_exceeded = quota_exceeded or trusted_result["quota"]
    warnings.extend(trusted_result["warnings"])

    plan = build_plan(retained, config.target_size, rotation_index, now)
    if quota_exceeded:
        # Quota d'unités épuisé : valider de nouvelles candidates serait
        # impossible ; ne pas gaspiller le bucket de recherches.
        search_result = {"partial": True, "quota": True, "warnings": [],
                         "combos_covered": 0, "pages": 0, "new": 0}
        warnings.append("search_skipped_unit_quota")
    else:
        search_result = discover_search(client, plan, config, pool)
    partial = partial or search_result["partial"]
    quota_exceeded = quota_exceeded or search_result["quota"]
    warnings.extend(search_result["warnings"])

    # Fusion des catégories/langues des vidéos conservées redécouvertes
    # sous une autre catégorie/langue pendant la découverte.
    for video in retained:
        merge = pool.known_merges.get(video["videoId"])
        if merge:
            video["categories"] = _valid_categories(
                video["categories"] + merge["categories"], video["category"])
            video["languages"] = _valid_languages(
                video["languages"] + merge["languages"], video["language"])

    # 3) Validation des nouveautés (partielle possible, jamais bloquante).
    new_result = validate_new(client, pool.candidates(), trusted_channels,
                              blocked_channels)
    partial = partial or new_result["partial"]
    quota_exceeded = quota_exceeded or new_result["quota"]
    warnings.extend(new_result["warnings"])
    new_videos = new_result["videos"]

    # 4) Fusion + élagage au plafond.
    today = now.date().isoformat()
    first_seen = {}
    for video in retained:
        first_seen[video["videoId"]] = first_seen_in.get(video["videoId"], today)
    for video in new_videos:
        first_seen[video["videoId"]] = today
    merged = retained + new_videos
    # Dédoublonnage strict final (par construction déjà unique).
    merged = dedupe_by_video_id(merged, lambda v: v["videoId"])
    kept, pruned = prune_to_target(merged, config.target_size,
                                   trusted_channels, first_seen)
    kept_ids = {v["videoId"] for v in kept}
    first_seen = {vid: day for vid, day in first_seen.items() if vid in kept_ids}
    new_kept = sum(1 for v in new_videos if v["videoId"] in kept_ids)

    # Tri stable et lisible : auto d'abord, puis catégorie/langue/titre.
    kept.sort(key=lambda v: (0 if v["classification"] == "auto" else 1,
                             v["category"], v["language"],
                             v["title"].casefold(), v["videoId"]))

    # 5) Garde anti-régression / anti-vide.
    if not anti_regression_ok(previous_total, len(kept), removed_validated,
                              pruned, config.max_regression_ratio):
        raise YouTubeError(
            "anti_regression_refused",
            f"Résultat refusé par la garde anti-régression : "
            f"{previous_total} vidéos précédentes -> {len(kept)} "
            f"(suppressions validées : {removed_validated}, élagage : "
            f"{pruned}). Aucun catalogue écrit ; l'ancien reste en place.",
        )
    if len(kept) == 0:
        raise YouTubeError(
            "empty_catalog_refused",
            "La génération n'a retenu aucune vidéo. Aucun catalogue écrit ; "
            "l'ancien fichier, s'il existe, reste intact.",
        )

    auto = sum(1 for v in kept if v["classification"] == "auto")
    review = len(kept) - auto
    combos_covered = search_result["combos_covered"]
    if combos_covered >= 63:
        next_rotation = (rotation_index + 7) % 63
    elif combos_covered > 0:
        next_rotation = (rotation_index + combos_covered) % 63
    else:
        next_rotation = rotation_index

    stats = {
        "previousTotal": previous_total,
        "total": len(kept),
        "auto": auto,
        "review": review,
        "targetCatalogSize": config.target_size,
        "progressPercent": round(100.0 * len(kept) / config.target_size, 1),
        "newVideos": new_kept,
        "newCandidatesValidated": len(new_videos),
        "removedVideos": removed_validated,
        "reclassified": validation["reclassified"],
        "prunedVideos": pruned,
        "duplicatesDiscarded": pool.duplicates,
        "alreadyInCatalog": pool.already_known,
        "rawCandidates": pool.raw,
        "excluded": new_result["excluded"],
        "candidatesNotValidated": new_result["not_validated"],
        "trustedChannelsUsed": trusted_result["channels"],
        "trustedCandidates": trusted_result["new"],
        "searches": client.search_calls,
        "searchPages": client.search_calls,
        "searchBudget": config.search_budget,
        "combosCovered": combos_covered,
        "combosTotal": 63,
        "unitsUsedEstimate": client.unit_calls,
        "unitBudget": config.unit_budget,
        "validatedExisting": previous_total,
        "partial": partial,
        "quotaExceeded": quota_exceeded,
        "warnings": sorted(set(warnings)),
        "rotationIndex": rotation_index,
        "nextRotationIndex": next_rotation,
        "distribution": distribution(kept),
    }
    meta = {
        "generatorVersion": GENERATOR_VERSION,
        "targetCatalogSize": stats["targetCatalogSize"],
        "progressPercent": stats["progressPercent"],
        "partial": partial,
        "quotaExceeded": quota_exceeded,
        "warnings": stats["warnings"],
        "previousTotal": previous_total,
        "newVideos": new_kept,
        "removedVideos": removed_validated,
        "replacedVideos": min(removed_validated, new_kept),
        "prunedVideos": pruned,
        "duplicatesDiscarded": pool.duplicates,
        "alreadyInCatalog": pool.already_known,
        "excluded": new_result["excluded"],
        "searchesUsed": client.search_calls,
        "searchBudget": config.search_budget,
        "combosCovered": combos_covered,
        "combosTotal": 63,
        "unitsUsedEstimate": client.unit_calls,
        "unitBudget": config.unit_budget,
        "validatedExisting": previous_total,
        "metadataRefreshedAt": generated_at,
        "rotationIndex": next_rotation,
        "distribution": stats["distribution"],
    }
    catalog = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": generated_at,
        "generated_at": generated_at,
        "lastRefreshAt": generated_at,
        "stale": False,
        "counts": {"total": len(kept), "auto": auto, "review": review},
        "meta": meta,
        "videos": kept,
    }
    cumulative_in = state_in["cumulative"] if isinstance(state_in["cumulative"], dict) else {}

    def _cum(name, added):
        try:
            return int(cumulative_in.get(name) or 0) + int(added)
        except (TypeError, ValueError):
            return int(added)

    state = {
        "schemaVersion": 1,
        "generatorVersion": GENERATOR_VERSION,
        "updatedAt": generated_at,
        "rotationIndex": next_rotation,
        "runCount": state_in["runCount"] + 1,
        "cumulative": {
            "searches": _cum("searches", client.search_calls),
            "unitsEstimate": _cum("unitsEstimate", client.unit_calls),
            "newVideos": _cum("newVideos", new_kept),
            "removedVideos": _cum("removedVideos", removed_validated),
        },
        "lastRun": {
            "at": generated_at,
            "previousTotal": previous_total,
            "total": len(kept),
            "auto": auto,
            "review": review,
            "newVideos": new_kept,
            "removedVideos": removed_validated,
            "searches": client.search_calls,
            "unitsEstimate": client.unit_calls,
            "partial": partial,
            "quotaExceeded": quota_exceeded,
        },
        "firstSeen": first_seen,
    }
    return catalog, stats, state


def empty_catalog(now: datetime | None = None) -> dict:
    generated_at = iso_utc(now or utc_now())
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": generated_at,
        "generated_at": generated_at,
        "lastRefreshAt": None,
        "stale": True,
        "counts": {"total": 0, "auto": 0, "review": 0},
        "meta": {"generatorVersion": GENERATOR_VERSION,
                 "targetCatalogSize": DEFAULT_TARGET_SIZE,
                 "progressPercent": 0.0, "partial": False,
                 "quotaExceeded": False, "warnings": []},
        "videos": [],
    }


def existing_video_count(path: Path) -> int:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        videos = data.get("videos") if isinstance(data, dict) else None
        return len(videos) if isinstance(videos, list) else 0
    except (OSError, ValueError):
        return 0


def atomic_write_json(path: Path, payload: dict) -> None:
    """Écriture atomique compacte : fichier temporaire puis remplacement."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def build_step_summary(catalog: dict, stats: dict) -> str:
    """Résumé Markdown pour GITHUB_STEP_SUMMARY (visible dans Actions)."""
    dist = stats["distribution"]
    lines = [
        "## Kids Shorts — catalogue V07",
        "",
        f"- **Vidéos uniques : {stats['total']} / {stats['targetCatalogSize']}** "
        f"({stats['progressPercent']} % de l'objectif)",
        f"- Auto : {stats['auto']} · À vérifier (review) : {stats['review']}",
        f"- Précédent : {stats['previousTotal']} · nouvelles : "
        f"+{stats['newVideos']} · supprimées/indisponibles retirées : "
        f"-{stats['removedVideos']} · élaguées au plafond : "
        f"-{stats['prunedVideos']}",
        f"- Doublons écartés : {stats['duplicatesDiscarded']} · déjà au "
        f"catalogue : {stats['alreadyInCatalog']} · exclues : "
        f"{stats['excluded']}",
        f"- Recherches search.list : {stats['searches']} / budget "
        f"{stats['searchBudget']} (plafond officiel 100/jour) · "
        f"combinaisons couvertes : {stats['combosCovered']}/63",
        f"- Unités estimées (videos/channels/playlistItems) : "
        f"{stats['unitsUsedEstimate']} / budget {stats['unitBudget']} "
        f"(quota officiel 10 000/jour)",
        f"- Validation existant : {stats['validatedExisting']} vidéos "
        f"revérifiées · reclassées : {stats['reclassified']}",
        f"- Chaînes approuvées utilisées : {stats['trustedChannelsUsed']} · "
        f"candidates issues des chaînes approuvées : "
        f"{stats['trustedCandidates']}",
        "",
        "| Catégorie | Vidéos |",
        "|---|---:|",
    ]
    for category in CATEGORIES:
        lines.append(f"| {category} | {dist['categories'][category]} |")
    lines += [
        "",
        f"Langues (primaire) : fr {dist['languages']['fr']} · "
        f"en {dist['languages']['en']} · ar {dist['languages']['ar']}",
        f"Tranches d'âge (appartenance, une vidéo peut compter plusieurs "
        f"fois) : 2-4 ans {dist['ageBrackets']['2-4']} · 5-7 ans "
        f"{dist['ageBrackets']['5-7']} · 8-12 ans {dist['ageBrackets']['8-12']}",
        "",
    ]
    if stats["quotaExceeded"]:
        lines.append(
            "> ⚠️ **Quota YouTube atteint pendant la découverte** : le "
            "catalogue publié est la fusion valide (anciens validés + "
            "nouveautés obtenues). La rotation reprendra à la prochaine "
            "exécution (quota réinitialisé à minuit, heure du Pacifique).")
    elif stats["partial"]:
        lines.append(
            "> ⚠️ **Exécution partielle** : une partie de la découverte "
            "n'a pas pu être terminée ; le catalogue publié reste valide "
            "(anciens validés + nouveautés validées).")
    else:
        lines.append("> ✅ Exécution complète, sans quota atteint.")
    if stats["warnings"]:
        lines.append("")
        lines.append("Avertissements : " + ", ".join(
            f"`{w}`" for w in stats["warnings"]))
    lines.append("")
    return "\n".join(lines)


def main(argv=None, env=None, transport=None, fetch_transport=None) -> int:
    parser = argparse.ArgumentParser(
        description="Génère docs/catalog.json + docs/state.json (Kids "
                    "Shorts V07) via YouTube Data API v3.")
    parser.add_argument("--output", default="docs/catalog.json",
                        help="Catalogue à écrire (défaut : docs/catalog.json)")
    parser.add_argument("--state-output", default="docs/state.json",
                        help="État de rotation à écrire (défaut : docs/state.json)")
    parser.add_argument("--config-dir", default="config",
                        help="Dossier des listes de chaînes (défaut : config)")
    parser.add_argument("--max-results", type=int, default=None,
                        help="Résultats par page, 1 à 50 (défaut : "
                             "MAX_RESULTS_PER_PAGE ou 50)")
    args = parser.parse_args(argv)
    environ = os.environ if env is None else env
    output = Path(args.output)
    state_output = Path(args.state_output)

    api_key = (environ.get("YOUTUBE_API_KEY") or "").strip()
    if not api_key:
        print(
            "ERREUR [youtube_not_configured] : le secret YOUTUBE_API_KEY est "
            "absent ou vide. Aucun catalogue écrit ; l'ancien fichier, s'il "
            "existe, reste intact.",
            file=sys.stderr,
        )
        return 2
    try:
        config = config_from_env(environ)
    except ValueError as exc:
        print(f"ERREUR [config_invalid] : {exc} Aucun catalogue écrit.",
              file=sys.stderr)
        return 2

    # Catalogue précédent : fichier local (commité) + publié (Pages).
    catalog_sources, catalog_warnings, local_unreadable = load_previous_sources(
        output, config.previous_catalog_url, fetch=fetch_transport)
    previous_videos, previous_meta = merge_previous_catalogs(catalog_sources)
    state_sources, state_warnings, _ = load_previous_sources(
        state_output, config.previous_state_url, fetch=fetch_transport)
    previous_state = merge_previous_states(state_sources, previous_meta)

    # Échec de lecture de l'ancien catalogue sans aucune vidéo récupérée :
    # ne jamais écraser un catalogue valide inconnu par un plus petit.
    if local_unreadable and not previous_videos:
        print(
            "ERREUR [previous_catalog_unreadable] : le catalogue local "
            "existe mais est illisible et aucune vidéo n'a pu être "
            "récupérée depuis l'URL publiée. Aucun écrasement ; vérifiez "
            "docs/catalog.json dans le dépôt.",
            file=sys.stderr,
        )
        return 1

    trusted = load_channel_list(args.config_dir, "trusted_channels.json")
    blocked = load_channel_list(args.config_dir, "blocked_channels.json")
    started = time.monotonic()
    try:
        catalog, stats, state = generate_catalog(
            api_key=api_key,
            transport=transport,
            trusted_channels=trusted,
            blocked_channels=blocked,
            config=config,
            previous_videos=previous_videos,
            previous_state=previous_state,
            previous_warnings=catalog_warnings + state_warnings,
            max_results=args.max_results,
        )
    except YouTubeError as exc:
        print(f"ERREUR [{exc.code}] : {exc.message} "
              "Aucun catalogue écrit ; l'ancien fichier reste intact.",
              file=sys.stderr)
        return 1

    atomic_write_json(output, catalog)
    atomic_write_json(state_output, state)

    summary_path = (environ.get("GITHUB_STEP_SUMMARY") or "").strip()
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as handle:
                handle.write(build_step_summary(catalog, stats))
        except OSError:
            pass  # le résumé est un confort, jamais bloquant

    elapsed = time.monotonic() - started
    print(
        "Catalogue V07 généré : {total} vidéos uniques ({auto} auto, "
        "{review} à vérifier) sur objectif {targetCatalogSize} "
        "({progressPercent} %) — précédent {previousTotal}, "
        "+{newVideos} nouvelles, -{removedVideos} supprimées, "
        "{duplicatesDiscarded} doublons écartés, {searches} recherches "
        "(budget {searchBudget}), {unitsUsedEstimate} unités estimées "
        "(budget {unitBudget}), combinaisons {combosCovered}/63, "
        "partiel={partial}, quota={quotaExceeded}, en {elapsed:.1f} s "
        "-> {path} + {state_path}".format(
            path=output, state_path=state_output, elapsed=elapsed, **stats)
    )
    if stats["warnings"]:
        print("Avertissements : " + ", ".join(stats["warnings"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
