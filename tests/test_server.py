"""Tests Kids Shorts serveur V02.

Aucun appel réel à YouTube : réponses API simulées (fixtures) et transport
HTTP mocké. Lancer depuis la racine du projet :
    python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.classification import age_brackets, classify, dedupe_by_video_id
from app.config import Config
from app.refresh import CatalogService, RefreshError
from app.server import make_server
from app.store import Store, quota_day
from app.youtube import build_search_url, build_videos_url, parse_iso_duration_seconds

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_fixture(name):
    with open(FIXTURES / name, encoding="utf-8") as handle:
        return json.load(handle)


def base_classify(**overrides):
    kwargs = dict(
        title="Chanson des couleurs",
        channel_title="Chaîne Test",
        channel_id="UCtest",
        duration_seconds=60,
        embeddable=True,
        made_for_kids=True,
        trusted_channels=[],
        blocked_channels=[],
    )
    kwargs.update(overrides)
    return classify(**kwargs)


class ClassificationTest(unittest.TestCase):
    def test_auto_made_for_kids(self):
        result = base_classify()
        self.assertEqual(result.decision, "auto")
        self.assertEqual(result.reason, "auto_made_for_kids")

    def test_auto_trusted_channel_by_id_and_name(self):
        by_id = base_classify(made_for_kids=False, trusted_channels=[{"channelId": "uctest"}])
        self.assertEqual((by_id.decision, by_id.reason), ("auto", "auto_trusted_channel"))
        by_name = base_classify(made_for_kids=None, trusted_channels=[{"name": "chaîne test"}])
        self.assertEqual(by_name.decision, "auto")

    def test_review_not_made_for_kids(self):
        result = base_classify(made_for_kids=False)
        self.assertEqual((result.decision, result.reason), ("review", "review_not_made_for_kids"))

    def test_review_made_for_kids_unknown(self):
        result = base_classify(made_for_kids=None)
        self.assertEqual(result.reason, "review_made_for_kids_unknown")

    def test_review_ambiguous_signal_even_if_made_for_kids(self):
        result = base_classify(title="Prank rigolo entre copains")
        self.assertEqual((result.decision, result.reason), ("review", "review_ambiguous_signal"))

    def test_review_duration_unknown_and_too_long(self):
        self.assertEqual(base_classify(duration_seconds=None).reason, "review_duration_unknown")
        self.assertEqual(base_classify(duration_seconds=181).reason, "review_duration_too_long")
        self.assertEqual(base_classify(duration_seconds=180).decision, "auto")

    def test_exclude_inappropriate_fr_en_ar(self):
        for title in ("Horreur dans la nuit", "Scary horror story", "رعب في الليل"):
            self.assertEqual(base_classify(title=title).decision, "exclude", title)

    def test_exclude_blocked_channel_and_not_embeddable(self):
        blocked = base_classify(blocked_channels=[{"channelId": "UCtest"}])
        self.assertEqual(blocked.reason, "excluded_blocked_channel")
        self.assertEqual(base_classify(embeddable=False).reason, "excluded_not_embeddable")
        self.assertEqual(base_classify(embeddable=None).reason, "excluded_embeddable_unknown")

    def test_no_false_positive_on_substring(self):
        # « sex » ne doit pas matcher dans un mot plus long.
        self.assertEqual(base_classify(title="Visite du Sussex en chanson").decision, "auto")


class AgeBracketsTest(unittest.TestCase):
    def test_toddler_auto_includes_2_4(self):
        brackets = age_brackets(
            title="Comptine pour tout-petits", channel_title="X",
            category="musique", duration_seconds=45, classification="auto",
        )
        self.assertIn("2-4", brackets)

    def test_review_never_2_4(self):
        brackets = age_brackets(
            title="Comptine pour tout-petits", channel_title="X",
            category="musique", duration_seconds=45, classification="review",
        )
        self.assertNotIn("2-4", brackets)

    def test_older_signal_review_only_8_12(self):
        brackets = age_brackets(
            title="Expérience de chimie amusante", channel_title="X",
            category="sciences", duration_seconds=90, classification="review",
        )
        self.assertEqual(brackets, ["8-12"])

    def test_auto_sciences_without_signal_starts_at_5_7(self):
        brackets = age_brackets(
            title="Pourquoi le ciel est bleu", channel_title="X",
            category="sciences", duration_seconds=90, classification="auto",
        )
        self.assertEqual(brackets, ["5-7", "8-12"])


class DurationAndDedupeTest(unittest.TestCase):
    def test_parse_iso_duration(self):
        self.assertEqual(parse_iso_duration_seconds("PT45S"), 45)
        self.assertEqual(parse_iso_duration_seconds("PT1M30S"), 90)
        self.assertEqual(parse_iso_duration_seconds("PT1H2M3S"), 3723)
        self.assertEqual(parse_iso_duration_seconds("P1DT2H"), 93600)
        self.assertIsNone(parse_iso_duration_seconds("PT"))
        self.assertIsNone(parse_iso_duration_seconds(""))
        self.assertIsNone(parse_iso_duration_seconds(None))
        self.assertIsNone(parse_iso_duration_seconds("nimporte quoi"))

    def test_dedupe_keeps_first(self):
        items = [
            {"videoId": "a", "category": "animaux"},
            {"videoId": "b", "category": "musique"},
            {"videoId": "a", "category": "espace"},
        ]
        result = dedupe_by_video_id(items, lambda item: item["videoId"])
        self.assertEqual([item["category"] for item in result], ["animaux", "musique"])


class RequestConstructionTest(unittest.TestCase):
    def test_search_url_parameters(self):
        url = build_search_url("animaux", "fr", 10)
        params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(params["part"], ["snippet"])
        self.assertEqual(params["type"], ["video"])
        self.assertEqual(params["safeSearch"], ["strict"])
        self.assertEqual(params["videoEmbeddable"], ["true"])
        self.assertEqual(params["videoDuration"], ["short"])
        self.assertEqual(params["relevanceLanguage"], ["fr"])
        self.assertEqual(params["maxResults"], ["10"])
        self.assertIn("pour enfants", params["q"][0])
        self.assertNotIn("key", params)

    def test_videos_url_parameters_and_batch_cap(self):
        url = build_videos_url([f"id{i}" for i in range(60)])
        params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(params["part"], ["snippet,contentDetails,status"])
        self.assertEqual(len(params["id"][0].split(",")), 50)


class QuotaDayTest(unittest.TestCase):
    def test_quota_day_is_pacific_date(self):
        from datetime import datetime, timezone

        # 07:00 UTC en janvier = 23:00 la veille à Los Angeles (UTC-8).
        self.assertEqual(
            quota_day(datetime(2026, 1, 1, 7, 0, tzinfo=timezone.utc)), "2025-12-31"
        )
        # 06:00 UTC en juillet = 23:00 la veille (UTC-7, heure d'été).
        self.assertEqual(
            quota_day(datetime(2026, 7, 1, 6, 0, tzinfo=timezone.utc)), "2026-06-30"
        )
        self.assertEqual(
            quota_day(datetime(2026, 7, 1, 8, 0, tzinfo=timezone.utc)), "2026-07-01"
        )


class MockTransport:
    """Transport simulé : enregistre les appels, répond avec les fixtures.
    Aucun appel réseau réel."""

    def __init__(self, search_payload=None, videos_payload=None, fail_status=None):
        self.calls = []
        self.search_payload = search_payload if search_payload is not None else load_fixture("search_response.json")
        self.videos_payload = videos_payload if videos_payload is not None else load_fixture("videos_response.json")
        self.fail_status = fail_status

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        if self.fail_status:
            return self.fail_status, {"error": {"errors": [{"reason": "quotaExceeded"}]}}
        if "/search?" in url:
            return 200, self.search_payload
        if "/videos?" in url:
            return 200, self.videos_payload
        return 404, {}


def make_service(tmp, transport, budget=60, api_key="cle-de-test-fictive"):
    config = Config(
        data_dir=str(Path(tmp) / "data"),
        config_dir=str(Path(tmp) / "config"),
        youtube_api_key=api_key,
        admin_token="jeton-de-test",
        search_daily_budget=budget,
    )
    Path(config.config_dir).mkdir(parents=True, exist_ok=True)
    return CatalogService(config, Store(config.data_dir), transport=transport), config


class RefreshWithMockTest(unittest.TestCase):
    def test_full_refresh_dedupes_classifies_and_counts_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = MockTransport()
            service, _ = make_service(tmp, transport)
            summary = service.refresh()
            # 21 recherches, mêmes 3 candidates à chaque fois -> dédupliquées.
            self.assertEqual(summary["searches"], 21)
            self.assertEqual(summary["searched"], 63)
            self.assertEqual(summary["duplicates"], 60)
            self.assertEqual(summary["added"], 2)
            self.assertEqual(summary["auto"], 1)
            self.assertEqual(summary["review"], 1)
            self.assertEqual(summary["excluded"], 1)  # signal « horreur »
            self.assertEqual(summary["quotaUsed"], 21)  # appels search.list
            self.assertEqual(summary["searchCallsUsed"], 21)
            self.assertEqual(summary["unitsUsed"], 1)  # 1 lot videos.list
            self.assertEqual(service.store.quota_today(), {"searchCalls": 21, "units": 1})
            # Clé en en-tête uniquement, jamais dans l'URL.
            for url, headers in transport.calls:
                self.assertEqual(headers.get("X-Goog-Api-Key"), "cle-de-test-fictive")
                self.assertNotIn("cle-de-test-fictive", url)
            catalog = service.store.load_catalog()
            self.assertFalse(catalog["stale"])
            auto = [v for v in catalog["videos"] if v["classification"] == "auto"][0]
            self.assertEqual(auto["category"], "animaux")  # première trouvée
            self.assertTrue(auto["embeddable"])
            self.assertIn("2-4", auto["ageBrackets"])

    def test_quota_budget_stops_before_overspend_and_keeps_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = MockTransport()
            service, _ = make_service(tmp, transport, budget=1)
            with self.assertRaises(RefreshError) as ctx:
                service.refresh()
            self.assertEqual(ctx.exception.code, "quota_budget_exceeded")
            self.assertEqual(ctx.exception.http_status, 429)
            # Une seule recherche a été comptée/appelée, catalogue vide conservé.
            self.assertEqual(service.store.quota_today()["searchCalls"], 1)
            self.assertEqual(len(transport.calls), 1)
            self.assertEqual(service.store.load_catalog()["videos"], [])
            self.assertTrue(service.store.load_catalog()["stale"])

    def test_api_error_keeps_last_valid_catalog_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            service, _ = make_service(tmp, MockTransport())
            service.refresh()
            self.assertEqual(len(service.store.load_catalog()["videos"]), 2)
            failing, _ = make_service(tmp, MockTransport(fail_status=403))
            # Même dossier data : le catalogue valide doit survivre, en stale.
            with self.assertRaises(RefreshError) as ctx:
                failing.refresh()
            self.assertEqual(ctx.exception.code, "youtube_quota_exceeded")
            catalog = failing.store.load_catalog()
            self.assertEqual(len(catalog["videos"]), 2)
            self.assertTrue(catalog["stale"])
            self.assertEqual(failing.store.load_state()["lastError"]["code"], "youtube_quota_exceeded")

    def test_refresh_without_key_is_clear_503(self):
        with tempfile.TemporaryDirectory() as tmp:
            service, _ = make_service(tmp, MockTransport(), api_key="")
            with self.assertRaises(RefreshError) as ctx:
                service.refresh()
            self.assertEqual((ctx.exception.http_status, ctx.exception.code),
                             (503, "youtube_not_configured"))


class HttpIntegrationTest(unittest.TestCase):
    """Intégration locale réelle : serveur démarré sans clé sur port libre."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config = Config(
            host="127.0.0.1",
            port=0,  # port libre choisi par l'OS
            data_dir=str(Path(self.tmp.name) / "data"),
            config_dir=str(Path(self.tmp.name) / "config"),
            youtube_api_key="",
            admin_token="jeton-de-test",
        )
        Path(config.config_dir).mkdir(parents=True, exist_ok=True)
        self.server = make_server(config)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def request(self, method, path, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method, headers=headers or {}
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_health(self):
        status, payload = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["service"], "kids-shorts-server")
        self.assertEqual(payload["version"], "0.3.0")
        self.assertIn("time", payload)

    def test_catalog_empty_but_valid(self):
        status, payload = self.request("GET", "/api/v1/catalog")
        self.assertEqual(status, 200)
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["videos"], [])
        self.assertIsNone(payload["lastRefreshAt"])
        self.assertTrue(payload["stale"])
        self.assertFalse(payload["refreshing"])  # pas de clé : aucun refresh

    def test_catalog_filters_validated(self):
        status, _ = self.request("GET", "/api/v1/catalog?language=fr&category=animaux&age=2-4")
        self.assertEqual(status, 200)
        status, payload = self.request("GET", "/api/v1/catalog?language=xx")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_filter")

    def test_status_not_configured(self):
        status, payload = self.request("GET", "/api/v1/status")
        self.assertEqual(status, 200)
        self.assertFalse(payload["configured"])
        self.assertEqual(payload["catalogCount"], 0)
        # dailyBudget/usedToday = appels search.list (ressource limitante).
        self.assertEqual(payload["quota"]["dailyBudget"], 42)
        self.assertEqual(payload["quota"]["usedToday"], 0)
        self.assertEqual(payload["quota"]["remainingEstimate"], 42)
        self.assertEqual(payload["quota"]["searchCallsToday"], 0)
        self.assertEqual(payload["quota"]["unitsToday"], 0)
        self.assertEqual(payload["quota"]["searchDailyLimit"], 100)
        self.assertEqual(payload["quota"]["unitsDailyLimit"], 10000)
        self.assertIsNone(payload["lastError"])

    def test_admin_without_token_401(self):
        status, payload = self.request("POST", "/api/v1/admin/refresh")
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"]["code"], "unauthorized")
        status, _ = self.request(
            "POST", "/api/v1/admin/refresh", {"Authorization": "Bearer mauvais-jeton"}
        )
        self.assertEqual(status, 401)

    def test_admin_with_token_but_no_youtube_key_503(self):
        status, payload = self.request(
            "POST", "/api/v1/admin/refresh", {"Authorization": "Bearer jeton-de-test"}
        )
        self.assertEqual(status, 503)
        self.assertEqual(payload["error"]["code"], "youtube_not_configured")
        # Variante X-Admin-Token acceptée aussi.
        status, payload = self.request(
            "POST", "/api/v1/admin/refresh", {"X-Admin-Token": "jeton-de-test"}
        )
        self.assertEqual(status, 503)

    def test_admin_disabled_without_server_token_503(self):
        config = Config(
            host="127.0.0.1", port=0,
            data_dir=str(Path(self.tmp.name) / "data2"),
            config_dir=str(Path(self.tmp.name) / "config"),
            youtube_api_key="", admin_token="",
        )
        server = make_server(config)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{server.server_address[1]}/api/v1/admin/refresh",
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=5) as response:
                    status, payload = response.status, json.loads(response.read())
            except urllib.error.HTTPError as exc:
                status, payload = exc.code, json.loads(exc.read())
            self.assertEqual(status, 503)
            self.assertEqual(payload["error"]["code"], "admin_disabled")
        finally:
            server.shutdown()
            server.server_close()

    def test_unknown_route_404_json(self):
        status, payload = self.request("GET", "/nimporte-quoi")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main()
