import json
import tempfile
import unittest
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from catwatch.__main__ import render
from catwatch.catalog import AllSourcesFailed, archive_for, cards_for, load_state, refresh, save_state
from catwatch.sources import SOURCES, Listing, Source, SourceError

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
        previous = self.state
        self.state, statuses = refresh(tuple(sources), previous, now)
        cards = cards_for(self.state, statuses, now)
        self.state["archive"] = archive_for(previous, cards, statuses, now)
        return cards, statuses

    def test_persistence_when_a_cat_disappears_and_returns(self):
        cards, _ = self.run_at([source("cats", [self.luna])])
        self.assertTrue(cards[0]["recent"])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            save_state(path, self.state)
            self.state = load_state(path)
        self.assertEqual(self.run_at(
            [source("cats", [])], START + timedelta(days=1))[0], [])
        self.assertEqual(len(self.state["archive"]), 1)
        cards, _ = self.run_at(
            [source("cats", [self.luna])], START + timedelta(days=9))
        self.assertEqual(cards[0]["first_seen"], START.isoformat())
        self.assertEqual(self.state["archive"], [])
        self.assertFalse(cards[0]["recent"])

        again = START + timedelta(days=10)
        self.run_at([source("cats", [])], again)
        entry, = self.state["archive"]
        self.assertEqual(entry["disappeared_at"], again.isoformat())

    def test_archive_survives_reload_and_sorts_by_first_missing_refresh(self):
        momo = Listing("Momo", "https://cats.example/momo")
        self.run_at([source("cats", [self.luna, momo])])
        first = START + timedelta(days=1)
        self.run_at([source("cats", [momo])], first)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            save_state(path, self.state)
            self.state = load_state(path)
        second = START + timedelta(days=2)
        self.run_at([source("cats", [])], second)
        self.run_at([source("cats", [])], START + timedelta(days=3))
        self.assertEqual([(cat["name"], cat["disappeared_at"]) for cat in self.state["archive"]],
                         [("Momo", second.isoformat()), ("Luna", first.isoformat())])

    def test_archive_starts_from_legacy_snapshot_without_removal_history(self):
        self.run_at([source("cats", [self.luna])])
        del self.state["archive"]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            save_state(path, self.state)
            self.state = load_state(path)
        self.assertEqual(self.state["archive"], [])
        self.run_at([source("cats", [])], START + timedelta(days=1))
        self.assertEqual([entry["name"]
                         for entry in self.state["archive"]], ["Luna"])

    def test_cross_posted_listing_is_not_archived_until_all_sources_drop_it(self):
        luna = Listing("Luna", self.luna.url, [IMAGE])
        duplicate = Listing("Luna", "https://other.example/luna", [IMAGE])
        self.run_at([source("cats", [luna]), source("other", [duplicate])])
        self.run_at([source("cats", []), source(
            "other", [duplicate])], START + timedelta(days=1))
        self.assertEqual(self.state["archive"], [])
        self.run_at([source("cats", []), source("other", [])],
                    START + timedelta(days=2))
        self.assertEqual([entry["name"]
                         for entry in self.state["archive"]], ["Luna"])
        self.run_at([source("cats", [luna]), source("other", [])],
                    START + timedelta(days=3))
        self.assertEqual(self.state["archive"], [])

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
            self.assertEqual(self.state["archive"], [])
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

    def test_public_id_survives_reload_and_a_change_of_original_links(self):
        luna = Listing("Luna", self.luna.url, [IMAGE])
        duplicate = Listing("Luna", "https://aa.example/luna", [IMAGE])
        cards, _ = self.run_at([source("cats", [luna])])
        original_id = cards[0]["id"]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            save_state(path, self.state)
            self.state = load_state(path)
        cards, _ = self.run_at(
            [source("aa", [duplicate]), source("cats", [luna])])
        self.assertEqual([card["id"] for card in cards], [original_id])
        cards, _ = self.run_at([source("aa", [duplicate]), source("cats", [])])
        self.assertEqual([card["id"] for card in cards], [original_id])

    def test_public_ids_stay_unique_when_a_group_splits(self):
        duplicate_url = "https://other.example/luna"
        luna = Listing("Luna", self.luna.url, [IMAGE])
        duplicate = Listing("Luna", duplicate_url, [IMAGE])
        cards, _ = self.run_at(
            [source("cats", [luna]), source("other", [duplicate])])
        original_id = cards[0]["id"]
        now_distinct = Listing("Luna", duplicate_url)
        cards, _ = self.run_at(
            [source("cats", [luna]), source("other", [now_distinct])])
        split_ids = {card["id"] for card in cards}
        self.assertEqual(len(split_ids), 2)
        self.assertIn(original_id, split_ids)
        cards, _ = self.run_at(
            [source("other", [now_distinct]), source("cats", [luna])])
        self.assertEqual({card["id"] for card in cards}, split_ids)

    def test_location_defaults_apply_to_saved_snapshots_without_overriding_cross_posts(self):
        expected = {"graz": "Graz", "graz-extern": "Graz", "arche": "Graz",
                    "land": "Graz", "tiereck": None, "sos": None}
        snapshots = self.state["snapshots"]
        statuses = []
        for configured in SOURCES:
            if configured.key not in expected:
                continue
            key = configured.key
            status = "stale" if key == "land" else "ok"
            statuses.append({"source": configured, "status": status,
                             "last_ok": START.isoformat()})
            snapshots[key] = {"listings": [
                asdict(Listing(key, f"https://cats.example/{key}"))]}
        # A location on another active listing wins over the source default.
        cross_post = Listing("Momo", "https://cats.example/momo")
        snapshots["graz"]["listings"].append(asdict(cross_post))
        snapshots["sos"]["listings"].append(
            asdict(Listing("Momo", cross_post.url, facts={"Ort": "Gratkorn"})))
        expected["Momo"] = "Gratkorn"
        snapshots["arche"]["listings"].append(asdict(Listing(
            "Lili", "https://cats.example/lili", facts={"Ort": "Voitsberg"})))
        expected["Lili"] = "Voitsberg"

        cards = cards_for(self.state, statuses, START)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            render(out, cards, [], statuses, START, photos=False)
            feed = json.loads((out / "listings.json").read_text())
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")
        self.assertEqual({row["name"]: row["location"]
                         for row in feed["listings"]}, expected)
        self.assertEqual({row.h3.get_text(): row["data-location"] or None
                          for row in page.select("article[data-location]")}, expected)
        self.assertEqual([option["value"] for option in page.select("#location option")],
                         ["", "Gratkorn", "Graz", "Voitsberg"])

    def test_sos_bonded_pair_has_both_links(self):
        facts = {"Ort": "Graz"}
        a = Listing("Pepper & Salt", "https://soskatze.at/node/2",
                    sex="männlich", facts=facts)
        b = Listing("Salt & Pepper", "https://soskatze.at/node/1",
                    sex="weiblich", facts=facts)
        cards, _ = self.run_at([source("sos", [a, b])])
        self.assertEqual(len(cards), 1)
        self.assertEqual(len(cards[0]["links"]), 2)
        self.assertEqual(cards[0]["sex_categories"], ["kater", "kaetzin"])

    def test_inline_listings_sharing_the_index_url_stay_separate(self):
        a = Listing("Luna", "https://cats.example/",
                    source_id="luna", shared_url=True)
        b = Listing("Momo", a.url, source_id="momo", shared_url=True)
        cards, _ = self.run_at([source("cats", [a, b])])
        self.assertEqual(len(cards), 2)

    def test_render_sex_filter_categorizes_structured_labels(self):
        examples = [
            ("MÄNNLICH (kastriert)", "kater"),
            ("Kater", "kater"),
            ("weiblich", "kaetzin"),
            ("Kätzin", "kaetzin"),
            ("weiblich & männlich", "kater kaetzin"),
            ("w/m", "kater kaetzin"),
            ("unbekannt", ""),
            ("", ""),
        ]
        listings = [Listing(f"Katze {i}", f"https://cats.example/{i}",
                            sex=label, description="Lebt mit einem Kater.")
                    for i, (label, _) in enumerate(examples)]
        cards, statuses = self.run_at([source("cats", listings)])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            render(out, cards, [], statuses, START, photos=False)
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")
        options = [(option["value"], option.get_text())
                   for option in page.select("#sex option")]
        self.assertEqual(options, [("", "Alle"), ("kater", "Kater"),
                                   ("kaetzin", "Kätzin")])
        articles = {card.h3.get_text(): card for card in page.select("article")}
        for listing, (label, category) in zip(listings, examples, strict=True):
            article = articles[listing.name]
            self.assertEqual(article["data-sex"], category)
            if label:
                self.assertEqual(article.select_one(".traits li").get_text(),
                                 label)

    def test_health_badges_distinguish_disclosures_from_test_results(self):
        examples = [
            ("Lara ist FIP-positiv.", {}, ["FIP-positiv"]),
            ("Bei Adonis wurde FIP (Feline Infektiöse Peritonitis) positiv festgestellt.",
             {}, ["FIP-positiv"]),
            ("Aufgrund seiner FIP-positiven Diagnose gelten besondere Voraussetzungen.",
             {}, ["FIP-positiv"]),
            ("FIP-Status: positiv", {}, ["FIP-positiv"]),
            ("Er leidet immer wieder unter einer idiopathischen Blasenentzündung (FIC).",
             {}, ["FIC (Blasenentzündung)"]),
            ("Aktuell bekomme ich noch keine dauerhaften Medikamente sondern nur Nierendiätfutter.",
             {"Corona/FIP": "positiv", "FIV": "negativ"},
             ["Nierendiät", "Corona/FIP-Test: positiv"]),
            ("", {"Corona/FIP": "grenzwertig"},
             ["Corona/FIP-Test: grenzwertig"]),
            ("", {"FIV": "positiv", "FeLV": "POSITIV"},
             ["FIV-Test: positiv", "FeLV-Test: positiv"]),
            ("", {"Tests": "FIV: positiv; FeLV: negativ"},
             ["FIV-Test: positiv"]),
            ("Vermittlung zu einer bereits vorhandenen FIP-positiven Katze. "
             "Der FIC-Test war negativ. Er braucht kein Nierendiätfutter.",
             {"Tests": "FIV & FeLV neg.", "Corona/FIP": "nicht getestet"}, []),
            ("Corona / FIP-Status: positiv. Er ist nicht FIV-positiv.", {}, []),
        ]
        listings = [Listing(f"Katze {i}", f"https://cats.example/{i}",
                            sex="weiblich" if i == 0 else "",
                            age="7 Monate" if i == 0 else "",
                            description=description, facts=facts)
                    for i, (description, facts, _) in enumerate(examples)]
        cards, statuses = self.run_at([source("cats", listings)])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            render(out, cards, [], statuses, START, photos=False)
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")
        articles = {card.h3.get_text(): card for card in page.select("article")}
        for listing, (_, _, expected) in zip(listings, examples, strict=True):
            with self.subTest(name=listing.name):
                article = articles[listing.name]
                traits = [value for value in (
                    listing.sex, listing.age) if value]
                self.assertEqual([item.get_text() for item in article.select(".traits > li")],
                                 traits + expected)
                self.assertEqual([badge.get_text() for badge in
                                  article.select(".traits > .health-badge")], expected)
                self.assertIsNone(article.select_one(".card-heading .health-badge"))

    def test_health_badges_use_full_text_signals_and_ignore_stale_duplicates(self):
        primary = Listing("Luna", self.luna.url, [IMAGE])
        secondary = Listing("Luna", "https://other.example/luna", [IMAGE])
        secondary.set_description("Sie leidet unter FIC.", display="Hallo!")
        cards, statuses = self.run_at(
            [source("cats", [primary]), source("other", [secondary])])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            save_state(path, self.state)
            self.state = load_state(path)
        card, = cards_for(self.state, statuses, START)
        self.assertEqual(card["health_badges"], [
                         ("FIC (Blasenentzündung)", "condition")])
        with self.assertLogs("catwatch.catalog", level="ERROR"):
            cards, _ = self.run_at(
                [source("cats", [primary]), source("other", SourceError("Offline"))])
        self.assertEqual(cards[0]["health_badges"], [])

    def test_render_prefers_source_dates_without_changing_first_seen(self):
        published = Listing(
            "Momo", "https://cats.example/momo", published_on="2024-10-28")
        admitted = Listing("Lili", "https://cats.example/lili",
                           facts={"Aufnahmedatum": "2026-04-05"})
        invalid = Listing("Leo", "https://cats.example/leo",
                          facts={"Aufnahmedatum": "0000-00-00"})
        cards, statuses = self.run_at(
            [source("cats", [published, admitted, self.luna, invalid])])
        self.assertTrue(
            all(card["recent"] and card["first_seen"] == START.isoformat() for card in cards))
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            path = out / "state.json"
            save_state(path, self.state)
            now = START + timedelta(days=8)
            cards = cards_for(load_state(path), statuses, now)
            self.assertFalse(any(card["recent"] for card in cards))
            render(out, cards, [], statuses, now, photos=False)
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")

        articles = {card.h3.get_text(): card for card in page.select("article")}
        expected = {
            "Momo": ("Seite veröffentlicht am 28.10.2024", "2024-10-28"),
            "Lili": ("Aufgenommen am 05.04.2026", "2026-04-05"),
            "Luna": ("Erstmals gesehen am 01.06.2026", START.isoformat()),
            "Leo": ("Erstmals gesehen am 01.06.2026", START.isoformat()),
        }
        for name, (label, iso) in expected.items():
            with self.subTest(name=name):
                paragraph = articles[name].select_one(".date")
                self.assertEqual(paragraph.get_text(), label)
                self.assertEqual(paragraph.time["datetime"], iso)
        self.assertNotIn("Aufnahmedatum", articles["Lili"].get_text())
        self.assertEqual(articles["Lili"].select(".date time")[
                         1]["datetime"], START.isoformat())
        self.assertEqual(len(articles["Luna"].select(".date time")), 1)
        self.assertEqual(list(articles), ["Leo", "Luna", "Lili", "Momo"])

    def test_sort_uses_vienna_calendar_dates_and_keeps_stale_cards_last(self):
        published = Listing(
            "Zora", "https://cats.example/zora", published_on="2026-06-02")
        stale = Listing("Momo", "https://other.example/momo",
                        published_on="2026-06-03")
        self.run_at([source("cats", [published]), source("other", [stale])])
        # 22:00 UTC on June 1 is already June 2 in Vienna.
        with self.assertLogs("catwatch.catalog", level="ERROR"):
            cards, _ = self.run_at(
                [source("cats", [published, self.luna]),
                 source("other", SourceError("Changed HTML"))],
                START.replace(hour=22),
            )
        self.assertEqual([card["name"] for card in cards],
                         ["Luna", "Zora", "Momo"])

    def test_render_escapes_upstream_content_and_can_disable_photos(self):
        cat = Listing("<script>bad()</script>", self.luna.url, [IMAGE])
        cards, statuses = self.run_at([source("cats", [cat])])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            render(out, cards, self.state["archive"], statuses, START, photos=False)
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")
            self.assertEqual(page.select_one(
                "article h3").get_text(), cat.name)
            self.assertFalse(page.select("article img, article script"))
            self.assertTrue((out / "filter.js").exists())
            self.assertTrue((out / "site.css").exists())
            guide_link = page.select_one('link[rel="describedby"]')["href"]
            self.assertEqual(guide_link, "llms.txt")
            self.assertIsNotNone(page.select_one('footer a[href="llms.txt"]'))
            guide = (out / guide_link).read_text(encoding="utf-8")
            self.assertTrue(guide.startswith("# Katzenradar"))
            for name in ("listings.json", "archive.json"):
                self.assertIn(f"({name})", guide)
                self.assertTrue((out / name).is_file())
            self.assertFalse((out / "state.json").exists())

    def test_render_public_feeds_match_html_and_keep_archive_separate(self):
        luna = Listing("Luna & Leo", self.luna.url, [IMAGE],
                       sex="w/m", facts={"Ort": "Graz"}, published_on="2026-05-25")
        momo = Listing("Momo", "https://other.example/momo", [IMAGE])
        gone = Listing("Kitty", "https://cats.example/kitty")
        unknown = Listing("Felix", "https://cats.example/felix")
        self.run_at([source("cats", [luna, gone]), source("other", [momo])])
        now = START + timedelta(days=1)
        with self.assertLogs("catwatch.catalog", level="ERROR"):
            cards, statuses = self.run_at([
                source("cats", [luna, unknown]), source(
                    "other", SourceError("Offline")),
            ], now)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            render(out, cards, self.state["archive"],
                   statuses, now, photos=False)
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")
            feed = json.loads((out / "listings.json").read_text())
            archive = json.loads((out / feed["archive_url"]).read_text())

        self.assertEqual(feed["schema_version"], 1)
        self.assertEqual(feed["refreshed_at"], now.isoformat())
        self.assertEqual(feed["recent_window_days"], 7)
        self.assertIn("does not verify availability",
                      feed["notes"]["availability"])
        self.assertIn("not necessarily newly posted", feed["notes"]["recent"])
        self.assertIn("unconfirmed", archive["notes"]["adoption"])
        sections = page.select("main > section")
        self.assertEqual(sections[-1]["id"], "quellen")
        self.assertIsNone(page.select_one("main > .notice"))
        self.assertNotIn("war der Abruf nicht vollständig", page.get_text())
        self.assertIsNone(sections[0].select_one(".catalog-meta"))
        self.assertIn("Abruf fehlgeschlagen", sections[-1].get_text())
        notes = sections[-1].select(".catalog-meta")
        self.assertEqual(notes[0].time["datetime"], feed["refreshed_at"])
        self.assertIn("direkt beim Verein prüfen", notes[0].get_text())
        self.assertIn("nicht neu veröffentlicht", notes[1].get_text())
        self.assertIn("älteren Quellenstand", notes[1].get_text())
        self.assertIn("Aufenthaltsort unbekannt", notes[1].get_text())
        self.assertIsNotNone(page.select_one('a[href="listings.json"]'))
        self.assertEqual([row["name"] for row in feed["listings"]],
                         [html.h3.get_text() for html in page.select("article[data-source]")])
        by_name = {row["name"]: row for row in feed["listings"]}
        first = by_name[luna.name]
        self.assertEqual(first["location"], "Graz")
        self.assertEqual(first["sex_categories"], ["kater", "kaetzin"])
        self.assertEqual(first["first_seen_at"], START.isoformat())
        self.assertTrue(first["recent"])
        self.assertEqual(
            (first["date_kind"], first["display_date"]), ("published", "2026-05-25"))
        self.assertEqual(first["original_listings"][0]["url"], luna.url)
        self.assertIsNone(by_name[unknown.name]["location"])
        self.assertTrue(by_name[momo.name]["stale"])
        self.assertFalse(by_name[momo.name]["recent"])
        self.assertTrue(by_name[momo.name]["original_listings"][0]["stale"])
        self.assertEqual(feed["sources"][1]["status"], "stale")
        self.assertEqual(feed["sources"][1]["snapshot_at"], START.isoformat())
        self.assertNotIn("photo_url", first)
        self.assertNotIn("aliases", first)
        card = page.find(id=first["id"])
        self.assertEqual(card["aria-labelledby"], card.h3["id"])
        self.assertEqual(card["data-location"], first["location"])
        self.assertEqual(card.select_one(".permalink")
                         ["href"], first["page_url"])
        self.assertIn(luna.name, card.select_one(".links a")["aria-label"])
        locations = [option["value"]
                     for option in page.select("#location option")]
        self.assertEqual(locations, ["", "Graz"])
        self.assertNotIn("archive", feed)
        self.assertEqual([row["name"]
                         for row in archive["archive"]], [gone.name])
        archived, = archive["archive"]
        self.assertEqual(archived["disappeared_at"], now.isoformat())
        self.assertEqual(page.find(id=archived["id"]).select_one(".permalink")["href"],
                         archived["page_url"])

    def test_archive_rendered_below_listings_with_caveat_and_date(self):
        gone = Listing("<script>Luna</script>", self.luna.url, [IMAGE])
        momo = Listing("Momo", "https://cats.example/momo")
        self.run_at([source("cats", [gone, momo])])
        day = START + timedelta(days=1)
        cards, statuses = self.run_at([source("cats", [momo])], day)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            render(out, cards, self.state["archive"],
                   statuses, day, photos=False)
            page = BeautifulSoup(
                (out / "index.html").read_text(), "html.parser")
        self.assertEqual([card.h3.get_text() for card in page.select(
            "article.card")], ["Momo", gone.name])
        archive = page.select_one("#archiv")
        self.assertEqual(archive.select_one(".badge").get_text(), "Nicht mehr gelistet")
        self.assertIn("kein Vermittlungsdatum", archive.get_text())
        self.assertIn("reserviert", archive.get_text())
        self.assertEqual(archive.select_one("time")["datetime"], day.isoformat())
        self.assertFalse(archive.select("article img, article script, article[data-source]"))
