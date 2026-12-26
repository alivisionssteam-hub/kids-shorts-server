"""Client YouTube Data API v3 officiel (métadonnées uniquement).

- search.list : part=snippet, type=video, safeSearch=strict,
  videoEmbeddable=true, videoDuration=short, relevanceLanguage.
- videos.list : part=snippet,contentDetails,status, lots de 50.
- Clé envoyée uniquement en en-tête X-Goog-Api-Key, jamais dans l'URL,
  jamais journalisée, jamais renvoyée au client.
- Aucun scraping, aucun téléchargement de vidéo.
- Transport injectable pour les tests (aucun appel réel en test).
"""

from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://www.googleapis.com/youtube/v3"
# Modèle quota officiel vérifié le 2026-12-26
# (https://developers.google.com/youtube/data/determine_quota_cost) :
# search.list a un bucket séparé de 100 appels/jour, coût 1 appel par
# requête (chaque page compterait un appel : on ne pagine jamais) ;
# les autres endpoints partagent 10 000 unités/jour, videos.list = 1.
SEARCH_CALL_COST = 1  # appel search.list
VIDEOS_UNIT_COST = 1  # unité par appel videos.list
SEARCH_DAILY_LIMIT = 100
UNITS_DAILY_LIMIT = 10000
OUTBOUND_TIMEOUT_SECONDS = 15

# Termes de recherche adaptés enfants, par catégorie et langue (repris de V01,
# audience générique « pour enfants » : l'âge est classifié ensuite).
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
SEARCH_AUDIENCE = {
    "fr": "pour enfants",
    "en": "for kids",
    "ar": "للأطفال",
}


def build_search_query(category: str, language: str) -> str:
    topic = SEARCH_TOPICS[language][category]
    return f"{topic} {SEARCH_AUDIENCE[language]} #shorts"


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
    params = {
        "part": "snippet,contentDetails,status",
        "id": ",".join(video_ids[:50]),
    }
    return f"{API_BASE}/videos?{urllib.parse.urlencode(params)}"


_DURATION_RE = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$"
)


def parse_iso_duration_seconds(value) -> int | None:
    """Durée ISO 8601 YouTube (PT1M30S, PT45S, P1DT2H…) -> secondes."""
    if not value or not isinstance(value, str):
        return None
    match = _DURATION_RE.match(value.strip())
    if not match:
        return None
    days, hours, minutes, seconds = match.groups()
    if days is None and hours is None and minutes is None and seconds is None:
        return None
    total = (
        int(days or 0) * 86400
        + int(hours or 0) * 3600
        + int(minutes or 0) * 60
        + int(float(seconds or 0))
    )
    return total


class YouTubeError(Exception):
    """Erreur API traduite en code court, sans secret ni corps brut."""

    def __init__(self, code: str, message: str, http_status: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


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
            "Quota YouTube Data API dépassé pour aujourd'hui ; le dernier catalogue valide reste servi.",
            http_status=429,
        )
    if status in (400, 401) or "keyinvalid" in lowered or "apikey" in lowered:
        return YouTubeError(
            "youtube_api_key_invalid",
            "Clé YouTube Data API refusée par Google ; vérifiez la clé et ses restrictions.",
            http_status=502,
        )
    if status == 403:
        return YouTubeError(
            "youtube_forbidden",
            "Accès refusé par YouTube Data API ; vérifiez l'activation de l'API et les restrictions de la clé.",
            http_status=502,
        )
    return YouTubeError(
        "youtube_api_error",
        f"Erreur YouTube Data API (HTTP {status}).",
        http_status=502,
    )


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
            http_status=502,
        ) from exc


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
        headers = {
            "Accept": "application/json",
            "X-Goog-Api-Key": self._api_key,
        }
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
        """Détails par lots de 50. L'appelant gère le comptage quota par lot
        via le nombre de lots ; ici on expose chunk_count pour cela."""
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


def chunk_count(count: int, size: int = 50) -> int:
    return (count + size - 1) // size if count > 0 else 0


def _thumbnail_url(snippet: dict, video_id: str) -> str:
    thumbnails = snippet.get("thumbnails") or {}
    for key in ("high", "medium", "default"):
        entry = thumbnails.get(key) or {}
        url = entry.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
