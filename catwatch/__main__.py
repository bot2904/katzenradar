import argparse
import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from .catalog import (
    RECENT_DAYS, VIENNA, AllSourcesFailed, archive_for, archive_id, cards_for,
    load_state, local_date,
    refresh, save_state,
)
from .feed import write_feeds
from .sources import SOURCES

WEB = Path(__file__).resolve().parents[1] / "web"


def austria(iso: str, date_only: bool = False) -> str:
    if date_only:
        return local_date(iso).strftime("%d.%m.%Y")
    local = datetime.fromisoformat(iso).astimezone(VIENNA)
    return local.strftime("%d.%m.%Y, %H:%M %Z")


def render(output: Path, cards: list[dict], archive: list[dict], statuses: list[dict], now: datetime, photos: bool) -> None:
    env = Environment(loader=FileSystemLoader(WEB), autoescape=select_autoescape(),
                      undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    env.filters["austria"] = austria
    archive = [{**card, "id": archive_id(card)} for card in archive]
    locations = sorted({card["facts"]["Ort"] for card in cards if card["facts"].get("Ort")},
                       key=lambda value: (value.casefold(), value))
    page = env.get_template("index.html").render(
        cards=cards, archive=archive, statuses=statuses, now=now.isoformat(), photos=photos,
        locations=locations,
        current=sum(not card["stale"] for card in cards),
        recent=sum(card["recent"] for card in cards),
        recent_days=RECENT_DAYS,
        attention=sum(status["status"] in {
                      "stale", "failed", "partial"} for status in statuses),
    )
    output.mkdir(parents=True, exist_ok=True)
    for name in ("site.css", "filter.js", "llms.txt"):
        shutil.copyfile(WEB / name, output / name)
    (output / "index.html").write_text(page, encoding="utf-8")
    write_feeds(output, cards, archive, statuses, now.isoformat(), photos)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Refresh the adoption catalog and build static HTML and JSON.")
    parser.add_argument("--state", type=Path, default=Path(".cat-state.json"))
    parser.add_argument("--output", type=Path, default=Path("dist"))
    parser.add_argument("--no-photos", action="store_true",
                        help="Do not embed remote photos in the website.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    now = datetime.now(UTC).replace(microsecond=0)
    try:
        previous = load_state(args.state)
        state, statuses = refresh(SOURCES, previous, now)
    except AllSourcesFailed as exc:
        logging.error("%s", exc)
        return 1
    cards = cards_for(state, statuses, now)
    state["archive"] = archive_for(previous, cards, statuses, now)
    render(args.output, cards, state["archive"],
           statuses, now, photos=not args.no_photos)
    save_state(args.state, state)
    logging.info("Built %d current and %d archived listings in %s",
                 len(cards), len(state["archive"]), args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
