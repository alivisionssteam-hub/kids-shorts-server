#!/usr/bin/env python3
"""Générateur du catalogue Kids Shorts pour GitHub Actions + GitHub Pages.

Python bibliothèque standard uniquement (aucune dépendance pip).
Métadonnées uniquement : aucun téléchargement de vidéo, aucun scraping.

Principe (repris du serveur Kids Shorts V02/V03, adapté en tâche unique) :
- 7 catégories × 3 langues (fr/en/ar) = 21 appels search.list
  (safeSearch=strict, videoEmbeddable=true, videoDuration=short,
  relevanceLanguage), sans pagination.
- Dédoublonnage par videoId (première occurrence conservée).
- videos.list par lots de 50 : durée, embeddable, madeForKids.
- Classification prudente : « auto » seulement si tout est confirmé
  (embeddable=true, durée connue <= 180 s, aucun signal inapproprié ni
  ambigu, et madeForKids=true OU chaîne de confiance) ; « review » au
  moindre doute (invisible pour l'enfant sans validation parentale dans
  l'app) ; exclues : non intégrable/inconnu, chaîne bloquée, signal
  inapproprié évident. Les exclues ne sont jamais écrites.
- Écriture atomique de docs/catalog.json UNIQUEMENT en cas de succès
  complet. En cas d'échec (clé absente/invalide, quota, réseau), le
  fichier existant reste intact et le processus sort avec un code non nul :
  le workflow GitHub échoue visiblement, sans commit ni déploiement.
- Garde anti-vide : un résultat à 0 vidéo ne remplace jamais un catalogue
  existant non vide.
- La clé YOUTUBE_API_KEY vient de l'environnement (secret GitHub Actions),
  part uniquement en en-tête X-Goog-Api-Key, n'apparaît jamais dans les
  messages ni dans le catalogue.

Quota (modèle officiel vérifié le 2026-12-26) : search.list = bucket
séparé de 100 appels/jour (21 utilisés ici), videos.list = 1 unité/appel
sur 10 000/jour (au plus 5 appels avec maxResults=10). Une génération par
jour est donc très confortable.

Transport injectable pour les tests : aucun appel réel en test.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
API_BASE = "https://www.googleapis.com/youtube/v3"
OUTBOUND_TIMEOUT_SECONDS = 15
DEFAULT_MAX_RESULTS = 10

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
# Classification prudente (reprise du serveur, app/classification.py)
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


def _contains_keyword(haystack: str, keyword: str) -> bool:
    """Mot entier pour l'alphabet latin (évite « sex » dans « Essex »),
    sous-chaîne pour l'arabe et les expressions."""
    if keyword.isascii() and " " not in keyword and "-" not in keyword:
        return re.search(rf"(?<!\w){re.escape(keyword)}(?!\w)", haystack) is not None
    return keyword in haystack


def _first_signal(haystack: str, keywords) -> str | None:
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
    « 2-4 » uniquement pour une vidéo « auto » avec signal tout-petits
    explicite, ou catégorie douce avec durée <= 120 s ; jamais en review."""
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
    """Déduplication par videoId, première occurrence conservée."""
    seen: set[str] = set()
    result = []
    for item in items:
        video_id = id_of(item)
        if video_id and video_id not in seen:
            seen.add(video_id)
            result.append(item)
    return result


# ---------------------------------------------------------------------------
# Client YouTube Data API v3 (repris du serveur, app/youtube.py)
# ---------------------------------------------------------------------------

SEARCH_TOPICS = {
    "fr": {
        "animaux": "animaux mignons",
        "dessins-animes": "dessin animé",
        "sciences": "sciences amusantes",
        "dessin": "apprendre à dessiner",
        "musique": "chansons",
        "espace": "espace planètes",
        "apprentissage": "apprendre couleurs chiffres lettres",
    },
    "en": {
        "animaux": "cute animals",
        "dessins-animes": "cartoon",
        "sciences": "fun science",
        "dessin": "learn to draw",
        "musique": "songs",
        "espace": "space planets",
        "apprentissage": "learn colors numbers letters",
    },
    "ar": {
        "animaux": "حيوانات لطيفة",
        "dessins-animes": "رسوم متحركة",
        "sciences": "علوم ممتعة",
        "dessin": "تعلم الرسم",
        "musique": "أغاني",
        "espace": "الفضاء والكواكب",
        "apprentissage": "تعلم الألوان والأرقام والحروف",
    },
}
SEARCH_AUDIENCE = {"fr": "pour enfants", "en": "for kids", "ar": "للأطفال"}


def build_search_query(category: str, language: str) -> str:
    return f"{SEARCH_TOPICS[language][category]} {SEARCH_AUDIENCE[language]} #shorts"


def build_search_url(category: str, language: str, max_results: int) -> str:
    params = {
        "part": "snippet",
        "type": "video",
        "safeSearch": "strict",
        "videoEmbeddable": "true",
        "videoDuration": "short",
        "relevanceLanguage": language,
        "maxResults": str(max(1, min(50, int(max_results)))),
        "q": build_search_query(category, language),
    }
    return f"{API_BASE}/search?{urllib.parse.urlencode(params)}"


def build_videos_url(video_ids: list[str]) -> str:
    params = {"part": "snippet,contentDetails,status", "id": ",".join(video_ids[:50])}
    return f"{API_BASE}/videos?{urllib.parse.urlencode(params)}"


_DURATION_RE = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$"
)


def parse_iso_duration_seconds(value) -> int | None:
    """Durée ISO 8601 YouTube (PT1M30S, PT45S…) -> secondes."""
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
    """Transport réel (urllib). Retourne (statut HTTP, dict JSON)."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(2_000_000)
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


def _thumbnail_url(snippet: dict, video_id: str) -> str:
    thumbnails = snippet.get("thumbnails") or {}
    for key in ("high", "medium", "default"):
        entry = thumbnails.get(key) or {}
        url = entry.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


class YouTubeClient:
    def __init__(self, api_key: str, transport=None, timeout: float = OUTBOUND_TIMEOUT_SECONDS):
        self._api_key = (api_key or "").strip()
        self._transport = transport or default_transport
        self._timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def _get(self, url: str) -> dict:
        # La clé part en en-tête uniquement ; l'URL ne la contient jamais.
        headers = {"Accept": "application/json", "X-Goog-Api-Key": self._api_key}
        status, payload = self._transport(url, headers, self._timeout)
        if status != 200:
            raise _error_from_response(status, payload if isinstance(payload, dict) else {})
        return payload if isinstance(payload, dict) else {}

    def search(self, category: str, language: str, max_results: int) -> list[dict]:
        payload = self._get(build_search_url(category, language, max_results))
        candidates = []
        for item in payload.get("items") or []:
            if not isinstance(item, dict):
                continue
            video_id = str((item.get("id") or {}).get("videoId") or "").strip()
            if not video_id:
                continue
            snippet = item.get("snippet") or {}
            candidates.append(
                {
                    "videoId": video_id,
                    "title": html.unescape(str(snippet.get("title") or "")),
                    "channelId": str(snippet.get("channelId") or ""),
                    "channelTitle": html.unescape(str(snippet.get("channelTitle") or "")),
                    "publishedAt": snippet.get("publishedAt"),
                    "thumbnailUrl": _thumbnail_url(snippet, video_id),
                    "category": category,
                    "language": language,
                }
            )
        return candidates

    def videos_details(self, video_ids: list[str]) -> dict[str, dict]:
        details: dict[str, dict] = {}
        for start in range(0, len(video_ids), 50):
            chunk = video_ids[start : start + 50]
            payload = self._get(build_videos_url(chunk))
            for item in payload.get("items") or []:
                if not isinstance(item, dict):
                    continue
                video_id = str(item.get("id") or "").strip()
                if not video_id:
                    continue
                snippet = item.get("snippet") or {}
                status = item.get("status") or {}
                content = item.get("contentDetails") or {}
                details[video_id] = {
                    "videoId": video_id,
                    "title": html.unescape(str(snippet.get("title") or "")),
                    "channelId": str(snippet.get("channelId") or ""),
                    "channelTitle": html.unescape(str(snippet.get("channelTitle") or "")),
                    "publishedAt": snippet.get("publishedAt"),
                    "thumbnailUrl": _thumbnail_url(snippet, video_id),
                    "durationSeconds": parse_iso_duration_seconds(content.get("duration")),
                    "embeddable": status.get("embeddable") if isinstance(status.get("embeddable"), bool) else None,
                    "madeForKids": status.get("madeForKids") if isinstance(status.get("madeForKids"), bool) else None,
                }
        return details


# ---------------------------------------------------------------------------
# Configuration des chaînes + génération du catalogue
# ---------------------------------------------------------------------------

def load_channel_list(config_dir: str | Path, filename: str) -> list:
    """Charge config/trusted_channels.json ou blocked_channels.json.
    Format : {"channels": [{"channelId": "UC…", "name": "Nom exact"}]}
    (channelId et/ou name). Fichier absent/illisible -> liste vide."""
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


def generate_catalog(
    *,
    api_key: str,
    transport=None,
    trusted_channels=(),
    blocked_channels=(),
    max_results: int = DEFAULT_MAX_RESULTS,
    now: datetime | None = None,
) -> tuple[dict, dict]:
    """Génère le catalogue complet en mémoire. Lève YouTubeError à la
    première erreur API (aucun catalogue partiel). Retourne
    (catalogue, statistiques). N'écrit rien sur disque."""
    client = YouTubeClient(api_key, transport=transport)
    if not client.configured:
        raise YouTubeError(
            "youtube_not_configured",
            "YOUTUBE_API_KEY est absente ou vide ; génération impossible, "
            "le catalogue existant reste en place.",
        )

    candidates: list[dict] = []
    searches = 0
    for category in CATEGORIES:
        for language in LANGUAGES:
            searches += 1
            candidates.extend(client.search(category, language, max_results))

    unique = dedupe_by_video_id(candidates, lambda item: item["videoId"])
    duplicates = len(candidates) - len(unique)
    details = client.videos_details([item["videoId"] for item in unique]) if unique else {}

    videos: list[dict] = []
    auto = review = excluded = 0
    for candidate in unique:
        detail = details.get(candidate["videoId"])
        if detail is None:
            excluded += 1  # absente de videos.list : embeddable inconnu
            continue
        title = detail["title"] or candidate["title"]
        channel_title = detail["channelTitle"] or candidate["channelTitle"]
        channel_id = detail["channelId"] or candidate["channelId"]
        result = classify(
            title=title,
            channel_title=channel_title,
            channel_id=channel_id,
            duration_seconds=detail["durationSeconds"],
            embeddable=detail["embeddable"],
            made_for_kids=detail["madeForKids"],
            trusted_channels=trusted_channels,
            blocked_channels=blocked_channels,
        )
        if result.decision == "exclude":
            excluded += 1
            continue
        if result.decision == "auto":
            auto += 1
        else:
            review += 1
        videos.append(
            {
                "videoId": candidate["videoId"],
                "title": title,
                "channelId": channel_id,
                "channelTitle": channel_title,
                "category": candidate["category"],
                "language": candidate["language"],
                "ageBrackets": age_brackets(
                    title=title,
                    channel_title=channel_title,
                    category=candidate["category"],
                    duration_seconds=detail["durationSeconds"],
                    classification=result.decision,
                ),
                "durationSeconds": detail["durationSeconds"],
                "madeForKids": detail["madeForKids"],
                "embeddable": True,
                "thumbnailUrl": detail["thumbnailUrl"] or candidate["thumbnailUrl"],
                "publishedAt": detail["publishedAt"] or candidate["publishedAt"],
                "classification": result.decision,
                "reason": result.reason,
            }
        )

    generated_at = iso_utc(now or utc_now())
    catalog = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": generated_at,
        "generated_at": generated_at,
        "lastRefreshAt": generated_at,
        "stale": False,
        "counts": {"total": len(videos), "auto": auto, "review": review},
        "videos": videos,
    }
    stats = {
        "searches": searches,
        "searched": len(candidates),
        "duplicates": duplicates,
        "excluded": excluded,
        "total": len(videos),
        "auto": auto,
        "review": review,
    }
    return catalog, stats


def empty_catalog(now: datetime | None = None) -> dict:
    """Catalogue initial vide mais valide (stale=true)."""
    generated_at = iso_utc(now or utc_now())
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": generated_at,
        "generated_at": generated_at,
        "lastRefreshAt": None,
        "stale": True,
        "counts": {"total": 0, "auto": 0, "review": 0},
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
    """Écriture atomique : fichier temporaire puis remplacement."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def main(argv=None, env=None, transport=None) -> int:
    parser = argparse.ArgumentParser(
        description="Génère docs/catalog.json (Kids Shorts) via YouTube Data API v3."
    )
    parser.add_argument("--output", default="docs/catalog.json",
                        help="Chemin du catalogue à écrire (défaut : docs/catalog.json)")
    parser.add_argument("--config-dir", default="config",
                        help="Dossier des listes de chaînes (défaut : config)")
    parser.add_argument("--max-results", type=int, default=DEFAULT_MAX_RESULTS,
                        help="Résultats par recherche, 1 à 50 (défaut : 10)")
    args = parser.parse_args(argv)
    environ = os.environ if env is None else env
    output = Path(args.output)

    api_key = (environ.get("YOUTUBE_API_KEY") or "").strip()
    if not api_key:
        print(
            "ERREUR [youtube_not_configured] : le secret YOUTUBE_API_KEY est "
            "absent ou vide. Aucun catalogue écrit ; l'ancien fichier, s'il "
            "existe, reste intact.",
            file=sys.stderr,
        )
        return 2

    trusted = load_channel_list(args.config_dir, "trusted_channels.json")
    blocked = load_channel_list(args.config_dir, "blocked_channels.json")
    try:
        catalog, stats = generate_catalog(
            api_key=api_key,
            transport=transport,
            trusted_channels=trusted,
            blocked_channels=blocked,
            max_results=max(1, min(50, args.max_results)),
        )
    except YouTubeError as exc:
        print(f"ERREUR [{exc.code}] : {exc.message} "
              "Aucun catalogue écrit ; l'ancien fichier reste intact.",
              file=sys.stderr)
        return 1

    # Garde anti-vide : ne jamais écraser un catalogue non vide par du vide.
    if stats["total"] == 0 and existing_video_count(output) > 0:
        print(
            "ERREUR [empty_catalog_refused] : la génération n'a retenu aucune "
            "vidéo alors qu'un catalogue non vide existe. Ancien catalogue "
            "conservé, rien n'a été écrit.",
            file=sys.stderr,
        )
        return 1

    atomic_write_json(output, catalog)
    print(
        "Catalogue généré : {total} vidéos ({auto} auto, {review} review, "
        "{excluded} exclues, {duplicates} doublons écartés) via {searches} "
        "recherches -> {path}".format(path=output, **stats)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
