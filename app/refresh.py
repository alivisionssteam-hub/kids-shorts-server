"""Actualisation du catalogue : plan quota, classification, conservation.

Plan par défaut : 7 catégories × 3 langues = 21 appels search.list
(sans pagination) puis videos.list par lots de 50 sur les candidates
dédupliquées (au plus 210 candidates avec maxResults=10, donc au plus
5 appels). Modèle quota officiel vérifié le 2026-12-26
(https://developers.google.com/youtube/data/determine_quota_cost) :
bucket search séparé de 100 appels/jour, 10 000 unités/jour pour les
autres endpoints (videos.list = 1 unité/appel), reset à minuit heure
du Pacifique. Une actualisation consomme donc 21/100 appels search et
au plus 5 unités : très confortable. Budget DUR serveur par défaut : 42 appels search/jour
Pacifique et par vie de processus (2 actualisations complètes, auto +
admin inclus), plafond automatique 42 également borné par le budget dur.

Actualisation à la demande (mécanisme principal sur Render gratuit,
où le processus dort après 15 min et perd catalogue + compteur) :
- GET /api/v1/catalog avec catalogue vide/jamais actualisé (parcours
  normal après un réveil) ou périmé déclenche une actualisation en
  arrière-plan SINGLE-FLIGHT et répond immédiatement (refreshing=true).
- Renouvellement d'un catalogue non vide périmé : cooldown minimal
  (défaut 6 h depuis la dernière tentative, succès ou échec) ET fenêtre
  temporelle déterministe de 6 h UTC (00/06/12/18 h) : au plus une
  tentative automatique par fenêtre, quelle que soit l'heure de réveil.
- Une actualisation automatique ne démarre que si le budget restant
  couvre les 21 recherches entières (pas d'actualisation partielle).
- L'admin contourne cooldown et fenêtre, jamais le budget dur ni l'auth.
- Erreur quota/clé : dernier catalogue servi en stale, lastError sans
  secret, cooldown après échec, aucun retry en boucle.
- Risque résiduel honnête : le compteur mémoire est perdu à chaque
  veille ; des réveils répétés espacés de plus de 15 min le même jour
  Pacifique peuvent donc consommer plus que 42 recherches (borne
  théorique : une actualisation de 21 par réveil suivi d'une demande de
  catalogue, jusqu'à épuisement des 100 gratuites). Conséquence réelle :
  quota YouTube épuisé jusqu'à minuit Pacifique, aucun coût financier,
  le cache local de l'app Android prend le relais. Aucune garantie plus
  forte n'est possible sans persistance.

Règles :
- Contrôle du budget AVANT chaque appel ; arrêt propre avant dépassement.
- Comptage persistant avant l'appel (jour UTC).
- Aucun retry en boucle : première erreur API = arrêt.
- En cas d'erreur/quota, le dernier catalogue valide reste servi
  (stale=true), aucun catalogue partiel ne le remplace.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from .classification import (
    CATEGORIES,
    LANGUAGES,
    age_brackets,
    classify,
    dedupe_by_video_id,
)
from .config import Config, load_channel_list
from .store import Store, parse_iso, quota_day, utc_now
from .youtube import (
    SEARCH_CALL_COST,
    VIDEOS_UNIT_COST,
    YouTubeClient,
    YouTubeError,
    chunk_count,
)


class RefreshError(Exception):
    def __init__(self, code: str, message: str, http_status: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


class CatalogService:
    def __init__(self, config: Config, store: Store, transport=None):
        self.config = config
        self.store = store
        self.client = YouTubeClient(config.youtube_api_key, transport=transport)
        self._refresh_lock = threading.Lock()
        self._decision_lock = threading.RLock()  # décision imbriquée (refreshing, compteur auto)
        self._refreshing = False
        self._last_attempt_at: datetime | None = None
        self._auto_search_by_day: dict[str, int] = {}

    @property
    def configured(self) -> bool:
        return self.client.configured

    @property
    def refreshing(self) -> bool:
        """True pendant une actualisation (auto ou admin), single-flight."""
        with self._decision_lock:
            return self._refreshing

    @property
    def planned_searches(self) -> int:
        return len(CATEGORIES) * len(LANGUAGES)  # 7 x 3 = 21

    def auto_search_calls_today(self, now: datetime | None = None) -> int:
        with self._decision_lock:
            return self._auto_search_by_day.get(quota_day(now), 0)

    def _next_refresh_at(self, now, success: bool = True):
        # Indicatif : catalogue périmé après catalog_stale_hours (succès)
        # ou fin du cooldown (échec) ; fenêtre 6 h et budget s'appliquent
        # en plus pour l'automatique.
        hours = (
            self.config.catalog_stale_hours
            if success
            else self.config.auto_refresh_cooldown_hours
        )
        return now + timedelta(hours=hours)

    def catalog_stale(self, catalog: dict, state: dict,
                      now: datetime | None = None) -> bool:
        moment = now or utc_now()
        last = parse_iso(catalog.get("lastRefreshAt")) or parse_iso(
            state.get("lastRefreshAt")
        )
        if last is None:
            return True
        if catalog.get("stale") or state.get("stale"):
            return True
        return moment - last > timedelta(hours=self.config.catalog_stale_hours)

    @staticmethod
    def _window_start(now: datetime) -> datetime:
        """Début de la fenêtre déterministe de 6 h UTC (00/06/12/18 h)."""
        moment = now.astimezone(timezone.utc)
        return moment.replace(
            hour=(moment.hour // 6) * 6, minute=0, second=0, microsecond=0
        )

    def auto_refresh_decision(self, now: datetime | None = None) -> tuple[bool, str]:
        """Décision pure (sans effet de bord) d'actualisation automatique.

        Retourne (autorisée, raison). Voir docstring du module."""
        moment = now or utc_now()
        if not self.configured:
            return False, "not_configured"
        if self.refreshing:
            return False, "already_refreshing"
        # Budget : ne jamais démarrer une actualisation partielle.
        used = self.store.quota_today(moment)["searchCalls"]
        if used + self.planned_searches > self.config.search_daily_budget:
            return False, "hard_budget"
        if (
            self.auto_search_calls_today(moment) + self.planned_searches
            > self.config.auto_search_daily_budget
        ):
            return False, "auto_budget"
        # Cooldown depuis la dernière tentative (succès ou échec) :
        # protège aussi après une erreur quota/clé, sans boucle de retry.
        cooldown = timedelta(hours=self.config.auto_refresh_cooldown_hours)
        if self._last_attempt_at is not None and moment - self._last_attempt_at < cooldown:
            return False, "cooldown"
        catalog = self.store.load_catalog()
        state = self.store.load_state()
        last_refresh = parse_iso(catalog.get("lastRefreshAt")) or parse_iso(
            state.get("lastRefreshAt")
        )
        if last_refresh is None:
            # Catalogue jamais actualisé (vide après un réveil Render) :
            # parcours normal, autorisé immédiatement.
            return True, "never_refreshed"
        if not self.catalog_stale(catalog, state, moment):
            return False, "fresh"
        # Catalogue non vide périmé (ou en échec) : fenêtre déterministe,
        # au plus une tentative automatique par fenêtre de 6 h UTC.
        window = self._window_start(moment)
        if last_refresh >= window:
            return False, "same_window"
        if self._last_attempt_at is not None and self._last_attempt_at >= window:
            return False, "same_window"
        return True, "stale"

    def maybe_start_auto_refresh(self, now: datetime | None = None) -> bool:
        """Démarre une actualisation en arrière-plan si autorisée.

        Single-flight : la réservation est atomique, les demandes
        simultanées ne doublent jamais le refresh. Retourne True si un
        refresh vient de démarrer (l'appelant répond immédiatement)."""
        moment = now or utc_now()
        with self._decision_lock:
            allowed, _reason = self.auto_refresh_decision(moment)
            if not allowed:
                return False
            if not self._refresh_lock.acquire(blocking=False):
                return False
            self._refreshing = True
            self._last_attempt_at = moment

        def run() -> None:
            try:
                self._refresh_locked(trigger="auto")
            except RefreshError:
                pass  # déjà consigné (lastError, stale) ; cooldown ensuite
            finally:
                with self._decision_lock:
                    self._refreshing = False
                self._refresh_lock.release()

        threading.Thread(
            target=run, name="kids-shorts-auto-refresh", daemon=True
        ).start()
        return True

    def _check_search_budget(self, calls: int) -> None:
        used = self.store.quota_today()["searchCalls"]
        if used + calls > self.config.search_daily_budget:
            raise RefreshError(
                "quota_budget_exceeded",
                "Budget quotidien d'appels search.list du serveur atteint ; "
                "actualisation reportée, le dernier catalogue valide reste servi.",
                http_status=429,
            )

    def _check_units_budget(self, units: int) -> None:
        used = self.store.quota_today()["units"]
        if used + units > self.config.units_daily_budget:
            raise RefreshError(
                "quota_budget_exceeded",
                "Budget quotidien d'unités YouTube du serveur atteint ; "
                "actualisation reportée, le dernier catalogue valide reste servi.",
                http_status=429,
            )

    def refresh(self, trigger: str = "admin") -> dict:
        """Actualisation synchrone (admin) : contourne cooldown et fenêtre,
        jamais le budget dur ni l'authentification (vérifiée par l'appelant)."""
        if not self.configured:
            raise RefreshError(
                "youtube_not_configured",
                "YOUTUBE_API_KEY n'est pas configurée sur le serveur ; "
                "actualisation impossible, le catalogue actuel reste servi.",
                http_status=503,
            )
        if not self._refresh_lock.acquire(blocking=False):
            raise RefreshError(
                "refresh_in_progress",
                "Une actualisation est déjà en cours.",
                http_status=409,
            )
        with self._decision_lock:
            self._refreshing = True
            self._last_attempt_at = utc_now()
        try:
            return self._refresh_locked(trigger=trigger)
        finally:
            with self._decision_lock:
                self._refreshing = False
            self._refresh_lock.release()

    def _refresh_locked(self, trigger: str = "admin") -> dict:
        now = utc_now()
        search_calls_used = 0
        units_used = 0
        try:
            trusted = load_channel_list(self.config.config_dir, "trusted_channels.json")
            blocked = load_channel_list(self.config.config_dir, "blocked_channels.json")

            candidates: list[dict] = []
            searched = 0
            searches = 0
            for category in CATEGORIES:
                for language in LANGUAGES:
                    self._check_search_budget(SEARCH_CALL_COST)
                    self.store.add_quota(search_calls=SEARCH_CALL_COST)
                    if trigger == "auto":
                        with self._decision_lock:
                            day = quota_day()
                            self._auto_search_by_day[day] = (
                                self._auto_search_by_day.get(day, 0) + SEARCH_CALL_COST
                            )
                    search_calls_used += SEARCH_CALL_COST
                    searches += 1
                    found = self.client.search(
                        category, language, self.config.max_results_per_search
                    )
                    searched += len(found)
                    candidates.extend(found)

            unique = dedupe_by_video_id(candidates, lambda item: item["videoId"])
            duplicates = len(candidates) - len(unique)

            details: dict[str, dict] = {}
            lots = chunk_count(len(unique))
            if lots:
                self._check_units_budget(lots * VIDEOS_UNIT_COST)
                self.store.add_quota(units=lots * VIDEOS_UNIT_COST)
                units_used += lots * VIDEOS_UNIT_COST
            if unique:
                details = self.client.videos_details([item["videoId"] for item in unique])

            videos: list[dict] = []
            auto = review = excluded = 0
            for candidate in unique:
                detail = details.get(candidate["videoId"])
                if detail is None:
                    # Absente de videos.list : embeddable inconnu -> exclue.
                    excluded += 1
                    continue
                # Métadonnées vérifiées prioritaires, repli sur la recherche.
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
                    trusted_channels=trusted,
                    blocked_channels=blocked,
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

            refreshed_at = utc_now()
            self.store.save_catalog(videos, refreshed_at)
            self.store.record_refresh_success(
                refreshed_at, self._next_refresh_at(refreshed_at)
            )
            return {
                "searched": searched,
                "searches": searches,
                "added": len(videos),
                "auto": auto,
                "review": review,
                "excluded": excluded,
                "duplicates": duplicates,
                # Ressource limitante = appels search.list ; détail ci-dessous.
                "quotaUsed": search_calls_used,
                "searchCallsUsed": search_calls_used,
                "unitsUsed": units_used,
            }
        except RefreshError as exc:
            self.store.record_refresh_error(
                exc.code, exc.message, utc_now(),
                self._next_refresh_at(utc_now(), success=False),
            )
            raise
        except YouTubeError as exc:
            self.store.record_refresh_error(
                exc.code, exc.message, utc_now(),
                self._next_refresh_at(utc_now(), success=False),
            )
            raise RefreshError(exc.code, exc.message, exc.http_status) from exc
