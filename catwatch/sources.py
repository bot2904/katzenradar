"""Read public adoption listings. Each adapter takes a PageReader and a URL."""

import json
import logging
import re
import time
from html import unescape
from dataclasses import dataclass, field
from datetime import datetime
from itertools import batched
from typing import Callable
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bs4 import BeautifulSoup, Tag

from .health import description_signals

LOG = logging.getLogger(__name__)

LOCATION_LABELS = ("Derzeitiger Aufenthaltsort", "Aufenthaltsort", "Standort")


@dataclass
class Listing:
    name: str
    url: str
    images: list[str] = field(default_factory=list)
    description: str = ""
    sex: str = ""
    breed: str = ""
    age: str = ""
    facts: dict[str, str] = field(default_factory=dict)
    # Used where a source has an ID better than its URL, or several listings
    # share the same index URL. Otherwise the canonical URL is the stable key.
    source_id: str = ""
    shared_url: bool = False
    published_on: str = ""
    # None also covers snapshots saved before full-text detection was added.
    health: list[str] | None = None

    def set_description(self, value: str, *, display: str | None = None) -> None:
        self.health = description_signals(unescape(value))
        self.description = excerpt(value if display is None else display)


class SourceError(ValueError):
    pass


def clean(value: object) -> str:
    return " ".join(str(value or "").split())


def text(node: Tag | None) -> str:
    return clean(node.get_text(" ", strip=True)) if node else ""


def excerpt(value: str) -> str:
    value = re.sub(
        r"[\w.%+-]+@[\w.-]+\.[a-zA-Z]{2,}", "[E-Mail]", clean(unescape(value)))
    value = re.sub(r"(?<!\w)(?:\+43|0043|0\d{2,4}\s*[/.-])(?:[\s()/.-]*\d){6,13}\b",
                   "[Telefonnummer]", value)
    return value if len(value) <= 480 else value[:479].rsplit(" ", 1)[0] + "…"


def web_url(base: str, value: str, *, same_host: bool = False) -> str:
    if not value or "\\" in value or any(ord(char) < 32 for char in value):
        return ""
    parsed = urlsplit(urljoin(base, value))
    host = urlsplit(base).hostname
    if same_host and parsed.hostname != host:
        return ""
    # These WordPress pages still contain legacy HTTP self-links.
    scheme = "https" if parsed.scheme == "http" and parsed.hostname == host else parsed.scheme
    if scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return ""
    return urlunsplit(parsed._replace(scheme=scheme, path=quote(parsed.path, safe="/%:@+!$&'(),;=-._~")))


class SameHostRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https" or urlsplit(newurl).netloc != urlsplit(req.full_url).netloc:
            raise SourceError("Refusing a redirect to another origin")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PageReader:
    def __init__(self):
        self.opener = build_opener(SameHostRedirect())
        self.last_request = 0.0
        self.detail_failures = 0
        self.details_blocked = False

    def read(self, url: str, data: dict | None = None) -> bytes:
        time.sleep(max(0, self.last_request + 0.45 - time.monotonic()))
        self.last_request = time.monotonic()
        req = Request(
            url, headers={"User-Agent": "Katzenradar/0.1 (cat adoption index)"})
        if data is not None:
            req.data = json.dumps(data).encode()
            req.add_header("Content-Type", "application/json")
        with self.opener.open(req, timeout=12) as res:
            body = res.read(4_000_001)
            if len(body) > 4_000_000:
                raise SourceError("Response exceeded 4 MB")
            return body

    def html(self, url: str) -> BeautifulSoup:
        return BeautifulSoup(self.read(url), "html.parser")

    def detail(self, url: str, selector: str) -> Tag | None:
        if not self.details_blocked:
            try:
                return require(self.html(url), selector)
            except (OSError, SourceError) as exc:
                LOG.warning("Detail page %s: %s", url, exc)
                self.details_blocked = isinstance(
                    exc, HTTPError) and exc.code in (403, 429)
        self.detail_failures += 1
        return None


def require(doc: Tag, selector: str) -> Tag:
    node = doc.select_one(selector)
    if node is None:
        raise SourceError(f"Expected markup not found: {selector}")
    return node


def link(node: Tag, base: str) -> str:
    url = web_url(base, node.get("href", ""), same_host=True)
    if not url:
        raise SourceError("Missing or invalid detail link")
    return url


def photos(base: str, node: Tag) -> list[str]:
    images = [web_url(base, img.get("data-src") or img.get("src", ""))
              for img in node.select("img")]
    return list(dict.fromkeys(filter(None, images)))


def add_photos(listing: Listing, page: Tag, base: str) -> None:
    listing.images = list(dict.fromkeys(listing.images + photos(base, page)))


def unavailable(name: str) -> bool:
    return bool(re.match(r"^\W*(reserviert|vermittelt)\b|\(reserviert\)\s*$", name, re.I))


def labels(nodes: list[Tag]) -> dict[str, str]:
    facts = {}
    for node in nodes:
        markup = re.sub(r"<br\s*/?>", "\u241e", str(node), flags=re.I)
        lines = BeautifulSoup(markup, "html.parser").get_text(
            " ", strip=True).split("\u241e")
        for line in lines:
            key, sep, value = clean(line).partition(":")
            if sep and key and len(key) <= 48 and value.strip():
                facts[key] = value.strip()
    return facts


def apply_facts(listing: Listing, facts: dict[str, str]) -> None:
    listing.sex = facts.pop("Geschlecht", "") or listing.sex
    listing.age = facts.pop("Alter", "") or listing.age
    listing.breed = facts.pop("Rasse", "") or facts.pop(
        "Art/Rasse", "") or listing.breed
    for label in LOCATION_LABELS:
        location = facts.pop(label, "")
        if location and not facts.get("Ort"):
            facts["Ort"] = location
    listing.facts.update({key: excerpt(value) for key, value in facts.items()
                          if value and not re.search(r"kontakt|telefon|e.?mail|adresse", key, re.I)})


def graz_publication_dates(reader: PageReader, url: str, listings: list[Listing]) -> None:
    # Query the individual WordPress pages, not the adoption overview.
    by_path = {}
    for listing in listings:
        parts = urlsplit(listing.url)
        path = unquote(parts.path).rstrip("/")
        if path and not parts.query and not parts.fragment:
            by_path[path] = listing
    for paths in batched(by_path, 25):
        query = urlencode({"slug": ",".join(path.rsplit("/", 1)[-1] for path in paths),
                           "per_page": 25, "_fields": "link,date"})
        endpoint = urljoin(url, "/wp-json/wp/v2/pages") + "?" + query
        try:
            rows = json.loads(reader.read(endpoint))
            if not isinstance(rows, list):
                raise SourceError("Expected a list of WordPress pages")
        except (OSError, ValueError) as exc:
            LOG.warning("Publication dates for %s: %s", url, exc)
            continue
        for row in rows:
            if not isinstance(row, dict) or not all(isinstance(row.get(key), str) for key in ("link", "date")):
                continue
            try:
                original = web_url(url, row["link"], same_host=True)
                path = unquote(urlsplit(original).path).rstrip("/")
                published_on = datetime.fromisoformat(
                    row["date"]).date().isoformat()
            except ValueError:
                continue
            if path in by_path:
                by_path[path].published_on = published_on


def graz(reader: PageReader, url: str) -> list[Listing]:
    content = require(reader.html(url), ".wp-block-post-content")
    if re.search(r"\b(?:keine externen Vermittlungsgesuche|keine Vermittlungstiere)\b", text(content), re.I):
        return []
    listings = []
    for figure in content.select("figure.wp-block-image"):
        caption = text(figure.select_one("figcaption"))
        anchor = figure.select_one("a[href]")
        if not caption or not anchor or unavailable(caption):
            continue
        detail_url = web_url(url, anchor["href"], same_host=True)
        if not detail_url or "/wp-content/" in detail_url:
            continue
        listing = Listing(caption, detail_url, photos(url, figure))
        detail = reader.detail(detail_url, ".wp-block-post-content")
        if detail:
            paragraphs = detail.select("p")
            facts = labels(paragraphs)
            facts.pop("Name", None)
            apply_facts(listing, facts)
            listing.set_description(
                text(detail), display=" ".join(text(p) for p in paragraphs
                                               if ":" not in text(p)[:32]))
            add_photos(listing, detail, detail_url)
        listings.append(listing)
    graz_publication_dates(reader, url, listings)
    # External listings may also be posted as inline sections on the same page.
    if not listings and urlsplit(url).path == "/externe-vermittlung/":
        for heading in content.select(":scope > h2, :scope > h3"):
            name = text(heading)
            if not name or unavailable(name):
                continue
            blocks = []
            for sibling in heading.find_next_siblings():
                if sibling.name in ("h2", "h3"):
                    break
                blocks.append(sibling)
            target = f"{url}#{quote(heading['id'])}" if heading.get(
                "id") else url
            listing = Listing(name, target, list(dict.fromkeys(
                image for block in blocks for image in photos(url, block))),
                source_id=heading.get("id") or name.casefold(), shared_url=target == url)
            listing.set_description(" ".join(map(text, blocks)))
            apply_facts(listing, labels([p for block in blocks
                                        for p in ([block] if block.name == "p" else block.select("p"))]))
            listings.append(listing)
    if not listings and not any(text(x) and unavailable(text(x)) for x in content.select("figcaption,h2,h3")):
        raise SourceError(
            "No recognizable Graz listings or explicit empty notice")
    return listings


def icon_sex(node: Tag) -> str:
    return "/".join(label for selector, label in ((".fa-venus", "weiblich"), (".fa-mars", "männlich"))
                    if node.select_one(selector))


def land_body_sex(name: str, body: Tag) -> str:
    # Some listings have no sidebar facts or icons. Prefer a labeled value
    # in the body, then look for wording that identifies the named cat, not
    # just any mention of a Kater or Kätzin (e.g. a companion).
    explicit = labels(body.select("p, li")).get("Geschlecht")
    if explicit:
        return explicit
    name = re.escape(re.sub(r"\s+\d+$", "", name))  # Drop shelter ID.
    lines = [text(block) for block in body.select("h1, h2, h3, h4, p, li")]
    matches = []
    age = r"(?:etwa |ca\. )?\d+ (?:Monat|Jahr)e? (?:alt|jung)"
    for label, role, article, ending in (("männlich", "kater", "ein", "er"),
                                         ("weiblich", "kätzin|katzendame", "eine", "e")):
        adjective = rf"(?:(?:{age}|\w+){ending}\s+)?"
        pattern = re.compile(
            rf"\b(?:{role})\s+{name}\b"
            rf"|\b{name}\s+ist\s+{article}\s+{adjective}(?:{role})\b", re.I)
        if any(pattern.search(line) for line in lines):
            matches.append(label)
    return matches[0] if len(matches) == 1 else ""


def land(reader: PageReader, url: str) -> list[Listing]:
    gallery = require(reader.html(url), "#list.isotope-container")
    if not gallery.select("li.isotope-item.cat-27"):
        raise SourceError("Missing adoption gallery entries")
    listings = []
    # 18 = Katzen; 17 = Hunde; 19 = Kleintiere; 27 = Zu vergeben.
    for card in gallery.select("li.isotope-item.cat-18.cat-27"):
        name = text(require(card, "h4"))
        if unavailable(name):
            continue
        detail_url = link(require(card, "a.link_to_post[href]"), url)
        listing = Listing(name, detail_url, photos(url, card))
        detail = reader.detail(detail_url, ".portfolio_category-katzen")
        if detail:
            body = detail.select_one(".pet-content")
            listing.set_description(text(body))
            facts = labels(detail.select(".animal-facts li"))
            facts.pop("Name", None)
            listing.age = facts.pop("Alter/Geschlecht", "")
            listing.sex = icon_sex(detail)
            apply_facts(listing, facts)
            if body is not None:
                if not listing.sex:
                    listing.sex = land_body_sex(name, body)
                if not listing.facts.get("Ort"):
                    body_facts = labels(body.select("p, li"))
                    apply_facts(listing, {key: body_facts[key]
                                          for key in ("Ort", *LOCATION_LABELS)
                                          if key in body_facts})
            add_photos(listing, detail, detail_url)
        listings.append(listing)
    return listings


def tiereck(reader: PageReader, url: str) -> list[Listing]:
    group = require(reader.html(url), "#Katzen")
    listings = []
    for anchor in group.select("a.cards_link_wrapper[href]"):
        name = text(require(anchor, "h4"))
        footer = text(anchor.select_one(".card-footer"))
        if unavailable(name) or re.search(r"Reserviert|In Behandlung|Vertrauensaufbau", footer, re.I):
            continue
        detail_url = link(anchor, url)
        age = re.fullmatch(r"(\d+)\s*([MJ])", footer)
        age_label = f"{age[1]} {'Mon.' if age[2] == 'M' else 'J.'}" if age else ""
        listing = Listing(name, detail_url, photos(
            url, anchor), sex=icon_sex(anchor), age=age_label)
        detail = reader.detail(
            detail_url, "main article:has(#tieransicht_slider, table)")
        if detail:
            facts = {}
            for row in detail.select("table tr"):
                cells = row.find_all("td", recursive=False)
                if len(cells) == 2:
                    value = text(cells[1])
                    if not value:
                        if cells[1].select_one(".fa-check, .fa-check-circle"):
                            value = "ja"
                        elif cells[1].select_one(".fa-times, .fa-times-circle"):
                            value = "nein"
                    facts[text(cells[0])] = value
            status = facts.pop("Status", "")
            if status and status.casefold() != "vermittlungsbereit":
                continue
            apply_facts(listing, facts)
            for heading in detail.select("h4"):
                if text(heading).startswith("Über "):
                    listing.set_description(
                        text(heading.parent).removeprefix(text(heading)).strip())
                    break
            slider = detail.select_one("#tieransicht_slider")
            if slider:
                add_photos(listing, slider, detail_url)
        listings.append(listing)
    if not group.select("a.cards_link_wrapper[href]") and not re.search(r"\bkeine Katzen\b", text(group), re.I):
        raise SourceError(
            "No recognizable Tiereck listings or explicit empty notice")
    return listings


def sos(reader: PageReader, url: str) -> list[Listing]:
    listings = []
    visited = set()
    page_url = url
    while page_url and page_url not in visited and len(visited) < 20:
        visited.add(page_url)
        content = require(reader.html(page_url), "#block-katze-content")
        cards = content.select(".notfellchen-cell")
        if not cards and not content.select_one(".view-empty, .views-empty"):
            raise SourceError(
                "No recognizable SOS Katze listings or explicit empty notice")
        for card in cards:
            anchor = require(card, ".catname a[href]")
            name = text(anchor)
            if unavailable(name):
                continue
            detail_url = link(anchor, url)
            location = text(card.select_one(".catlocation"))
            listing = Listing(name, detail_url, photos(url, card), facts={
                              "Ort": location} if location else {})
            detail = reader.detail(
                detail_url, "article.node--type-notfellchen")
            if detail:
                facts = {}
                for item in detail.select(".field:has(.field__label)"):
                    facts[text(item.select_one(".field__label"))] = ", ".join(
                        filter(None, map(text, item.select(".field__item"))))
                facts.pop("ID", None)
                apply_facts(listing, facts)
                description = text(detail.select_one(".field--name-body"))
                listing.set_description(description.split(
                    "Wenn ihr einer Katze ein neues Zuhause schenken möchtet", 1)[0])
                add_photos(listing, detail, detail_url)
            else:
                badge = re.search(
                    r"\(([mw]),\s*([^()]+)\)$", text(card.select_one(".catname")))
                if badge:
                    listing.sex = {"m": "männlich", "w": "weiblich"}[badge[1]]
                    listing.age = badge[2]
            listings.append(listing)
        next_page = content.select_one(
            ".pager__item--next a[href], a[rel=next][href]")
        page_url = link(next_page, page_url) if next_page else ""
    if page_url:
        raise SourceError("SOS Katze pagination loop or limit exceeded")
    return listings


def arche(reader: PageReader, url: str) -> list[Listing]:
    api = "https://www.aktivertierschutz.at/wp-json/kwm-petfinder/api"
    endpoint = api + "/pets/category/vermittelbar/sortby/Aufnahmedatum/sortorder/desc"
    namespace = "https://archenoah.pet-manager.cloud/modules/Tier-Management/"
    listings = []
    for page in range(1, 21):
        data = json.loads(reader.read(endpoint, {
            "text": None, "species": [2], "sex": [], "place": [], "illness": [],
            "mediatedYear": [], "attributes": [], "category": None, "page": page,
            "pageSize": 30, "showAdopted": False, "showForeign": False, "filterCovered": False,
        }))
        pets = data["petsPage"]
        page_count = int(data["pageCount"])
        if not isinstance(pets, list) or (not pets and page_count >= page):
            raise SourceError("Unexpected PetFinder page")
        for pet in pets:
            if str(pet["TierartId"]) != "2" or str(pet.get("Reserviert")) == "1":
                continue
            pet_id = str(int(pet["Id"]))
            description = pet.get("BeschreibungNurText") or text(
                BeautifulSoup(pet.get("Beschreibung") or "", "html.parser"))
            display_url = f"{url}?kwm_pf_v=details&kwm_pf_id={pet_id}"
            images = [web_url(namespace, image.lstrip("/"), same_host=True)
                      for image in pet.get("Bilder") or []]
            listing = Listing(clean(pet["Name"]), display_url, list(filter(None, images)),
                              sex=clean(pet.get("Geschlecht")), breed=clean(pet.get("Rasse")),
                              age=clean(pet.get("Alter")), source_id=pet_id)
            listing.set_description(description)
            keys = ("Geburtsdatum", "Kastriert", "Farbe", "Ort",
                    *LOCATION_LABELS, "Aufnahmedatum", "Merkmale")
            facts = {key: clean(pet.get(key)) for key in keys if pet.get(
                key) not in (None, "0000-00-00")}
            facts["Eigenschaften"] = ", ".join(
                p.get("Name", "") for p in pet.get("Eigenschaften") or [])
            apply_facts(listing, facts)
            listings.append(listing)
        if page >= page_count:
            return listings
    raise SourceError("PetFinder pagination limit exceeded")


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str
    fetch: Callable[[PageReader, str], list[Listing]] | None = None
    default_location: str = ""


SOURCES = (
    Source("graz", "Katzenhilfe Graz",
           "https://katzenhilfe-graz.at/vermittlungstiere/", graz,
           default_location="Graz"),
    Source("graz-extern", "Katzenhilfe Graz · Extern",
           "https://katzenhilfe-graz.at/externe-vermittlung/", graz,
           default_location="Graz"),
    Source("arche", "Arche Noah Graz",
           "https://www.aktivertierschutz.at/katzenvergabe/", arche,
           default_location="Graz"),
    Source("land", "Landestierschutzverein",
           "https://www.landestierschutzverein.at/wp/zu-vergeben/", land,
           default_location="Graz"),
    Source("tiereck", "Tiereck Wolfsberg",
           "https://www.tiereck.at/katzen/", tiereck),
    Source("sos", "SOS Katze", "https://soskatze.at/zuhause-gesucht", sos),
    Source("willhaben", "Willhaben · Hauskatzen in der Steiermark",
           "https://www.willhaben.at/iad/kaufen-und-verkaufen/marktplatz/katzen/hauskatzen-4969?areaId=6"),
)
