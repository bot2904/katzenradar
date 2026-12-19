import json
import unittest
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from catwatch.sources import SOURCES, SourceError, arche, graz, land, sos, tiereck, web_url


class FixtureReader:
    def __init__(self, pages=None, responses=None, wp_pages=None):
        self.pages = pages or {}
        self.responses = responses or {}
        self.wp_pages = wp_pages
        self.wp_queries = []

    def read(self, url, data=None):
        if data is None:
            parts = urlsplit(url)
            if parts.path != "/wp-json/wp/v2/pages":
                raise AssertionError(f"Unexpected URL: {url}")
            self.wp_queries.append(parse_qs(parts.query))
            if isinstance(self.wp_pages, Exception):
                raise self.wp_pages
            return json.dumps(self.wp_pages or []).encode()
        return json.dumps(self.responses[data["page"]]).encode()

    def html(self, url):
        return BeautifulSoup(self.pages[url], "html.parser")

    def detail(self, url, selector):
        return self.html(url).select_one(selector) if url in self.pages else None


class SourceTests(unittest.TestCase):
    def test_graz_with_joint_listing_and_legacy_http(self):
        url = SOURCES[0].url
        cat = "https://katzenhilfe-graz.at/momo-und-lili/"
        reader = FixtureReader({url: """
            <div class="wp-block-post-content">
              <figure class="wp-block-image"><a href="http://katzenhilfe-graz.at/momo-und-lili/">
                <img src="http://katzenhilfe-graz.at/momo.jpg"></a><figcaption>Momo &amp; Lili</figcaption>
              </figure>
            </div>""", cat: """
            <div class="wp-block-post-content">
              <p>Wir suchen gemeinsam ein Zuhause.</p>
              <p>Alter: 4 Monate<br>Geschlecht: weiblich<br>Art/Rasse: EKH<br>Kontakt: mail@example.com</p>
            </div>"""}, wp_pages=[
            {"link": cat, "date": "2026-04-29T12:24:36",
                "modified": "2026-05-01T10:00:00"},
            {"link": "https://other.example/momo-und-lili/",
             "date": "2026-05-01T10:00:00"},
            {"link": cat, "date": "not a date"},
        ])
        entry, = graz(reader, url)
        self.assertEqual(entry.name, "Momo & Lili")
        self.assertEqual(entry.url, cat)
        self.assertEqual(entry.published_on, "2026-04-29")
        self.assertEqual(reader.wp_queries[0]["slug"], ["momo-und-lili"])
        self.assertEqual(
            entry.images, ["https://katzenhilfe-graz.at/momo.jpg"])
        self.assertEqual((entry.age, entry.sex, entry.breed),
                         ("4 Monate", "weiblich", "EKH"))
        self.assertNotIn("mail@example.com", str(entry))

    def test_graz_detects_fic_after_the_display_excerpt(self):
        url = SOURCES[0].url
        cat = "https://katzenhilfe-graz.at/umami/"
        reader = FixtureReader({url: """
            <div class="wp-block-post-content">
              <figure class="wp-block-image"><a href="/umami/">Foto</a><figcaption>Umami &amp; Usamy</figcaption></figure>
            </div>""", cat: f"""
            <div class="wp-block-post-content">
              <p>{'Wir suchen gemeinsam ein Zuhause. ' * 20}</p>
              <p>Er leidet immer wieder unter einer idiopathischen Blasenentzündung (FIC).</p>
            </div>"""})
        entry, = graz(reader, url)
        self.assertNotIn("Blasenentzündung", entry.description)
        self.assertTrue(entry.description.endswith("…"))
        self.assertEqual(entry.health, ["fic"])

    def test_graz_publication_date_failure_does_not_drop_the_listing(self):
        url = SOURCES[0].url
        reader = FixtureReader({url: """
            <div class="wp-block-post-content">
              <figure class="wp-block-image"><a href="/lili/">Foto</a><figcaption>Lili</figcaption></figure>
            </div>"""}, wp_pages=OSError("API unavailable"))
        with self.assertLogs("catwatch.sources", level="WARNING"):
            entry, = graz(reader, url)
        self.assertEqual((entry.name, entry.published_on), ("Lili", ""))

    def test_external_empty_inline_and_unrecognized(self):
        url = SOURCES[1].url
        empty = "<div class='wp-block-post-content'>Aktuell gibt es keine externen Vermittlungsgesuche.</div>"
        self.assertEqual(graz(FixtureReader({url: empty}), url), [])
        inline = """<div class='wp-block-post-content'><h2>Luna</h2>
            <p>Alter: 2 Jahre<br>Standort: Leibnitz</p></div>"""
        reader = FixtureReader({url: inline})
        entry, = graz(reader, url)
        self.assertEqual(
            (entry.name, entry.age, entry.shared_url), ("Luna", "2 Jahre", True))
        self.assertEqual(entry.published_on, "")
        self.assertEqual(entry.facts["Ort"], "Leibnitz")
        self.assertFalse(reader.wp_queries)
        with self.assertRaises(SourceError):
            graz(FixtureReader(
                {url: "<div class='wp-block-post-content'>Umbau</div>"}), url)

    def test_arche_uses_all_pages_and_skips_reserved(self):
        url = SOURCES[2].url
        pet = {"Id": 42, "TierartId": "2", "Name": "Susi", "BeschreibungNurText": "sch&ouml;n",
               "Bilder": ["/images/animals/42/Pet 1.jpg"], "Rasse": "EKH",
               "Aufenthaltsort": "Voitsberg", "Aufnahmedatum": "2026-04-05"}
        reserved = {**pet, "Id": 5, "Reserviert": "1"}
        reader = FixtureReader(responses={1: {"petsPage": [reserved], "pageCount": 2},
                                          2: {"petsPage": [pet], "pageCount": 2}})
        entry, = arche(reader, url)
        self.assertIn("kwm_pf_id=42", entry.url)
        self.assertEqual(entry.description, "schön")
        self.assertEqual(entry.facts["Aufnahmedatum"], "2026-04-05")
        self.assertEqual(entry.facts["Ort"], "Voitsberg")
        self.assertTrue(entry.images[0].endswith(
            "/Tier-Management/images/animals/42/Pet%201.jpg"))
        self.assertEqual(
            arche(FixtureReader(responses={1: {"petsPage": [], "pageCount": 0}}), url), [])

    def test_land_uses_only_adoptable_cats(self):
        url = SOURCES[3].url
        cat = "https://www.landestierschutzverein.at/wp/portfolios/leo/"
        reader = FixtureReader({url: """
            <ul id="list" class="isotope-container">
              <li class="isotope-item cat-18 cat-27"><a class="link_to_post" href="/wp/portfolios/leo/"></a><h4>Leo</h4></li>
              <li class="isotope-item cat-17 cat-27"><h4>Hund</h4></li>
              <li class="isotope-item cat-19 cat-27"><h4>Kleintier</h4></li>
              <li class="isotope-item cat-18"><h4>Vermittelt</h4></li>
            </ul>""", cat: """
            <div class="portfolio_category-katzen"><div class="pet-content">
              <p>Hallo! Ich suche ein Zuhause.</p><p>Aufenthaltsort: Gratkorn</p></div>
              <div class="animal-facts"><ul><li>Rasse: EKH</li><li>Alter/Geschlecht:
                2 <i class="fa-mars"></i></li></ul></div></div>"""})
        entry, = land(reader, url)
        self.assertEqual((entry.name, entry.breed, entry.age,
                         entry.sex), ("Leo", "EKH", "2", "männlich"))
        self.assertEqual(entry.facts["Ort"], "Gratkorn")

    def test_land_reads_sex_from_body_when_structured_facts_are_missing(self):
        url = SOURCES[3].url
        examples = [
            ("Beelzebub 25142", "<ul><li>Geschlecht: männlich</li></ul>",
             "", "männlich"),
            ("Adonis 25141", "<p>🐾 <strong>Kater Adonis</strong> sucht ein Zuhause.</p>",
             "", "männlich"),
            ("Lara 24825", "<p>Klein Lara ist eine bezaubernde Katzendame.</p>",
             "", "weiblich"),
            ("Leandra 24824", "<p>Leandra ist eine etwa 7 Monate junge Katzendame.</p>",
             "", "weiblich"),
            ("Momo", "<p>Momo sucht ein Zuhause bei Kater Leo oder einer Kätzin.</p>",
             "", ""),
            ("Lili", "<p>Geschlecht: männlich</p>",
             '<i class="fa-venus"></i>', "weiblich"),
        ]
        gallery = []
        pages = {}
        for i, (name, body, icon, _) in enumerate(examples):
            path = f"/wp/portfolios/cat-{i}/"
            gallery.append(f'<li class="isotope-item cat-18 cat-27">'
                           f'<a class="link_to_post" href="{path}"></a><h4>{name}</h4></li>')
            pages[f"https://www.landestierschutzverein.at{path}"] = (
                f'<div class="portfolio_category-katzen">{icon}'
                f'<div class="pet-content">{body}</div></div>')
        pages[url] = f'<ul id="list" class="isotope-container">{"".join(gallery)}</ul>'

        listings = land(FixtureReader(pages), url)
        self.assertEqual([(entry.name, entry.sex) for entry in listings],
                         [(name, sex) for name, _, _, sex in examples])

    def test_tiereck_skips_unavailable_cards(self):
        url = SOURCES[4].url
        reader = FixtureReader({url: """
            <div id="Katzen">
              <a class="cards_link_wrapper" href="/katzen/a"><h4>Luna</h4><div class="card-footer">4 M
                <i class="fa-venus"></i></div></a>
              <a class="cards_link_wrapper" href="/katzen/b"><h4>Lucy</h4><div class="card-footer">Reserviert 4 J</div></a>
              <a class="cards_link_wrapper" href="/katzen/c"><h4>Hope</h4><div class="card-footer">In Behandlung 4 J</div></a>
            </div>"""})
        entry, = tiereck(reader, url)
        self.assertEqual((entry.name, entry.age, entry.sex),
                         ("Luna", "4 Mon.", "weiblich"))

    def test_sos_next_page_and_structured_fields(self):
        url = SOURCES[5].url
        cat = "https://soskatze.at/node/2"
        reader = FixtureReader({url: """
            <div id="block-katze-content">
              <div class="notfellchen-cell"><span class="catname"><a href="/node/1">RESERVIERT/Lilly</a></span></div>
              <a href="?page=1" rel="next">Weiter</a>
            </div>""", url + "?page=1": """
            <div id="block-katze-content">
              <div class="notfellchen-cell"><span class="catname"><a href="/node/2">Lili</a> (w,1)</span></div>
            </div>""", cat: """
            <article class="node--type-notfellchen">
              <div class="field"><div class="field__label">Alter</div><div class="field__item">1 Jahr</div></div>
              <div class="field"><div class="field__label">Ort</div><div class="field__item">Graz</div></div>
            </article>"""})
        entry, = sos(reader, url)
        self.assertEqual(
            (entry.name, entry.age, entry.facts["Ort"]), ("Lili", "1 Jahr", "Graz"))

    def test_urls_dont_allow_javascript_or_external_fetches(self):
        base = "https://example.com/"
        for value in ("javascript:alert(1)", "data:text/html,test", "//elsewhere.example/test", "http://other.example/x"):
            with self.subTest(value=value):
                self.assertEqual(web_url(base, value, same_host=True), "")
        self.assertEqual(web_url(
            base, "https://photos.example/cat.jpg"), "https://photos.example/cat.jpg")
        self.assertIsNone(SOURCES[-1].fetch)
