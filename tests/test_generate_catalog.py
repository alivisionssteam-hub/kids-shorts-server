"""Tests du générateur Kids Shorts V07 (unittest, bibliothèque standard).

Aucun appel réel YouTube ni GitHub Pages : transports toujours simulés.
Lancer depuis la racine du paquet :
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import generate_catalog as gc  # noqa: E402

FAKE_KEY = "cle-de-test-fictive"
NOW = datetime(2026, 12, 27, 4, 17, tzinfo=timezone.utc)


def snippet(video_id, title=None, channel_id="UCfixture00000000000001",
            channel_title="Chaîne Fixture"):
    return {
        "channelId": channel_id,
        "channelTitle": channel_title,
        "publishedAt": "2026-01-01T00:00:00Z",
        "thumbnails": {"high": {"url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}},
        "title": title or f"Comptine douce {video_id}",
    }


def search_item(video_id, **kwargs):
    return {"id": {"videoId": video_id}, "snippet": snippet(video_id, **kwargs)}


def video_item(video_id, *, title=None, made_for_kids=True, embeddable=True,
               duration="PT45S", **kwargs):
    return {
        "id": video_id,
        "snippet": snippet(video_id, title=title, **kwargs),
        "contentDetails": {"duration": duration},
        "status": {"embeddable": embeddable, "madeForKids": made_for_kids},
    }


def previous_video(video_id, *, category="animaux", language="fr",
                   classification="auto", age_brackets=("2-4", "5-7", "8-12"),
                   title=None):
    return {
        "videoId": video_id,
        "title": title or f"Comptine douce {video_id}",
        "channelId": "UCfixture00000000000001",
        "channelTitle": "Chaîne Fixture",
        "category": category,
        "language": language,
        "ageBrackets": list(age_brackets),
        "durationSeconds": 45,
        "madeForKids": True,
        "embeddable": True,
        "thumbnailUrl": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        "publishedAt": "2026-01-01T00:00:00Z",
        "classification": classification,
        "reason": "auto_made_for_kids",
    }


class FakeTransport:
    """Transport YouTube simulé, configurable par endpoint."""

    def __init__(self, *, search_handler=None, video_items=None,
                 channels_handler=None, playlist_handler=None, fail=None):
        self.search_handler = search_handler
        self.video_items = video_items or {}  # videoId -> item videos.list
        self.channels_handler = channels_handler
        self.playlist_handler = playlist_handler
        self.fail = fail
        self.calls = {"search": 0, "videos": 0, "channels": 0, "playlist": 0}
        self.urls = []
        self.headers = []

    def __call__(self, url, headers, timeout):
        self.urls.append(url)
        self.headers.append(headers)
        if self.fail is not None:
            return self.fail
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        if "/search?" in url:
            self.calls["search"] += 1
            if self.search_handler:
                return self.search_handler(query, self.calls["search"])
            return 200, {"items": []}
        if "/videos?" in url:
            self.calls["videos"] += 1
            wanted = (query.get("id") or [""])[0].split(",")
            return 200, {"items": [self.video_items[i] for i in wanted
                                   if i in self.video_items]}
        if "/channels?" in url:
            self.calls["channels"] += 1
            if self.channels_handler:
                return self.channels_handler(query, self.calls["channels"])
            return 200, {"items": []}
        if "/playlistItems?" in url:
            self.calls["playlist"] += 1
            if self.playlist_handler:
                return self.playlist_handler(query, self.calls["playlist"])
            return 200, {"items": []}
        raise AssertionError(f"URL inattendue : {url}")


def small_config(**overrides):
    base = dict(search_budget=3, target_size=100, unit_budget=100,
                max_results_per_page=50, pages_per_query=3,
                min_new_unique_per_page=5,
                previous_catalog_url="", previous_state_url="")
    base.update(overrides)
    return gc.GeneratorConfig(**base)


def generate(transport, *, previous=(), config=None, trusted=(), blocked=(),
             state=None):
    return gc.generate_catalog(
        api_key=FAKE_KEY, transport=transport, trusted_channels=trusted,
        blocked_channels=blocked, config=config or small_config(),
        previous_videos=list(previous), previous_state=state, now=NOW)


def classify_kwargs(**overrides):
    base = dict(title="Comptine douce", channel_title="Chaîne Fixture",
                channel_id="UCfixture00000000000001", duration_seconds=45,
                embeddable=True, made_for_kids=True)
    base.update(overrides)
    return base


class ClassificationTests(unittest.TestCase):
    """Règles prudentes inchangées depuis V04."""

    def test_auto_made_for_kids(self):
        result = gc.classify(**classify_kwargs())
        self.assertEqual(("auto", "auto_made_for_kids"), (result.decision, result.reason))

    def test_auto_trusted_channel_by_id_and_name(self):
        by_id = gc.classify(**classify_kwargs(
            made_for_kids=False,
            trusted_channels=[{"channelId": "UCfixture00000000000001"}]))
        self.assertEqual("auto_trusted_channel", by_id.reason)
        by_name = gc.classify(**classify_kwargs(
            made_for_kids=None, trusted_channels=[{"name": "chaîne fixture"}]))
        self.assertEqual("auto", by_name.decision)

    def test_review_not_made_for_kids_and_unknown(self):
        self.assertEqual("review_not_made_for_kids",
                         gc.classify(**classify_kwargs(made_for_kids=False)).reason)
        self.assertEqual("review_made_for_kids_unknown",
                         gc.classify(**classify_kwargs(made_for_kids=None)).reason)

    def test_review_ambiguous_and_duration(self):
        self.assertEqual("review_ambiguous_signal",
                         gc.classify(**classify_kwargs(title="Prank rigolo")).reason)
        self.assertEqual("review_duration_unknown",
                         gc.classify(**classify_kwargs(duration_seconds=None)).reason)
        self.assertEqual("review_duration_too_long",
                         gc.classify(**classify_kwargs(duration_seconds=181)).reason)

    def test_exclude_inappropriate_fr_en_ar(self):
        for title in ("Horreur dans la nuit", "Scary horror story", "قصة رعب"):
            with self.subTest(title=title):
                self.assertEqual("exclude",
                                 gc.classify(**classify_kwargs(title=title)).decision)

    def test_exclude_blocked_and_not_embeddable(self):
        blocked = gc.classify(**classify_kwargs(
            blocked_channels=[{"channelId": "UCfixture00000000000001"}]))
        self.assertEqual("excluded_blocked_channel", blocked.reason)
        self.assertEqual("excluded_not_embeddable",
                         gc.classify(**classify_kwargs(embeddable=False)).reason)
        self.assertEqual("excluded_embeddable_unknown",
                         gc.classify(**classify_kwargs(embeddable=None)).reason)

    def test_no_false_positive_on_substring(self):
        self.assertEqual("auto", gc.classify(
            **classify_kwargs(title="Les animaux de Essex")).decision)

    def test_age_brackets_prudent(self):
        toddler = gc.age_brackets(title="Comptine pour tout-petits",
                                  channel_title="X", category="musique",
                                  duration_seconds=45, classification="auto")
        self.assertEqual(["2-4", "5-7", "8-12"], toddler)
        review = gc.age_brackets(title="Comptine pour tout-petits",
                                 channel_title="X", category="musique",
                                 duration_seconds=45, classification="review")
        self.assertNotIn("2-4", review)
        older = gc.age_brackets(title="Expérience de chimie", channel_title="X",
                                category="sciences", duration_seconds=60,
                                classification="review")
        self.assertEqual(["8-12"], older)


class ConfigAndUrlTests(unittest.TestCase):
    def test_parse_iso_duration(self):
        self.assertEqual(45, gc.parse_iso_duration_seconds("PT45S"))
        self.assertEqual(90, gc.parse_iso_duration_seconds("PT1M30S"))
        self.assertIsNone(gc.parse_iso_duration_seconds("PT"))
        self.assertIsNone(gc.parse_iso_duration_seconds(None))

    def test_config_defaults_and_hard_caps(self):
        config = gc.config_from_env({})
        self.assertEqual(90, config.search_budget)
        self.assertEqual(5000, config.target_size)
        self.assertEqual(1000, config.unit_budget)
        self.assertEqual(50, config.max_results_per_page)
        capped = gc.config_from_env({
            "SEARCH_BUDGET_PER_DAY": "150", "TARGET_CATALOG_SIZE": "9999",
            "UNIT_BUDGET_PER_DAY": "99999", "MAX_RESULTS_PER_PAGE": "80"})
        self.assertEqual(100, capped.search_budget)
        self.assertEqual(5000, capped.target_size)
        self.assertEqual(10000, capped.unit_budget)
        self.assertEqual(50, capped.max_results_per_page)
        self.assertIn("search_budget_clamped_to_100", capped.warnings)

    def test_config_invalid_value_raises(self):
        with self.assertRaises(ValueError):
            gc.config_from_env({"SEARCH_BUDGET_PER_DAY": "beaucoup"})

    def test_config_previous_url_none_disables(self):
        config = gc.config_from_env({"PREVIOUS_CATALOG_URL": "none"})
        self.assertEqual("", config.previous_catalog_url)
        self.assertEqual(gc.DEFAULT_PREVIOUS_STATE_URL, config.previous_state_url)

    def test_search_url_parameters_and_pagination(self):
        url = gc.build_search_url("animaux", "ar", 50, query="حيوانات للأطفال",
                                  page_token="TOKEN2", order="date",
                                  published_after="2026-06-01T00:00:00Z")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(["strict"], query["safeSearch"])
        self.assertEqual(["true"], query["videoEmbeddable"])
        self.assertEqual(["short"], query["videoDuration"])
        self.assertEqual(["ar"], query["relevanceLanguage"])
        self.assertEqual(["50"], query["maxResults"])
        self.assertEqual(["TOKEN2"], query["pageToken"])
        self.assertEqual(["date"], query["order"])
        self.assertNotIn(FAKE_KEY, url)

    def test_query_variants_rotate(self):
        queries = {gc.build_search_query("animaux", "fr", "2-4", variant=v)
                   for v in range(3)}
        self.assertEqual(3, len(queries))
        self.assertTrue(all("tout-petits" in q for q in queries))
        ar = gc.build_search_query("musique", "ar", "5-7", variant=0)
        self.assertIn("للأطفال", ar)


class PlanTests(unittest.TestCase):
    def test_plan_has_63_combos(self):
        plan = gc.build_plan([], 5000, 0, NOW)
        self.assertEqual(63, len(plan))
        self.assertEqual(63, len({(c.category, c.language, c.age) for c in plan}))
        self.assertTrue(all(c.deficit == 1.0 for c in plan))

    def test_plan_prioritises_deficit_cells(self):
        retained = [previous_video(f"v{i:03d}", category="animaux",
                                   language="fr") for i in range(100)]
        plan = gc.build_plan(retained, 5000, 0, NOW)
        self.assertNotEqual(("animaux", "fr"),
                            (plan[0].category, plan[0].language))
        saturated = [c for c in plan if c.category == "animaux"
                     and c.language == "fr"]
        self.assertTrue(all(c.deficit == 0.0 for c in saturated))
        self.assertEqual(1.0, plan[0].deficit)

    def test_plan_rotation_tie_break(self):
        plan = gc.build_plan([], 5000, 10, NOW)
        self.assertEqual(10, plan[0].index)
        plan0 = gc.build_plan([], 5000, 0, NOW)
        self.assertEqual(0, plan0[0].index)


class FusionValidationTests(unittest.TestCase):
    def test_fusion_previous_and_new_dedupe_and_merge_categories(self):
        previous = [previous_video("prev0000001")]
        items = {"prev0000001": video_item("prev0000001"),
                 "new00000001": video_item("new00000001"),
                 "new00000002": video_item("new00000002", made_for_kids=False)}

        def search(query, call):
            if call == 1:
                return 200, {"items": [search_item("prev0000001"),
                                       search_item("new00000001"),
                                       search_item("new00000001"),
                                       search_item("new00000002")]}
            return 200, {"items": []}

        transport = FakeTransport(search_handler=search, video_items=items)
        catalog, stats, state = generate(transport, previous=previous)
        self.assertEqual(3, stats["total"])
        self.assertEqual(1, stats["previousTotal"])
        self.assertEqual(2, stats["newVideos"])
        self.assertEqual(1, stats["duplicatesDiscarded"])
        self.assertEqual(1, stats["alreadyInCatalog"])
        self.assertEqual({"total": 3, "auto": 2, "review": 1}, catalog["counts"])
        by_id = {v["videoId"]: v for v in catalog["videos"]}
        # La vidéo conservée redécouverte sous une autre catégorie fusionne.
        self.assertIn("animaux", by_id["prev0000001"]["categories"])
        self.assertGreaterEqual(len(by_id["prev0000001"]["categories"]), 1)
        self.assertEqual("review", by_id["new00000002"]["classification"])
        # Zéro doublon.
        self.assertEqual(3, len({v["videoId"] for v in catalog["videos"]}))
        # Clé en en-tête uniquement.
        self.assertTrue(all(h["X-Goog-Api-Key"] == FAKE_KEY
                            for h in transport.headers))
        self.assertTrue(all(FAKE_KEY not in u for u in transport.urls))

    def test_validation_removes_deleted_not_embeddable_blocked(self):
        previous = [previous_video("keep0000001"), previous_video("gone0000001"),
                    previous_video("noemb000001"), previous_video("block000001")]
        items = {
            "keep0000001": video_item("keep0000001"),
            # gone0000001 absent de videos.list : supprimée/privée.
            "noemb000001": video_item("noemb000001", embeddable=False),
            "block000001": video_item(
                "block000001", channel_id="UCblocked0000000000001",
                channel_title="Chaîne Bloquée"),
        }
        transport = FakeTransport(video_items=items)
        catalog, stats, _ = generate(
            transport, previous=previous,
            config=small_config(search_budget=0),
            blocked=[{"channelId": "UCblocked0000000000001"}])
        self.assertEqual(1, stats["total"])
        self.assertEqual(3, stats["removedVideos"])
        self.assertEqual("keep0000001", catalog["videos"][0]["videoId"])

    def test_reclassification_auto_to_review_and_back(self):
        previous = [previous_video("down0000001", classification="auto"),
                    previous_video("up000000001", classification="review")]
        items = {"down0000001": video_item("down0000001", made_for_kids=False),
                 "up000000001": video_item("up000000001", made_for_kids=True)}
        transport = FakeTransport(video_items=items)
        catalog, stats, _ = generate(transport, previous=previous,
                                     config=small_config(search_budget=0))
        by_id = {v["videoId"]: v for v in catalog["videos"]}
        self.assertEqual("review", by_id["down0000001"]["classification"])
        self.assertNotIn("2-4", by_id["down0000001"]["ageBrackets"])
        self.assertEqual("auto", by_id["up000000001"]["classification"])
        self.assertEqual(2, stats["reclassified"])

    def test_metadata_refreshed_from_videos_list(self):
        previous = [previous_video("prev0000001", title="Ancien titre")]
        items = {"prev0000001": video_item("prev0000001",
                                           title="Nouveau titre comptine")}
        transport = FakeTransport(video_items=items)
        catalog, _, _ = generate(transport, previous=previous,
                                 config=small_config(search_budget=0))
        self.assertEqual("Nouveau titre comptine", catalog["videos"][0]["title"])
        self.assertEqual(catalog["generatedAt"],
                         catalog["meta"]["metadataRefreshedAt"])


class DiscoveryTests(unittest.TestCase):
    def test_search_budget_never_exceeded_and_rotation_advances(self):
        transport = FakeTransport(
            video_items={"new00000001": video_item("new00000001")},
            search_handler=lambda q, c: (200, {"items": [search_item("new00000001")]}))
        catalog, stats, state = generate(
            transport, config=small_config(search_budget=5),
            state={"rotationIndex": 10, "runCount": 3,
                   "cumulative": {"searches": 100}, "firstSeen": {}})
        self.assertEqual(5, transport.calls["search"])
        self.assertEqual(5, stats["searches"])
        self.assertEqual(5, stats["combosCovered"])
        self.assertEqual(15, state["rotationIndex"])
        self.assertEqual(4, state["runCount"])
        self.assertEqual(105, state["cumulative"]["searches"])

    def test_pagination_with_page_token_after_first_pass(self):
        items = {f"page{i:07d}": video_item(f"page{i:07d}") for i in range(12)}

        def search(query, call):
            if "pageToken" in query:
                return 200, {"items": [search_item(f"page{i:07d}")
                                       for i in range(6, 12)]}
            if call == 1:
                return 200, {"items": [search_item(f"page{i:07d}")
                                       for i in range(6)],
                             "nextPageToken": "TOKEN2"}
            return 200, {"items": []}

        transport = FakeTransport(search_handler=search, video_items=items)
        catalog, stats, _ = generate(
            transport, config=small_config(search_budget=65))
        self.assertEqual(64, transport.calls["search"])  # 63 + 1 page suivante
        self.assertEqual(63, stats["combosCovered"])
        self.assertEqual(12, stats["total"])
        self.assertTrue(any("pageToken=TOKEN2" in u for u in transport.urls))

    def test_pagination_stops_on_low_yield(self):
        items = {"low00000001": video_item("low00000001"),
                 "low00000002": video_item("low00000002")}

        def search(query, call):
            if call == 1:
                return 200, {"items": [search_item("low00000001"),
                                       search_item("low00000002")],
                             "nextPageToken": "TOKEN2"}
            return 200, {"items": []}

        transport = FakeTransport(search_handler=search, video_items=items)
        catalog, stats, _ = generate(
            transport, config=small_config(search_budget=90,
                                           min_new_unique_per_page=5))
        self.assertEqual(63, transport.calls["search"])  # pas de page 2
        self.assertEqual(2, stats["total"])

    def test_trusted_channel_uploads_first_and_paginated(self):
        trusted = [{"channelId": "UCtrust000000000000001",
                    "name": "Chaîne Approuvée", "category": "musique",
                    "language": "fr", "ageBrackets": ["2-4", "5-7"]}]

        def channels(query, call):
            return 200, {"items": [{
                "id": "UCtrust000000000000001",
                "snippet": {"title": "Chaîne Approuvée"},
                "contentDetails": {"relatedPlaylists": {"uploads": "UUtrust"}},
            }]}

        def playlist(query, call):
            if "pageToken" in query:
                return 200, {"items": [
                    {"snippet": snippet("trust000003"),
                     "contentDetails": {"videoId": "trust000003"}}]}
            return 200, {"items": [
                {"snippet": snippet("trust000001"),
                 "contentDetails": {"videoId": "trust000001"}},
                {"snippet": snippet("trust000002"),
                 "contentDetails": {"videoId": "trust000002"}}],
                "nextPageToken": "P2"}

        items = {f"trust00000{i}": video_item(
            f"trust00000{i}", made_for_kids=False,
            channel_id="UCtrust000000000000001",
            channel_title="Chaîne Approuvée") for i in (1, 2, 3)}
        transport = FakeTransport(video_items=items, channels_handler=channels,
                                  playlist_handler=playlist)
        catalog, stats, _ = generate(
            transport, config=small_config(search_budget=0), trusted=trusted)
        self.assertEqual(3, stats["total"])
        self.assertEqual(3, stats["trustedCandidates"])
        self.assertEqual(1, transport.calls["channels"])
        self.assertEqual(2, transport.calls["playlist"])
        # madeForKids=False mais chaîne approuvée -> auto, catégorie déclarée.
        self.assertTrue(all(v["classification"] == "auto"
                            and v["category"] == "musique"
                            and v["language"] == "fr"
                            for v in catalog["videos"]))


class QuotaAndFailureTests(unittest.TestCase):
    def test_search_quota_publishes_valid_partial_merge(self):
        previous = [previous_video("prev0000001")]
        items = {"prev0000001": video_item("prev0000001"),
                 "new00000001": video_item("new00000001")}

        def search(query, call):
            if call == 1:
                return 200, {"items": [search_item("new00000001")]}
            return 403, {"error": {"errors": [{"reason": "quotaExceeded"}]}}

        transport = FakeTransport(search_handler=search, video_items=items)
        catalog, stats, state = generate(
            transport, previous=previous,
            config=small_config(search_budget=90))
        self.assertEqual(2, stats["total"])  # ancien validé + nouveauté
        self.assertTrue(stats["partial"])
        self.assertTrue(stats["quotaExceeded"])
        self.assertTrue(catalog["meta"]["partial"])
        self.assertIn("search_quota_exceeded", stats["warnings"])
        summary = gc.build_step_summary(catalog, stats)
        self.assertIn("Quota YouTube atteint", summary)
        self.assertIn("2 / 100", summary)

    def test_existing_validation_quota_raises_no_publish(self):
        transport = FakeTransport(fail=(403, {"error": {"errors": [
            {"reason": "quotaExceeded"}]}}))
        with self.assertRaises(gc.YouTubeError) as ctx:
            generate(transport, previous=[previous_video("prev0000001")])
        self.assertEqual("youtube_quota_exceeded", ctx.exception.code)

    def test_invalid_key_raises_even_in_discovery(self):
        transport = FakeTransport(
            fail=(400, {"error": {"errors": [{"reason": "keyInvalid"}]}}))
        with self.assertRaises(gc.YouTubeError) as ctx:
            generate(transport)
        self.assertEqual("youtube_api_key_invalid", ctx.exception.code)

    def test_unit_budget_too_low_for_existing_validation(self):
        previous = [previous_video(f"v{i:010d}") for i in range(100)]
        transport = FakeTransport()
        with self.assertRaises(gc.YouTubeError) as ctx:
            generate(transport, previous=previous,
                     config=small_config(unit_budget=1))
        self.assertEqual("unit_budget_too_low_for_validation", ctx.exception.code)
        self.assertEqual(0, transport.calls["videos"])  # aucun appel gaspillé

    def test_anti_regression_rules(self):
        self.assertTrue(gc.anti_regression_ok(200, 210, 5, 0, 0.20))
        # Chute expliquée par suppressions validées : autorisée.
        self.assertTrue(gc.anti_regression_ok(200, 100, 100, 0, 0.20))
        # Chute inexpliquée au-delà du seuil : refusée.
        self.assertFalse(gc.anti_regression_ok(200, 100, 0, 0, 0.20))
        # Vide ne remplace jamais un catalogue non vide.
        self.assertFalse(gc.anti_regression_ok(200, 0, 200, 0, 0.20))
        self.assertTrue(gc.anti_regression_ok(0, 5, 0, 0, 0.20))


class PruneAndStateTests(unittest.TestCase):
    def test_prune_keeps_auto_trusted_recent_balanced(self):
        def video(vid, classification, category, published, channel="UCx"):
            v = previous_video(vid, category=category,
                               classification=classification)
            v["publishedAt"] = published
            v["channelId"] = channel
            v["categories"] = [category]
            v["languages"] = ["fr"]
            return v

        videos = [
            video("reviewOld01", "review", "animaux", "2020-01-01T00:00:00Z"),
            video("reviewOld02", "review", "animaux", "2020-06-01T00:00:00Z"),
            video("autoRecent1", "auto", "animaux", "2026-12-01T00:00:00Z"),
            video("autoTrust01", "auto", "musique", "2025-01-01T00:00:00Z",
                  channel="UCtrust000000000000001"),
        ]
        kept, pruned = gc.prune_to_target(
            videos, 2, [{"channelId": "UCtrust000000000000001"}], {})
        self.assertEqual(2, pruned)
        self.assertEqual({"autoRecent1", "autoTrust01"},
                         {v["videoId"] for v in kept})

    def test_state_first_seen_preserved_and_new_added(self):
        previous = [previous_video("prev0000001")]
        items = {"prev0000001": video_item("prev0000001"),
                 "new00000001": video_item("new00000001")}
        transport = FakeTransport(
            video_items=items,
            search_handler=lambda q, c: (200, {"items": [search_item("new00000001")]}
                                         if c == 1 else {"items": []}))
        catalog, stats, state = generate(
            transport, previous=previous,
            state={"rotationIndex": 0, "runCount": 1,
                   "firstSeen": {"prev0000001": "2026-12-26"},
                   "cumulative": {}})
        self.assertEqual("2026-12-26", state["firstSeen"]["prev0000001"])
        self.assertEqual("2026-12-27", state["firstSeen"]["new00000001"])
        self.assertEqual(2, state["runCount"])

    def test_previous_sources_merge_local_and_remote(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "catalog.json"
            local.write_text(json.dumps(
                {"videos": [previous_video("local000001")]}), encoding="utf-8")
            remote = {"videos": [previous_video("remote00001"),
                                 previous_video("local000001",
                                                category="musique")]}
            sources, warnings, unreadable = gc.load_previous_sources(
                local, "https://example.invalid/catalog.json",
                fetch=lambda url: (200, remote))
            videos, _meta = gc.merge_previous_catalogs(sources)
            self.assertFalse(unreadable)
            self.assertEqual(2, len(videos))
            by_id = {v["videoId"]: v for v in videos}
            self.assertEqual({"animaux", "musique"},
                             set(by_id["local000001"]["categories"]))

    def test_previous_remote_failure_with_local_ok_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "catalog.json"
            local.write_text(json.dumps(
                {"videos": [previous_video("local000001")]}), encoding="utf-8")

            def failing_fetch(url):
                raise OSError("réseau simulé")

            sources, warnings, unreadable = gc.load_previous_sources(
                local, "https://example.invalid/catalog.json",
                fetch=failing_fetch)
            videos, _ = gc.merge_previous_catalogs(sources)
            self.assertEqual(1, len(videos))
            self.assertIn("previous_remote_unreachable", warnings)


class SchemaAndSummaryTests(unittest.TestCase):
    def test_catalog_schema_meta_and_distribution(self):
        items = {"new00000001": video_item("new00000001")}
        transport = FakeTransport(
            video_items=items,
            search_handler=lambda q, c: (200, {"items": [search_item("new00000001")]}
                                         if c == 1 else {"items": []}))
        catalog, stats, state = generate(transport)
        self.assertEqual(1, catalog["schemaVersion"])
        self.assertEqual(catalog["generatedAt"], catalog["generated_at"])
        self.assertFalse(catalog["stale"])
        expected_video_keys = {
            "videoId", "title", "channelId", "channelTitle", "category",
            "language", "categories", "languages", "ageBrackets",
            "durationSeconds", "madeForKids", "embeddable", "thumbnailUrl",
            "publishedAt", "classification", "reason",
        }
        self.assertEqual(expected_video_keys, set(catalog["videos"][0]))
        meta = catalog["meta"]
        for key in ("generatorVersion", "targetCatalogSize", "progressPercent",
                    "partial", "quotaExceeded", "warnings", "previousTotal",
                    "newVideos", "removedVideos", "replacedVideos",
                    "prunedVideos", "duplicatesDiscarded", "alreadyInCatalog",
                    "excluded", "searchesUsed", "searchBudget",
                    "combosCovered", "combosTotal", "unitsUsedEstimate",
                    "unitBudget", "validatedExisting", "metadataRefreshedAt",
                    "rotationIndex", "distribution"):
            self.assertIn(key, meta)
        dist = meta["distribution"]
        self.assertEqual(stats["total"], sum(dist["categories"].values()))
        self.assertEqual(stats["total"], sum(dist["languages"].values()))
        summary = gc.build_step_summary(catalog, stats)
        self.assertIn("Vidéos uniques", summary)
        self.assertIn("search.list", summary)

    def test_shipped_config_lists_are_empty(self):
        root = Path(__file__).resolve().parent.parent
        self.assertEqual([], gc.load_channel_list(root / "config",
                                                  "trusted_channels.json"))
        self.assertEqual([], gc.load_channel_list(root / "config",
                                                  "blocked_channels.json"))


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name) / "docs" / "catalog.json"
        self.state_output = Path(self.tmp.name) / "docs" / "state.json"
        self.output.parent.mkdir(parents=True)
        self.previous = json.dumps(
            {"videos": [previous_video("prev0000001")]}) + "\n"
        self.output.write_text(self.previous, encoding="utf-8")
        self.argv = ["--output", str(self.output),
                     "--state-output", str(self.state_output),
                     "--config-dir", str(Path(self.tmp.name) / "config")]
        self.env = {"YOUTUBE_API_KEY": FAKE_KEY,
                    "PREVIOUS_CATALOG_URL": "none",
                    "PREVIOUS_STATE_URL": "none",
                    "SEARCH_BUDGET_PER_DAY": "3"}

    def assert_preserved(self):
        self.assertEqual(self.previous, self.output.read_text(encoding="utf-8"))
        self.assertFalse(self.state_output.exists())

    def test_missing_key_preserves_catalog(self):
        code = gc.main(self.argv, env={}, transport=FakeTransport(),
                       fetch_transport=lambda url: (404, None))
        self.assertEqual(2, code)
        self.assert_preserved()

    def test_validation_quota_preserves_catalog(self):
        transport = FakeTransport(fail=(403, {"error": {"errors": [
            {"reason": "quotaExceeded"}]}}))
        code = gc.main(self.argv, env=self.env, transport=transport,
                       fetch_transport=lambda url: (404, None))
        self.assertEqual(1, code)
        self.assert_preserved()

    def test_unreadable_local_without_remote_preserves(self):
        self.output.write_text("{json cassé", encoding="utf-8")
        code = gc.main(self.argv, env=self.env, transport=FakeTransport(),
                       fetch_transport=lambda url: (404, None))
        self.assertEqual(1, code)
        self.assertEqual("{json cassé", self.output.read_text(encoding="utf-8"))

    def test_success_writes_catalog_state_and_summary(self):
        items = {"prev0000001": video_item("prev0000001"),
                 "new00000001": video_item("new00000001")}
        transport = FakeTransport(
            video_items=items,
            search_handler=lambda q, c: (200, {"items": [search_item("new00000001")]}
                                         if c == 1 else {"items": []}))
        summary_file = Path(self.tmp.name) / "summary.md"
        env = dict(self.env, GITHUB_STEP_SUMMARY=str(summary_file))
        code = gc.main(self.argv, env=env, transport=transport,
                       fetch_transport=lambda url: (404, None))
        self.assertEqual(0, code)
        catalog = json.loads(self.output.read_text(encoding="utf-8"))
        state = json.loads(self.state_output.read_text(encoding="utf-8"))
        self.assertEqual(2, catalog["counts"]["total"])
        self.assertEqual(1, state["runCount"])
        self.assertIn("prev0000001", state["firstSeen"])
        self.assertIn("Vidéos uniques : 2", summary_file.read_text(encoding="utf-8"))
        # JSON compact : une seule ligne.
        self.assertEqual(1, len(self.output.read_text(encoding="utf-8").strip().splitlines()))


class Simulation5000Tests(unittest.TestCase):
    """Simulation synthétique 5 000 vidéos, transport simulé uniquement.
    Aucun appel YouTube réel."""

    def test_synthetic_5000_merge_prune_size_and_time(self):
        previous = [previous_video(f"prev{i:07d}") for i in range(1000)]
        search_counter = {"n": 0}

        def search(query, call):
            # 50 vidéos uniques par page, jamais de doublon.
            start = search_counter["n"] * 50
            search_counter["n"] += 1
            return 200, {"items": [search_item(f"new{start + i:08d}")
                                   for i in range(50)],
                         "nextPageToken": "NEXT"}

        def videos_for(ids):
            return {vid: video_item(vid) for vid in ids}

        class SimTransport(FakeTransport):
            def __call__(self, url, headers, timeout):
                if "/videos?" in url:
                    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                    wanted = (query.get("id") or [""])[0].split(",")
                    self.video_items = videos_for(wanted)
                return super().__call__(url, headers, timeout)

        transport = SimTransport(search_handler=search)
        config = gc.GeneratorConfig(
            search_budget=90, target_size=5000, unit_budget=1000,
            previous_catalog_url="", previous_state_url="")
        started = time.monotonic()
        catalog, stats, state = gc.generate_catalog(
            api_key=FAKE_KEY, transport=transport, config=config,
            previous_videos=previous, now=NOW)
        elapsed = time.monotonic() - started
        payload = json.dumps(catalog, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
        print(f"\n[simulation 5000] temps={elapsed:.2f}s "
              f"taille_json={len(payload)} octets "
              f"recherches={stats['searches']} unités={stats['unitsUsedEstimate']}")
        self.assertEqual(5000, stats["total"])
        self.assertEqual(90, stats["searches"])  # 63 + 27 pages suivantes
        self.assertEqual(63, stats["combosCovered"])
        # Validation : 1000 anciennes (20) + 4500 nouvelles (90) = 110 unités.
        self.assertEqual(110, stats["unitsUsedEstimate"])
        self.assertEqual(500, stats["prunedVideos"])  # 5500 -> plafond 5000
        self.assertEqual(5000, len({v["videoId"] for v in catalog["videos"]}))
        self.assertLess(len(payload), 4_000_000)
        self.assertLess(elapsed, 60)


if __name__ == "__main__":
    unittest.main()
