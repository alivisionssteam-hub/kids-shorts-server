"""Serveur HTTP Kids Shorts V03 (adapté Render gratuit) — bibliothèque standard uniquement.

Endpoints (contrat imposé, voir README) :
  GET  /health
  GET  /api/v1/catalog?language=fr|en|ar&category=<slug>&age=2-4|5-7|8-12
  GET  /api/v1/status
  POST /api/v1/admin/refresh   (Authorization: Bearer <ADMIN_TOKEN>
                                ou X-Admin-Token: <ADMIN_TOKEN>)
Erreurs : {"error": {"code": "...", "message": "..."}}, jamais de secret.

Sécurité : limitation de débit par IP, en-têtes de sécurité, CORS restreint
(l'app Android n'en a pas besoin), taille de requête limitée, journalisation
sans en-têtes ni secrets.
"""

from __future__ import annotations

import hmac
import json
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .classification import AGE_BRACKETS, CATEGORIES, LANGUAGES
from .config import Config
from .refresh import CatalogService, RefreshError
from .youtube import SEARCH_DAILY_LIMIT, UNITS_DAILY_LIMIT
from .store import Store, iso_utc, utc_now

MAX_REQUEST_BODY_BYTES = 16_384


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            window = self._hits[ip]
            while window and window[0] <= now - 60:
                window.popleft()
            if len(window) >= self.per_minute:
                return False
            window.append(now)
            return True


class KidsShortsServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, config: Config, transport=None):
        self.config = config
        self.store = Store(config.data_dir)
        self.service = CatalogService(config, self.store, transport=transport)
        self.rate_limiter = RateLimiter(config.rate_limit_per_minute)
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        super().__init__(address, _Handler)

    # --- Planificateur interne (optionnel) ------------------------------
    def start_scheduler(self) -> None:
        # Sur Render gratuit le processus dort après 15 min sans trafic :
        # aucun cron interne fiable n'est prétendu. Le mécanisme principal
        # est l'actualisation à la demande sur GET /api/v1/catalog
        # (render.yaml met REFRESH_INTERVAL_HOURS=0). En local/Docker
        # toujours actif, ce planificateur se contente de vérifier
        # périodiquement la même décision prudente (cooldown, fenêtre
        # 6 h, budget) ; il ne la contourne jamais.
        if self.config.refresh_interval_hours <= 0 or not self.service.configured:
            return

        def run() -> None:
            # Première vérification différée : un redémarrage en boucle ne
            # brûle pas le quota (l'à-la-demande et l'admin restent actifs).
            if self._scheduler_stop.wait(
                self.config.initial_refresh_delay_seconds
            ):
                return
            while not self._scheduler_stop.wait(60):
                self.service.maybe_start_auto_refresh()

        self._scheduler_thread = threading.Thread(
            target=run, name="kids-shorts-scheduler", daemon=True
        )
        self._scheduler_thread.start()

    def shutdown(self) -> None:  # type: ignore[override]
        self._scheduler_stop.set()
        super().shutdown()


def make_server(config: Config, transport=None) -> KidsShortsServer:
    return KidsShortsServer((config.host, config.port), config, transport=transport)


class _Handler(BaseHTTPRequestHandler):
    server: KidsShortsServer
    protocol_version = "HTTP/1.1"

    # Journal minimal : méthode, chemin sans requête, statut. Jamais
    # d'en-tête (donc jamais la clé ni le jeton admin).
    def log_message(self, format, *args):  # noqa: A002 - signature imposée
        path = urlparse(self.path).path if hasattr(self, "path") else "?"
        print(f"{self.command} {path}", flush=True)

    # --- Réponses ------------------------------------------------------
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin", "")
        if origin and origin in self.server.config.cors_allowed_origins:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_error(self, status: int, code: str, message: str) -> None:
        self._send_json(status, {"error": {"code": code, "message": message}})

    def _rate_limited(self, path: str) -> bool:
        if path == "/health":
            return False
        if self.server.rate_limiter.allow(self.client_address[0]):
            return False
        self._send_error(429, "rate_limited", "Trop de requêtes ; réessayez dans une minute.")
        return True

    # --- Routes --------------------------------------------------------
    def do_GET(self):  # noqa: N802 - signature imposée
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if self._rate_limited(path):
            return
        if path == "/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "kids-shorts-server",
                    "version": __version__,
                    "time": iso_utc(utc_now()),
                },
            )
        elif path == "/api/v1/catalog":
            self._catalog(parse_qs(parsed.query))
        elif path == "/api/v1/status":
            self._status()
        elif path == "/api/v1/admin/refresh":
            self._send_error(405, "method_not_allowed", "Utilisez POST pour cet endpoint.")
        else:
            self._send_error(404, "not_found", "Endpoint inconnu.")

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if self._rate_limited(path):
            return
        # Taille de requête limitée (aucun corps n'est attendu).
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_REQUEST_BODY_BYTES:
            self._send_error(413, "request_too_large", "Requête trop volumineuse.")
            return
        if length:
            self.rfile.read(length)
        if path != "/api/v1/admin/refresh":
            self._send_error(404, "not_found", "Endpoint inconnu.")
            return
        self._admin_refresh()

    def do_OPTIONS(self):  # noqa: N802
        origin = self.headers.get("Origin", "")
        if origin and origin in self.server.config.cors_allowed_origins:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, X-Admin-Token, Content-Type")
            self.send_header("Vary", "Origin")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._send_error(403, "cors_forbidden", "Origine CORS non autorisée.")

    def do_PUT(self):  # noqa: N802
        self._send_error(405, "method_not_allowed", "Méthode non autorisée.")

    do_DELETE = do_PUT
    do_PATCH = do_PUT

    # --- Implémentations ----------------------------------------------
    def _catalog(self, query: dict) -> None:
        language = (query.get("language") or [None])[0]
        category = (query.get("category") or [None])[0]
        age = (query.get("age") or [None])[0]
        if language is not None and language not in LANGUAGES:
            self._send_error(400, "invalid_filter", "Paramètre language invalide (fr, en ou ar).")
            return
        if category is not None and category not in CATEGORIES:
            self._send_error(400, "invalid_filter", "Paramètre category invalide.")
            return
        if age is not None and age not in AGE_BRACKETS:
            self._send_error(400, "invalid_filter", "Paramètre age invalide (2-4, 5-7 ou 8-12).")
            return

        # Actualisation à la demande (parcours normal après un réveil
        # Render : catalogue vide) : arrière-plan single-flight, réponse
        # immédiate avec le catalogue actuel, jamais d'attente des
        # 21 recherches. /health et /status ne déclenchent rien.
        self.server.service.maybe_start_auto_refresh()
        catalog = self.server.store.load_catalog()
        state = self.server.store.load_state()
        videos = catalog["videos"]
        if language:
            videos = [v for v in videos if v.get("language") == language]
        if category:
            videos = [v for v in videos if v.get("category") == category]
        if age:
            videos = [v for v in videos if age in (v.get("ageBrackets") or [])]

        stale = self.server.service.catalog_stale(catalog, state)
        self._send_json(
            200,
            {
                "generatedAt": iso_utc(utc_now()),
                "lastRefreshAt": catalog.get("lastRefreshAt"),
                "stale": stale,
                # Additif V03 : true si une actualisation (auto ou admin)
                # est en cours ; le catalogue servi peut être vide/périmé,
                # réinterroger plus tard (l'app garde son cache local).
                "refreshing": self.server.service.refreshing,
                "count": len(videos),
                "videos": videos,
            },
        )

    def _status(self) -> None:
        store = self.server.store
        state = store.load_state()
        catalog = store.load_catalog()
        videos = catalog["videos"]
        quota_today = store.quota_today()
        # dailyBudget/usedToday/remainingEstimate = appels search.list,
        # la ressource limitante (voir README, section quota).
        budget = self.server.config.search_daily_budget
        used = quota_today["searchCalls"]
        self._send_json(
            200,
            {
                "configured": self.server.service.configured,
                "refreshing": self.server.service.refreshing,
                "stale": self.server.service.catalog_stale(catalog, state),
                "lastRefreshAt": state.get("lastRefreshAt") or catalog.get("lastRefreshAt"),
                "nextRefreshAt": state.get("nextRefreshAt"),
                "quota": {
                    "dailyBudget": budget,
                    "usedToday": used,
                    "remainingEstimate": max(0, budget - used),
                    "searchCallsToday": quota_today["searchCalls"],
                    "unitsToday": quota_today["units"],
                    "searchDailyLimit": SEARCH_DAILY_LIMIT,
                    "unitsDailyLimit": UNITS_DAILY_LIMIT,
                    "searchDailyBudget": budget,
                    "unitsDailyBudget": self.server.config.units_daily_budget,
                    "autoSearchCallsToday": self.server.service.auto_search_calls_today(),
                    "autoSearchDailyBudget": self.server.config.auto_search_daily_budget,
                },
                "catalogCount": len(videos),
                "autoCount": sum(1 for v in videos if v.get("classification") == "auto"),
                "reviewCount": sum(1 for v in videos if v.get("classification") == "review"),
                "lastError": state.get("lastError"),
            },
        )

    def _admin_refresh(self) -> None:
        expected = self.server.config.admin_token
        if not expected:
            self._send_error(
                503,
                "admin_disabled",
                "ADMIN_TOKEN n'est pas configuré sur le serveur ; endpoint admin désactivé.",
            )
            return
        provided = ""
        authorization = self.headers.get("Authorization", "")
        if authorization.casefold().startswith("bearer "):
            provided = authorization[7:].strip()
        if not provided:
            provided = (self.headers.get("X-Admin-Token") or "").strip()
        if not provided or not hmac.compare_digest(provided, expected):
            self._send_error(401, "unauthorized", "Jeton admin manquant ou invalide.")
            return
        try:
            summary = self.server.service.refresh()
        except RefreshError as exc:
            self._send_error(exc.http_status, exc.code, exc.message)
            return
        self._send_json(200, summary)


def main() -> None:
    config = Config.from_env()
    server = make_server(config)
    server.start_scheduler()
    print(
        f"kids-shorts-server {__version__} sur http://{config.host}:{config.port} "
        f"(configuré YouTube : {'oui' if server.service.configured else 'non'}, "
        f"admin : {'oui' if config.admin_token else 'non'})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
