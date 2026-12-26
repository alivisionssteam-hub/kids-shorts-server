"""Tests adaptation Render GRATUIT (éphémère / veille / à la demande).

Aucun appel réel à YouTube : transports mockés uniquement.
Lancer : python3 -m unittest discover -s tests -v
"""

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Config
from app.refresh import CatalogService, RefreshError
from app.server import make_server
from app.store import Store

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent


def load_fixture(name):
    with open(FIXTURES / name, encoding="utf-8") as handle:
        return json.load(handle)


class CountingTransport:
    def __init__(self, fail_status=None, block_event=None):
        self.calls = []
        self.fail_status = fail_status
        self.block_event = block_event
        self.lock = threading.Lock()

    def __call__(self, url, headers, timeout):
        with self.lock:
            self.calls.append(url)
        if self.block_event is not None:
            self.block_event.wait(timeout=10)
        if self.fail_status:
            return self.fail_status, {"error": {"errors": [{"reason": "quotaExceeded"}]}}
        if "/search?" in url:
            return 200, load_fixture("search_response.json")
        return 200, load_fixture("videos_response.json")

    @property
    def search_calls(self):
        return sum(1 for url in self.calls if "/search?" in url)


def make_config(tmp, **overrides):
    kwargs = dict(
        host="127.0.0.1",
        port=0,
        data_dir=str(Path(tmp) / "data"),
        config_dir=str(Path(tmp) / "config"),
        youtube_api_key="cle-de-test-fictive",
        admin_token="jeton-de-test",
        refresh_interval_hours=0,
    )
    kwargs.update(overrides)
    Path(kwargs["config_dir"]).mkdir(parents=True, exist_ok=True)
    return Config(**kwargs)


def start_server(config, transport=None):
    server = make_server(config, transport=transport)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def http(port, method, path, headers=None, timeout=5):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", method=method, headers=headers or {}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class OnDemandSingleFlightTest(unittest.TestCase):
    def test_concurrent_catalog_requests_single_refresh_immediate_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            release = threading.Event()
            transport = CountingTransport(block_event=release)
            server, port = start_server(make_config(tmp), transport)
            try:
                results = []

                def fetch():
                    started = time.monotonic()
                    results.append((http(port, "GET", "/api/v1/catalog"),
                                    time.monotonic() - started))

                threads = [threading.Thread(target=fetch) for _ in range(5)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=5)
                # Réponses immédiates malgré le refresh bloqué en arrière-plan.
                self.assertEqual(len(results), 5)
                for (status, payload), elapsed in results:
                    self.assertEqual(status, 200)
                    self.assertLess(elapsed, 2.0)
                    self.assertEqual(payload["count"], 0)  # catalogue actuel (vide)
                    self.assertTrue(payload["stale"])
                    self.assertTrue(payload["refreshing"])
                # Un seul refresh malgré 5 demandes simultanées.
                self.assertTrue(wait_until(lambda: transport.search_calls >= 1))
                time.sleep(0.2)
                self.assertEqual(transport.search_calls, 1)  # bloqué sur la 1re
                _, status_payload = http(port, "GET", "/api/v1/status")
                self.assertTrue(status_payload["refreshing"])
                release.set()
                self.assertTrue(wait_until(lambda: not server.service.refreshing))
                self.assertEqual(transport.search_calls, 21)  # une seule actualisation
                _, payload = http(port, "GET", "/api/v1/catalog")
                self.assertEqual(payload["count"], 2)
                self.assertFalse(payload["stale"])
                self.assertFalse(payload["refreshing"])
                # Catalogue frais : aucune nouvelle recherche.
                http(port, "GET", "/api/v1/catalog")
                self.assertEqual(transport.search_calls, 21)
            finally:
                release.set()
                server.shutdown()
                server.server_close()

    def test_health_and_status_never_trigger_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = CountingTransport()
            server, port = start_server(make_config(tmp), transport)
            try:
                status, payload = http(port, "GET", "/health")
                self.assertEqual((status, payload["status"]), (200, "ok"))
                status, payload = http(port, "GET", "/api/v1/status")
                self.assertEqual(status, 200)
                self.assertTrue(payload["configured"])
                self.assertFalse(payload["refreshing"])
                self.assertEqual(payload["quota"]["autoSearchCallsToday"], 0)
                self.assertEqual(payload["quota"]["autoSearchDailyBudget"], 42)
                time.sleep(0.2)
                self.assertEqual(transport.calls, [])
            finally:
                server.shutdown()
                server.server_close()


class AutoDecisionTest(unittest.TestCase):
    def make_service(self, tmp, transport=None, **overrides):
        config = make_config(tmp, **overrides)
        return CatalogService(config, Store(config.data_dir),
                              transport=transport or CountingTransport())

    def seed_catalog(self, service, refreshed_at, stale=False):
        videos = [{"videoId": "v1", "classification": "auto"}]
        service.store.save_catalog(videos, refreshed_at)
        if stale:
            service.store.record_refresh_error(
                "youtube_quota_exceeded", "quota", refreshed_at, None
            )
            # record_refresh_error écrase lastRefreshAt ? Non : il ne touche
            # que lastError/stale ; lastRefreshAt reste celui du catalogue.
        else:
            service.store.record_refresh_success(refreshed_at, None)

    def test_empty_never_refreshed_allowed_immediately(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = self.make_service(tmp)
            allowed, reason = service.auto_refresh_decision()
            self.assertTrue(allowed, reason)

    def test_fresh_catalog_not_refreshed(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = self.make_service(tmp)
            now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
            self.seed_catalog(service, now - timedelta(hours=1))
            self.assertEqual(service.auto_refresh_decision(now), (False, "fresh"))

    def test_stale_catalog_allowed_after_cooldown_and_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = self.make_service(tmp)
            now = datetime(2026, 12, 26, 12, 30, tzinfo=timezone.utc)
            self.seed_catalog(service, now - timedelta(hours=13))
            service._last_attempt_at = now - timedelta(hours=13)
            allowed, reason = service.auto_refresh_decision(now)
            self.assertTrue(allowed, reason)

    def test_cooldown_blocks_after_failure_then_window_allows(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = self.make_service(tmp)
            now = datetime(2026, 12, 26, 12, 30, tzinfo=timezone.utc)
            # Catalogue en échec (stale) mais récent ; tentative il y a 1 h.
            self.seed_catalog(service, now - timedelta(hours=2), stale=True)
            service._last_attempt_at = now - timedelta(hours=1)
            self.assertEqual(service.auto_refresh_decision(now), (False, "cooldown"))
            # 7 h plus tard : cooldown écoulé, nouvelle fenêtre 6 h UTC.
            later = now + timedelta(hours=7)
            allowed, reason = service.auto_refresh_decision(later)
            self.assertTrue(allowed, reason)

    def test_same_window_blocks_stale_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = self.make_service(tmp)
            # Fenêtre 12:00-18:00 UTC ; dernière tentative 12:05 (cooldown
            # court configuré pour isoler l'effet fenêtre).
            service.config.auto_refresh_cooldown_hours = 0.1
            now = datetime(2026, 12, 26, 13, 0, tzinfo=timezone.utc)
            self.seed_catalog(service, now - timedelta(hours=20), stale=True)
            service._last_attempt_at = datetime(2026, 12, 26, 12, 5,
                                                tzinfo=timezone.utc)
            self.assertEqual(service.auto_refresh_decision(now),
                             (False, "same_window"))

    def test_budget_blocks_auto_before_partial_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = self.make_service(tmp)
            service.store.add_quota(search_calls=22)  # reste 20 < 21
            self.assertEqual(service.auto_refresh_decision(),
                             (False, "hard_budget"))
            with tempfile.TemporaryDirectory() as tmp2:
                service2 = self.make_service(tmp2, auto_search_daily_budget=21)
                service2._auto_search_by_day[
                    __import__("app.store", fromlist=["quota_day"]).quota_day()
                ] = 1  # reste auto 20 < 21, budget dur intact
                self.assertEqual(service2.auto_refresh_decision(),
                                 (False, "auto_budget"))

    def test_admin_bypasses_cooldown_but_not_hard_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = CountingTransport()
            service = self.make_service(tmp, transport)
            service._last_attempt_at = datetime.now(timezone.utc)  # cooldown actif
            self.assertFalse(service.auto_refresh_decision()[0])
            summary = service.refresh()  # admin : contourne le cooldown
            self.assertEqual(summary["searches"], 21)
            # Budget dur 42 : une 2e actualisation admin passe, pas une 3e.
            service.refresh()
            with self.assertRaises(RefreshError) as ctx:
                service.refresh()
            self.assertEqual(ctx.exception.code, "quota_budget_exceeded")
            self.assertEqual(transport.search_calls, 42)


class QuotaErrorStaleTest(unittest.TestCase):
    def test_quota_error_serves_stale_and_no_retry_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = make_config(tmp)
            store = Store(config.data_dir)
            old = datetime.now(timezone.utc) - timedelta(hours=13)
            store.save_catalog(
                [{"videoId": "v1", "title": "Ancienne", "classification": "auto",
                  "language": "fr", "category": "animaux",
                  "ageBrackets": ["5-7"]}],
                old,
            )
            store.record_refresh_success(old, None)
            transport = CountingTransport(fail_status=403)
            server, port = start_server(config, transport)
            try:
                status, payload = http(port, "GET", "/api/v1/catalog")
                self.assertEqual(status, 200)
                self.assertEqual(payload["count"], 1)  # dernier catalogue servi
                self.assertTrue(payload["stale"])
                self.assertTrue(wait_until(lambda: not server.service.refreshing))
                self.assertEqual(transport.search_calls, 1)  # arrêt à la 1re erreur
                _, status_payload = http(port, "GET", "/api/v1/status")
                self.assertEqual(status_payload["lastError"]["code"],
                                 "youtube_quota_exceeded")
                self.assertNotIn("cle-de-test-fictive", json.dumps(status_payload))
                # Pas de retry en boucle : cooldown après échec.
                http(port, "GET", "/api/v1/catalog")
                http(port, "GET", "/api/v1/catalog")
                time.sleep(0.2)
                self.assertEqual(transport.search_calls, 1)
                _, payload = http(port, "GET", "/api/v1/catalog")
                self.assertEqual(payload["count"], 1)
                self.assertTrue(payload["stale"])
                self.assertFalse(payload["refreshing"])
            finally:
                server.shutdown()
                server.server_close()


class EphemeralStoreTest(unittest.TestCase):
    def test_startup_without_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = make_config(tmp, data_dir=str(Path(tmp) / "absent" / "data"))
            server, port = start_server(config, CountingTransport())
            try:
                status, payload = http(port, "GET", "/health")
                self.assertEqual(status, 200)
                status, payload = http(port, "GET", "/api/v1/catalog")
                self.assertEqual(status, 200)
                self.assertIn("refreshing", payload)
            finally:
                server.shutdown()
                server.server_close()

    def test_unwritable_data_dir_memory_only(self):
        # data/ impossible à créer (un fichier bloque le chemin) : équivalent
        # lecture seule, valable même en root où chmod serait ignoré.
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "blocker"
            blocker.write_text("x", encoding="utf-8")
            store = Store(blocker / "data")  # ne doit pas lever
            store.save_catalog([{"videoId": "v1"}], datetime.now(timezone.utc))
            self.assertEqual(len(store.load_catalog()["videos"]), 1)
            store.add_quota(search_calls=21)
            self.assertEqual(store.quota_today()["searchCalls"], 21)
            config = make_config(tmp, data_dir=str(blocker / "data"))
            server, port = start_server(config, CountingTransport())
            try:
                status, _ = http(port, "GET", "/health")
                self.assertEqual(status, 200)
                status, payload = http(port, "GET", "/api/v1/status")
                self.assertEqual(status, 200)
            finally:
                server.shutdown()
                server.server_close()

    def test_corrupt_data_files_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "data"
            data.mkdir()
            (data / "catalog.json").write_text("{pas du json", encoding="utf-8")
            (data / "state.json").write_text("[]", encoding="utf-8")
            store = Store(data)
            self.assertEqual(store.load_catalog()["videos"], [])
            self.assertEqual(store.quota_today(), {"searchCalls": 0, "units": 0})


class PortAndBlueprintTest(unittest.TestCase):
    def test_custom_port_env_listened_on_all_interfaces(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            free_port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOST": "0.0.0.0", "PORT": str(free_port),
                   "DATA_DIR": str(Path(tmp) / "data"),
                   "CONFIG_DIR": str(Path(tmp) / "config")}
            with mock.patch.dict(os.environ, env, clear=False):
                config = Config.from_env()
            self.assertEqual((config.host, config.port), ("0.0.0.0", free_port))
            config.youtube_api_key = ""
            config.refresh_interval_hours = 0
            server, port = start_server(config)
            try:
                self.assertEqual(port, free_port)
                status, payload = http(port, "GET", "/health")
                self.assertEqual((status, payload["status"]), (200, "ok"))
            finally:
                server.shutdown()
                server.server_close()

    def test_render_yaml_free_blueprint_no_secret_no_port(self):
        text = (ROOT / "render.yaml").read_text(encoding="utf-8")
        for expected in ("name: kids-shorts-ali-server", "plan: free",
                         "region: frankfurt", "runtime: docker",
                         "healthCheckPath: /health",
                         "dockerfilePath: ./Dockerfile",
                         "autoDeployTrigger: commit",
                         "key: YOUTUBE_API_KEY", "key: ADMIN_TOKEN",
                         "value: 0.0.0.0", 'value: "42"',
                         'value: "0"'):
            self.assertIn(expected, text)
        self.assertEqual(text.count("\n        sync: false"), 2)  # hors commentaire
        self.assertNotIn("key: PORT", text)  # Render fournit PORT
        self.assertNotIn("AIza", text)


if __name__ == "__main__":
    unittest.main()
