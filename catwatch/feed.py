"""Serialize the public catalog, not the upstream snapshots or identity history."""

import json
from pathlib import Path

from .catalog import RECENT_DAYS


def write_feeds(output: Path, cards: list[dict], archive: list[dict],
                statuses: list[dict], refreshed_at: str, photos: bool) -> None:
    header = {"schema_version": 1, "refreshed_at": refreshed_at}
    entries = []
    for card in cards:
        entry = {key: card[key] for key in (
            "id", "name", "sex_categories", "description", "facts", "recent",
            "stale", "display_date", "date_kind",
        )}
        entry.update(
            {key: card[key] or None for key in ("sex", "age", "breed")})
        entry.update(
            page_url=f"./#{card['id']}",
            location=card["facts"].get("Ort") or None,
            first_seen_at=card["first_seen"],
            health_badges=[{"label": label, "kind": kind}
                           for label, kind in card["health_badges"]],
            original_listings=[{
                "source": member.source.key,
                "name": member.listing.name,
                "url": member.listing.url,
                "stale": member.stale,
            } for member in card["links"]],
        )
        if photos and card["images"]:
            entry["photo_url"] = card["images"][0]
        entries.append(entry)

    sources = [{
        "key": entry["source"].key,
        "name": entry["source"].name,
        "url": entry["source"].url,
        "status": entry["status"],
        "snapshot_at": entry["last_ok"],
    } for entry in statuses]
    archived = [{
        "id": card["id"],
        "page_url": f"./#{card['id']}",
        "name": card["name"],
        "disappeared_at": card["disappeared_at"],
        "sources": card["sources"],
        **({"photo_url": card["image"]} if photos and card["image"] else {}),
    } for card in archive]
    for name, feed in (
        ("listings.json", {
            **header, "sources": sources, "listings": entries,
            "archive_url": "archive.json", "recent_window_days": RECENT_DAYS,
            "notes": {
                "availability": "The catalog does not verify availability. Check the original listing or shelter.",
                "recent": "First seen by Katzenradar within the window and not stale; not necessarily newly posted.",
                "stale": "Retained from an older source snapshot after a failed refresh.",
                "location": "Listed location if available; otherwise Graz for Katzenhilfe Graz, Arche Noah and Landestierschutzverein, or null for other sources.",
            },
        }),
        ("archive.json", {
            **header, "archive": archived,
            "notes": {
                "disappeared_at": "First refresh that no longer found the listing; not an adoption date.",
                "adoption": "Adoption is unconfirmed. The listing may have been reserved or withdrawn.",
            },
        }),
    ):
        (output / name).write_text(
            json.dumps(feed, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
