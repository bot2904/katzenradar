import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from catwatch.__main__ import render
from catwatch.catalog import AllSourcesFailed, cards_for, load_state, refresh, save_state
from catwatch.sources import Listing, Source, SourceError

START = datetime(2026, 6, 1, 7, tzinfo=UTC)
IMAGE = "https://photos.example/luna.jpg"


def source(key, result):
    def fetch(reader, url):
        if isinstance(result, Exception):
            raise result
        return result
    return Source(key, key.title(), f"https://{key}.example/", fetch)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.state = {"version": 1, "history": {}, "snapshots": {}}
        self.luna = Listing("Luna", "https://cats.example/luna")

    def run_at(self, sources, now=START):
        self.state, statuses = refresh(tuple(sources), self.state, now)
        return cards_for(self.state, statuses, now), statuses

    def test_persistence_when_a_cat_disappears_and_returns(self):
        cards, _ = self.run_at([source("cats", [self.luna])])
        self.assertTrue(cards[0]["recent"])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            save_state(path, self.state)
            self.state = load_state(path)
        self.assertEqual(self.run_at(
            [source("cats", [])], START + timedelta(days=1))[0], [])
        cards, _ = self.run_at(
            [source("cats", [self.luna])], START + timedelta(days=9))
        self.assertEqual(cards[0]["first_seen"], START.isoformat())
        self.assertFalse(cards[0]["recent"])

    def test_failed_source_is_stale_and_total_failure_raises(self):
        failure = source("cats", SourceError("Changed HTML"))
        self.run_at([source("cats", [self.luna])])
        with self.assertLogs("catwatch.catalog", level="ERROR"):
            cards, statuses = self.run_at(
                [failure, source("other", [])], START + timedelta(days=1))
            self.assertTrue(cards[0]["stale"])
            self.assertFalse(cards[0]["recent"])
            self.assertEqual(statuses[0]["last_ok"], START.isoformat())
            self.assertEqual(statuses[0]["status"], "stale")
            with self.assertRaises(AllSourcesFailed):
                self.run_at([failure])

    def test_first_run_failure_is_not_counted_as_empty_success(self):
        with self.assertLogs("catwatch.catalog", level="ERROR"):
            _, statuses = self.run_at(
                [source("cats", SourceError("Oops")), source("other", [])])
        self.assertEqual(statuses[0]["status"], "failed")
        self.assertIsNone(statuses[0]["last_ok"])

    def test_deduplication_by_listing_or_photo_but_not_just_name(self):
        luna = Listing("Luna", self.luna.url, [IMAGE])
        duplicate = Listing(
            "Luna", "https://other.example/luna", [IMAGE], breed="EKH")
        same_link = Listing("Luna", self.luna.url + "/")
        distinct = Listing("Luna", "https://other.example/another-luna",
                           ["https://photos.example/different.jpg"])
        cards, _ = self.run_at(
            [source("cats", [luna, same_link]), source("other", [duplicate, distinct])])
        merged, single = sorted(cards, key=lambda card: -len(card["links"]))
        self.assertEqual(len(merged["links"]), 2)
        self.assertEqual(merged["breed"], "EKH")
        self.assertEqual(len(single["links"]), 1)

    def test_sos_bonded_pair_has_both_links(self):
        facts = {"Ort": "Graz"}
        a = Listing("Pepper & Salt", "https://soskatze.at/node/2", facts=facts)
        b = Listing("Salt & Pepper", "https://soskatze.at/node/1", facts=facts)
        cards, _ = self.run_at([source("sos", [a, b])])
        self.assertEqual(len(cards), 1)
        self.assertEqual(len(cards[0]["links"]), 2)

    def test_inline_listings_sharing_the_index_url_stay_separate(self):
        a = Listing("Luna", "https://cats.example/",
                    source_id="luna", shared_url=True)
        b = Listing("Momo", a.url, source_id="momo", shared_url=True)
        cards, _ = self.run_at([source("cats", [a, b])])
        self.assertEqual(len(cards), 2)

    def test_render_escapes_upstream_content_and_can_disable_photos(self):
        cat = Listing("<script>bad()</script>", self.luna.url, [IMAGE])
        cards, statuses = self.run_at([source("cats", [cat])])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            render(out, cards, statuses, START, photos=False)
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")
            self.assertEqual(page.select_one(
                "article h3").get_text(), cat.name)
            self.assertFalse(page.select("article img, article script"))
            self.assertTrue((out / "filter.js").exists())
            self.assertTrue((out / "site.css").exists())
            self.assertFalse((out / "state.json").exists())
