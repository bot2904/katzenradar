"""Preserve first sightings, source snapshots, and listings that disappeared."""

import json
import logging
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from .health import BADGES, description_signals, fact_signals
from .sources import Listing, PageReader, Source

LOG = logging.getLogger(__name__)
VIENNA = ZoneInfo("Europe/Vienna")
RECENT_DAYS = 7
DATE_LABELS = {
    "published": "Seite veröffentlicht am",
    "intake": "Aufgenommen am",
    "first_seen": "Erstmals gesehen am",
}

SEX_PATTERNS = {
    "kater": re.compile(r"\b(?:kater|m(?:ä|ae|a)nnlich(?:e[mnrs]?)?|m|male)\b|♂"),
    "kaetzin": re.compile(r"\b(?:k(?:ä|ae|a)tzin(?:nen)?|weiblich(?:e[mnrs]?)?|w|f|female)\b|♀"),
}


class AllSourcesFailed(RuntimeError):
    pass


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "history": {}, "snapshots": {}, "archive": [], "card_ids": {}}
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("version") != 1 or not all(isinstance(state.get(key), dict)
                                            for key in ("history", "snapshots")):
        raise ValueError(f"Unsupported or invalid state in {path}")
    # Older state files predate the archive or public card IDs.
    if not isinstance(state.setdefault("archive", []), list):
        raise ValueError(f"Invalid archive in {path}")
    if not isinstance(state.setdefault("card_ids", {}), dict):
        raise ValueError(f"Invalid card IDs in {path}")
    return state


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False,
                    indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def refresh(sources: tuple[Source, ...], state: dict, now: datetime) -> tuple[dict, list[dict]]:
    statuses = []
    successes = 0
    snapshots = state["snapshots"].copy()
    for source in sources:
        if source.fetch is None:
            statuses.append(
                {"source": source, "status": "link", "last_ok": None})
            continue
        reader = PageReader()
        try:
            listings = source.fetch(reader, source.url)
            if any(not listing.name or not listing.url for listing in listings):
                raise ValueError("An adoption listing has no name or link")
            snapshots[source.key] = {"at": now.isoformat(), "listings": [
                asdict(cat) for cat in listings]}
            successes += 1
            status = "partial" if reader.detail_failures else "ok"
            LOG.info("%s: %d listings (%d failed detail pages)",
                     source.name, len(listings), reader.detail_failures)
        except Exception:
            LOG.exception("%s could not be refreshed", source.name)
            status = "stale" if source.key in snapshots else "failed"
        last_ok = snapshots.get(source.key, {}).get("at")
        statuses.append(
            {"source": source, "status": status, "last_ok": last_ok})
    if not successes:
        raise AllSourcesFailed(
            "No source refreshed successfully; not replacing the site or state")
    return {**state, "history": state["history"].copy(), "snapshots": snapshots,
            "card_ids": state.get("card_ids", {}).copy()}, statuses


def url_key(url: str) -> str:
    parts = urlsplit(url)
    # Keep query and fragment: PetFinder IDs and inline listings can use them.
    return urlunsplit(parts._replace(netloc=parts.netloc.lower(), path=parts.path.rstrip("/") or "/"))


def identity(source: str, listing: Listing) -> set[str]:
    name = " ".join(listing.name.casefold().split())
    keys = set()
    if listing.source_id:
        keys.add(f"id:{source}:{listing.source_id}")
    if not listing.shared_url:
        keys.add(f"url:{url_key(listing.url)}")
    # Never merge on a name alone. On different sites, require a shared photo
    # URL (and matching name) or a shared link to the original listing.
    keys.update(f"photo:{name}:{url_key(image)}" for image in listing.images)
    if source == "sos":
        # SOS publishes one page per member of a bonded pair, with the two
        # names in opposite order. Retain both links and photos on one card.
        pair = sorted(part.strip() for part in re.split(r"\s+&\s+", name))
        location = listing.facts.get("Ort", "").casefold()
        if len(pair) == 2 and all(pair) and location:
            keys.add(f"sos-pair:{location}:{' & '.join(pair)}")
    return keys


def preferred_identity(keys: set[str]) -> str:
    # Prefer native IDs and original URLs to photo or group-name aliases.
    return min(keys, key=lambda key: (not key.startswith("id:"),
                                      not key.startswith("url:"), key))


def public_id(identity_key: str) -> str:
    return "katze-" + sha256(identity_key.encode("utf-8")).hexdigest()[:20]


def archive_id(card: dict) -> str:
    return "archiv-" + public_id(preferred_identity(set(card["aliases"]) or {card["name"]}))


@dataclass
class Member:
    source: Source
    listing: Listing
    stale: bool


def sex_categories(listings: list[Listing]) -> list[str]:
    labels = " ".join(listing.sex.casefold() for listing in listings)
    return [category for category, pattern in SEX_PATTERNS.items()
            if pattern.search(labels)]


def health_badges(listings: list[Listing]) -> list[tuple[str, str]]:
    signals = set()
    for row in listings:
        signals.update(row.health if row.health is not None
                       else description_signals(row.description))
        signals.update(fact_signals(row.facts))
    return [badge for code, badge in BADGES.items() if code in signals]


def card_date(listings: list[Listing], facts: dict[str, str], first_seen: str) -> tuple[str, str]:
    for listing in listings:
        if listing.published_on:
            return listing.published_on, "published"
    # The PetFinder API exposes the intake date, not the start of adoption availability.
    try:
        admitted = date.fromisoformat(facts.get("Aufnahmedatum", ""))
    except ValueError:
        return first_seen, "first_seen"
    del facts["Aufnahmedatum"]  # Avoid repeating the date in the details.
    return admitted.isoformat(), "intake"


def local_date(iso: str) -> date:
    if len(iso) == 10:
        return date.fromisoformat(iso)
    return datetime.fromisoformat(iso).astimezone(VIENNA).date()


def cards_for(state: dict, statuses: list[dict], now: datetime, *, track_sightings: bool = True) -> list[dict]:
    members = [Member(entry["source"], Listing(**row), entry["status"] == "stale")
               for entry in statuses
               for row in state["snapshots"].get(entry["source"].key, {}).get("listings", [])]
    keys = [identity(member.source.key, member.listing) for member in members]
    parents = list(range(len(members)))

    def root(index: int) -> int:
        while index != parents[index]:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    owners = {}
    for index, tokens in enumerate(keys):
        for token in sorted(tokens):
            owner = owners.setdefault(token, index)
            parents[root(index)] = root(owner)
    groups: dict[int, list[int]] = {}
    for index in range(len(members)):
        groups.setdefault(root(index), []).append(index)

    history = state["history"]
    cutoff = (now - timedelta(days=RECENT_DAYS)).isoformat()
    cards = []
    card_ids = state.setdefault(
        "card_ids", {}) if track_sightings else state.get("card_ids", {})
    reserved_ids = set(card_ids.values())
    assigned_ids = set()
    grouped = [(set().union(*(keys[i] for i in indices)), indices)
               for indices in groups.values()]
    # If a once-merged group splits, the same saved ID can only go to one card.
    for known, indices in sorted(grouped, key=lambda item: preferred_identity(item[0] or {""})):
        group = sorted((members[i] for i in indices), key=lambda x: x.stale)
        fresh = [member for member in group if not member.stale]
        primary = group[0].listing
        previous_ids = {card_ids[key] for key in known if key in card_ids}
        card_id = min(previous_ids - assigned_ids, default="")
        if not card_id:
            seed = preferred_identity(
                known or {f"{group[0].source.key}:{primary.url}:{primary.name}"})
            base_id = public_id(seed)
            card_id = base_id
            suffix = 2
            while card_id in reserved_ids or card_id in assigned_ids:
                card_id = f"{base_id}-{suffix}"
                suffix += 1
        assigned_ids.add(card_id)
        first_seen = min(
            (history[key] for key in known if key in history), default=now.isoformat())
        if track_sightings:
            history.update(dict.fromkeys(known, first_seen))
            card_ids.update(dict.fromkeys(known, card_id))
        # Don't fill current fields or reuse photos from stale duplicates.
        visible = fresh or group
        listings = [member.listing for member in visible]
        combined = {attr: next((getattr(row, attr) for row in listings if getattr(row, attr)), "")
                    for attr in ("sex", "breed", "age", "description")}
        facts = {}
        for row in reversed(listings):
            facts.update(row.facts)
        # A source default must not override an explicit location on a cross-post.
        if not facts.get("Ort"):
            default_location = next((member.source.default_location for member in visible
                                     if member.source.default_location), "")
            if default_location:
                facts["Ort"] = default_location
        display_date, date_kind = card_date(listings, facts, first_seen)
        links = {}
        for member in group:
            links.setdefault(
                (member.source.key, url_key(member.listing.url)), member)
        cards.append({"id": card_id, "name": primary.name, "links": list(links.values()),
                      "first_seen": first_seen, "recent": bool(fresh and first_seen >= cutoff),
                      "display_date": display_date, "date_kind": date_kind,
                      "date_label": DATE_LABELS[date_kind],
                      "stale": not fresh, "facts": facts, "aliases": known, **combined,
                      "sex_categories": sex_categories(listings),
                      "health_badges": health_badges(listings),
                      "images": list(dict.fromkeys(image for row in listings for image in row.images))})
    cards.sort(key=lambda card: card["name"].casefold())
    cards.sort(key=lambda card: local_date(card["display_date"]), reverse=True)
    cards.sort(key=lambda card: card["stale"])
    return cards


def archive_for(previous: dict, current: list[dict], statuses: list[dict], now: datetime) -> list[dict]:
    # Current cards include stale snapshots. As long as any of a cat's known
    # listings still exists (even on a failed source), don't archive the cat.
    visible = set().union(*(card["aliases"] for card in current))
    archive = [entry for entry in previous.get("archive", [])
               if visible.isdisjoint(entry["aliases"])]
    for card in cards_for(previous, statuses, now, track_sightings=False):
        if not visible.isdisjoint(card["aliases"]):
            continue
        sources = {
            member.source.name: member.source.url for member in card["links"]}
        archive.append({"name": card["name"], "aliases": sorted(card["aliases"]),
                        "image": next(iter(card["images"]), ""), "sources": sources,
                        "disappeared_at": now.isoformat()})
    archive.sort(key=lambda entry: (
        entry["name"].casefold(), entry["aliases"]))
    archive.sort(key=lambda entry: entry["disappeared_at"], reverse=True)
    return archive
