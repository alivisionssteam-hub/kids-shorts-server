"""Tests du générateur Kids Shorts (unittest, bibliothèque standard).

Aucun appel réel YouTube : le transport est toujours simulé.
Lancer depuis la racine du paquet :
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import generate_catalog as gc  # noqa: E402

FAKE_KEY = "cle-de-test-fictive"

SEARCH_ITEMS = [
    {
        "id": {"videoId": "fixtureAuto1"},
        "snippet": {
            "channelId": "UCfixture00000000000001",
            "channelTitle": "Chaîne Fixture",
            "publishedAt": "2026-01-01T00:00:00Z",
            "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/fixtureAuto1/hqdefault.jpg"}},
            "title": "Comptine des animaux pour tout-petits",
        },
    },
    {
        "id": {"videoId": "fixtureRev01"},
        "snippet": {
            "channelId": "UCfixture00000000000002",
            "channelTitle": "Atelier Fixture",
            "publishedAt": "2026-01-02T00:00:00Z",
            "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/fixtureRev01/hqdefault.jpg"}},
            "title": "Dessiner un chat facilement",
        },
    },
    {
        "id": {"videoId": "fixtureExc01"},
        "snippet": {
            "channelId": "UCfixture00000000000003",
            "channelTitle": "Chaîne Fixture 3",
            "publishedAt": "2026-01-03T00:00:00Z",
            "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/fixtureExc01/hqdefault.jpg"}},
            "title": "Horreur dans la nuit",
        },
    },
]

VIDEO_ITEMS = [
    {
        "id": "fixtureAuto1",
        "snippet": SEARCH_ITEMS[0]["snippet"],
        "contentDetails": {"duration": "PT45S"},
        "status": {"embeddable": True, "madeForKids": True},
    },
    {
        "id": "fixtureRev01",
        "snippet": SEARCH_ITEMS[1]["snippet"],
        "contentDetails": {"duration": "PT1M10S"},
        "status": {"embeddable": True, "madeForKids": False},
    },
    {
        "id": "fixtureExc01",
        "snippet": SEARCH_ITEMS[2]["snippet"],
        "contentDetails": {"duration": "PT30S"},
        "status": {"embeddable": True, "madeForKids": True},
    },
]


def make_transport(search_items=None, video_items=None, fail=None):
    """Transport simulé : même réponse pour les 21 recherches (ce qui
    exerce le dédoublonnage), détails filtrés par les id demandés."""
    calls = {"search": 0, "videos": 0, "urls": [], "headers": []}

    def transport(url, headers, timeout):
        calls["urls"].append(url)
        calls["headers"].append(headers)
        if fail is not None:
            return fail
        if "/search?" in url:
            calls["search"] += 1
            items = SEARCH_ITEMS if search_items is None else search_items
            return 200, {"items": items}
        if "/videos?" in url:
            calls["videos"] += 1
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            wanted = set((query.get("id") or [""])[0].split(","))
            items = VIDEO_ITEMS if video_items is None else video_items
            return 200, {"items": [i for i in items if i["id"] in wanted]}
        raise AssertionError(f"URL inattendue : {url}")

    transport.calls = calls
    return transport


def classify_kwargs(**overrides):
    base = dict(
        title="Comptine douce",
        channel_title="Chaîne Fixture",
        channel_id="UCfixture00000000000001",
        duration_seconds=45,
        embeddable=True,
        made_for_kids=True,
    )
    base.update(overrides)
    return base


class ClassificationTests(unittest.TestCase):
    def test_auto_made_for_kids(self):
        result = gc.classify(**classify_kwargs())
        self.assertEqual(("auto", "auto_made_for_kids"), (result.decision, result.reason))

    def test_auto_trusted_channel_by_id_and_name(self):
        by_id = gc.classify(**classify_kwargs(
            made_for_kids=False,
            trusted_channels=[{"channelId": "UCfixture00000000000001"}]))
        self.assertEqual("auto_trusted_channel", by_id.reason)
        by_name = gc.classify(**classify_kwargs(
            made_for_kids=None,
            trusted_channels=[{"name": "chaîne fixture"}]))
        self.assertEqual("auto", by_name.decision)

    def test_review_not_made_for_kids_and_unknown(self):
        self.assertEqual("review_not_made_for_kids",
                         gc.classify(**classify_kwargs(made_for_kids=False)).reason)
        self.assertEqual("review_made_for_kids_unknown",
                         gc.classify(**classify_kwargs(made_for_kids=None)).reason)

    def test_review_ambiguous_signal_even_if_made_for_kids(self):
        result = gc.classify(**classify_kwargs(title="Prank rigolo"))
        self.assertEqual(("review", "review_ambiguous_signal"),
                         (result.decision, result.reason))

    def test_review_duration_unknown_and_too_long(self):
        self.assertEqual("review_duration_unknown",
                         gc.classify(**classify_kwargs(duration_seconds=None)).reason)
        self.assertEqual("review_duration_too_long",
                         gc.classify(**classify_kwargs(duration_seconds=181)).reason)

    def test_exclude_inappropriate_fr_en_ar(self):
        for title in ("Horreur dans la nuit", "Scary horror story", "قصة رعب"):
            with self.subTest(title=title):
                self.assertEqual("exclude",
                                 gc.classify(**classify_kwargs(title=title)).decision)

    def test_exclude_blocked_channel_and_not_embeddable(self):
        blocked = gc.classify(**classify_kwargs(
            blocked_channels=[{"channelId": "UCfixture00000000000001"}]))
        self.assertEqual(("exclude", "excluded_blocked_channel"),
                         (blocked.decision, blocked.reason))
        self.assertEqual("excluded_not_embeddable",
                         gc.classify(**classify_kwargs(embeddable=False)).reason)
        self.assertEqual("excluded_embeddable_unknown",
                         gc.classify(**classify_kwargs(embeddable=None)).reason)

    def test_no_false_positive_on_substring(self):
        # « sex » ne doit pas matcher dans « Essex ».
        result = gc.classify(**classify_kwargs(title="Les animaux de Essex"))
        self.assertEqual("auto", result.decision)

    def test_age_brackets(self):
        toddler = gc.age_brackets(
            title="Comptine pour tout-petits", channel_title="X",
            category="musique", duration_seconds=45, classification="auto")
        self.assertEqual(["2-4", "5-7", "8-12"], toddler)
        review = gc.age_brackets(
            title="Comptine pour tout-petits", channel_title="X",
            category="musique", duration_seconds=45, classification="review")
        self.assertNotIn("2-4", review)
        older = gc.age_brackets(
            title="Expérience de chimie", channel_title="X",
            category="sciences", duration_seconds=60, classification="review")
        self.assertEqual(["8-12"], older)


class ParsingAndUrlTests(unittest.TestCase):
    def test_parse_iso_duration(self):
        self.assertEqual(45, gc.parse_iso_duration_seconds("PT45S"))
        self.assertEqual(90, gc.parse_iso_duration_seconds("PT1M30S"))
        self.assertEqual(3723, gc.parse_iso_duration_seconds("PT1H2M3S"))
        self.assertIsNone(gc.parse_iso_duration_seconds("PT"))
        self.assertIsNone(gc.parse_iso_duration_seconds(""))
        self.assertIsNone(gc.parse_iso_duration_seconds(None))

    def test_dedupe_keeps_first(self):
        items = [{"videoId": "a", "n": 1}, {"videoId": "b", "n": 2},
                 {"videoId": "a", "n": 3}, {"videoId": "", "n": 4}]
        result = gc.dedupe_by_video_id(items, lambda i: i["videoId"])
        self.assertEqual([1, 2], [i["n"] for i in result])

    def test_search_url_parameters(self):
        url = gc.build_search_url("animaux", "ar", 10)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(["strict"], query["safeSearch"])
        self.assertEqual(["true"], query["videoEmbeddable"])
        self.assertEqual(["short"], query["videoDuration"])
        self.assertEqual(["ar"], query["relevanceLanguage"])
        self.assertEqual(["video"], query["type"])
        self.assertNotIn(FAKE_KEY, url)

    def test_videos_url_batch_cap(self):
        url = gc.build_videos_url([f"id{i}" for i in range(60)])
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(50, len(query["id"][0].split(",")))


class GenerationTests(unittest.TestCase):
    def test_end_to_end_mocked_generation_and_schema(self):
        transport = make_transport()
        now = datetime(2026, 12, 27, 4, 17, tzinfo=timezone.utc)
        catalog, stats = gc.generate_catalog(
            api_key=FAKE_KEY, transport=transport, now=now)

        # 7 catégories × 3 langues, dédoublonnage des réponses identiques.
        self.assertEqual(21, transport.calls["search"])
        self.assertEqual(1, transport.calls["videos"])
        self.assertEqual(63, stats["searched"])
        self.assertEqual(60, stats["duplicates"])
        self.assertEqual(1, stats["excluded"])  # le titre « Horreur… »
        self.assertEqual({"total": 2, "auto": 1, "review": 1},
                         {k: stats[k] for k in ("total", "auto", "review")})

        # Schéma de sortie complet (V03 + schemaVersion/generated_at/counts).
        self.assertEqual(1, catalog["schemaVersion"])
        self.assertEqual("2026-12-27T04:17:00Z", catalog["generatedAt"])
        self.assertEqual(catalog["generatedAt"], catalog["generated_at"])
        self.assertEqual(catalog["generatedAt"], catalog["lastRefreshAt"])
        self.assertFalse(catalog["stale"])
        self.assertEqual({"total": 2, "auto": 1, "review": 1}, catalog["counts"])
        self.assertEqual(2, len(catalog["videos"]))

        expected_video_keys = {
            "videoId", "title", "channelId", "channelTitle", "category",
            "language", "ageBrackets", "durationSeconds", "madeForKids",
            "embeddable", "thumbnailUrl", "publishedAt", "classification",
            "reason",
        }
        by_id = {v["videoId"]: v for v in catalog["videos"]}
        self.assertEqual(expected_video_keys, set(by_id["fixtureAuto1"]))
        self.assertEqual("auto", by_id["fixtureAuto1"]["classification"])
        self.assertEqual("review", by_id["fixtureRev01"]["classification"])
        self.assertNotIn("fixtureExc01", by_id)
        # Première occurrence conservée : première catégorie/langue cherchée.
        self.assertEqual(("animaux", "fr"),
                         (by_id["fixtureAuto1"]["category"],
                          by_id["fixtureAuto1"]["language"]))
        self.assertTrue(all(v["embeddable"] is True for v in catalog["videos"]))

        # La clé part en en-tête uniquement, jamais dans une URL.
        self.assertTrue(all(h["X-Goog-Api-Key"] == FAKE_KEY
                            for h in transport.calls["headers"]))
        self.assertTrue(all(FAKE_KEY not in u for u in transport.calls["urls"]))

    def test_empty_catalog_schema(self):
        catalog = gc.empty_catalog(datetime(2026, 12, 26, tzinfo=timezone.utc))
        self.assertEqual(1, catalog["schemaVersion"])
        self.assertEqual(catalog["generatedAt"], catalog["generated_at"])
        self.assertIsNone(catalog["lastRefreshAt"])
        self.assertTrue(catalog["stale"])
        self.assertEqual({"total": 0, "auto": 0, "review": 0}, catalog["counts"])
        self.assertEqual([], catalog["videos"])

    def test_shipped_config_lists_are_empty(self):
        root = Path(__file__).resolve().parent.parent
        self.assertEqual([], gc.load_channel_list(root / "config", "trusted_channels.json"))
        self.assertEqual([], gc.load_channel_list(root / "config", "blocked_channels.json"))
        self.assertEqual([], gc.load_channel_list(root / "config", "absent.json"))


class MainFailureTests(unittest.TestCase):
    """Échecs : code non nul et ancien catalogue strictement intact."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name) / "docs" / "catalog.json"
        self.output.parent.mkdir(parents=True)
        self.previous = json.dumps({"videos": [{"videoId": "ancien"}]}) + "\n"
        self.output.write_text(self.previous, encoding="utf-8")
        self.argv = ["--output", str(self.output),
                     "--config-dir", str(Path(self.tmp.name) / "config")]

    def assert_preserved(self):
        self.assertEqual(self.previous, self.output.read_text(encoding="utf-8"))
        self.assertFalse(self.output.with_suffix(".json.tmp").exists())

    def test_missing_key_fails_and_preserves_catalog(self):
        code = gc.main(self.argv, env={}, transport=make_transport())
        self.assertEqual(2, code)
        self.assert_preserved()

    def test_blank_key_fails_and_preserves_catalog(self):
        code = gc.main(self.argv, env={"YOUTUBE_API_KEY": "   "},
                       transport=make_transport())
        self.assertEqual(2, code)
        self.assert_preserved()

    def test_api_quota_error_fails_and_preserves_catalog(self):
        transport = make_transport(fail=(403, {"error": {"errors": [
            {"reason": "quotaExceeded"}]}}))
        code = gc.main(self.argv, env={"YOUTUBE_API_KEY": FAKE_KEY},
                       transport=transport)
        self.assertEqual(1, code)
        self.assert_preserved()

    def test_api_invalid_key_error_fails_and_preserves_catalog(self):
        transport = make_transport(fail=(400, {"error": {"errors": [
            {"reason": "keyInvalid"}]}}))
        code = gc.main(self.argv, env={"YOUTUBE_API_KEY": FAKE_KEY},
                       transport=transport)
        self.assertEqual(1, code)
        self.assert_preserved()

    def test_empty_result_never_overwrites_nonempty_catalog(self):
        transport = make_transport(search_items=[], video_items=[])
        code = gc.main(self.argv, env={"YOUTUBE_API_KEY": FAKE_KEY},
                       transport=transport)
        self.assertEqual(1, code)
        self.assert_preserved()

    def test_success_writes_catalog_atomically(self):
        code = gc.main(self.argv, env={"YOUTUBE_API_KEY": FAKE_KEY},
                       transport=make_transport())
        self.assertEqual(0, code)
        catalog = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(2, catalog["counts"]["total"])
        self.assertFalse(catalog["stale"])
        self.assertFalse(self.output.with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
