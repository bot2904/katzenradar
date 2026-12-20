# Katzenradar Graz & Steiermark

A German-language adoption catalog for Graz and Styrian cat listings. GitHub Actions fetches the listings and deploys a static site: no server, system cron job, or SMTP account. The site includes source and gender filters (Kater, Kätzin), original listing links, and a “Neu entdeckt” label for listings first seen in the last seven days. The first run establishes the baseline, so all listings found then are initially marked new.

## Preview locally

With [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer:

```sh
uv run --locked python -m catwatch
uv run --locked python -m http.server 8000 --directory dist
```

Open <http://localhost:8000>. The refresh needs internet access; the site itself is static. Local state is stored in `.cat-state.json`, outside the publishable `dist/` folder. Use `--no-photos` to render without embedding remote images.

Offline tests:

```sh
uv run --locked python -m unittest discover -s tests -v
```

## Deploy on GitHub Pages

1. Push the project to the intended GitHub repository’s default branch. The repository and plan must support GitHub Pages.
2. In **Settings → Pages → Build and deployment**, select **GitHub Actions** as the source. Ensure the workflow token can create and update the `cat-monitor-state` branch; do not require pull requests on that state branch.
3. In **Actions → Refresh cat listings and deploy Pages**, choose **Run workflow** from the default branch. The `github-pages` deployment links to the resulting site.

The workflow in [`.github/workflows/pages.yml`](.github/workflows/pages.yml) is scheduled daily at **04:30, 10:30, 16:30, and 22:30 Europe/Vienna** and also runs whenever commits are pushed to `main`. Scheduled runs are best-effort, and GitHub can disable schedules in inactive public repositories. Use the same workflow for a manual refresh.

The workflow creates a separate `cat-monitor-state` branch for first-seen history and source snapshots. Keep the branch when updating the project; deleting it resets history. The `github-pages` deployment uploads only `dist/`. In a public repository the state branch is also public; it contains listing excerpts and metadata, not credentials. Before publishing, confirm you may display the sources' content and images. To skip embedding photos, set the Actions repository variable `PAGES_NO_PHOTOS` to `true`. Photos are linked from the original hosts, not downloaded or rehosted.

## Machine-readable catalog

Each build publishes [listings.json](https://bot2904.github.io/katzenradar/listings.json) and a separate [archive.json](https://bot2904.github.io/katzenradar/archive.json). Both are UTF-8 snapshots with `schema_version` and `refreshed_at` (ISO 8601). They are also available beside `index.html` in a local preview. The feeds contain public card data only, not the saved state. `--no-photos` also omits photo URLs from the feeds.

- `listings` contains the same cards as the page, including stale cards. Use `id` rather than `name` to identify a card across refreshes; a merge or split can change card IDs. `sex_categories` contains `kater`, `kaetzin`, both for mixed listings, or neither when unknown. `location` is the listed location when available. Otherwise it defaults to Graz for Katzenhilfe Graz (including external listings), Arche Noah and Landestierschutzverein, and is `null` for other sources. `original_listings` contains source keys, URLs and individual stale flags; `sources` describes those keys, including status and the time of each retained snapshot (`snapshot_at`, if any).
- `first_seen_at` is tracked separately from `display_date`, whose `date_kind` is `published`, `intake`, or `first_seen`. `recent` uses the last `recent_window_days` (seven days) of first sightings, excluding stale cards. Neither a recent card nor a successful source refresh verifies present availability. The feeds include `notes` explaining these distinctions.
- `archive` contains listings no longer found at the monitored sources. `disappeared_at` records the first refresh that found them missing; it does not confirm adoption. Archive links go to the last known source overviews.

The browser can share a filtered view by copying the address bar URL, for example [new female listings with Graz as the location](https://bot2904.github.io/katzenradar/?sex=kaetzin&location=Graz&recent=1). Supported query parameters are `q` (text), `source` (source key), `sex` (`kater` or `kaetzin`), `location` (an exact catalog location), and `recent=1`. Card links (`page_url` in the feeds) open the unfiltered catalog at that card; they can be resolved relative to the feed URL. Archived cards have their own links.

The site publishes a short [llms.txt](https://bot2904.github.io/katzenradar/llms.txt) guide pointing to the feeds and explaining how to interpret them. It is discoverable in the page metadata and footer, and does not duplicate the listing data.

## Sources and failures

Six sources are fetched: the two Katzenhilfe Graz pages, Arche Noah Graz, Landestierschutzverein (cats only), Tiereck Wolfsberg, and SOS Katze. **Willhaben is linked but not fetched** because its [robots.txt](https://www.willhaben.at/robots.txt) prohibits automated access without permission. Some shelter sources include listings outside Styria; check the location provided in the original listing.

“New” means new to this index, not necessarily newly posted. Cards are deduplicated by original link, or by matching names and a shared photo URL, not by name alone. Joint listings stay together. The original source is authoritative for adoption, availability, and contact.

Cards show the original page’s publication date for Katzenhilfe Graz or the shelter intake date for Arche Noah Graz when available. Neither date confirms how long the cat has been available for adoption. Other cards show when Katzenradar first saw the listing. Cards are sorted by the displayed date, newest first, with stale listings last. The “Neu entdeckt” label still uses our first-seen date for all sources.

Health badges flag explicit mentions of FIP, FIC (bladder inflammation), or a kidney diet, plus positive or borderline Corona/FIP tests and positive FIV or FeLV tests. Detection uses the full listing text when available and structured test fields. A Corona/FIP result is shown separately from reported FIP; a kidney diet does not imply a diagnosis. No badge does not mean a cat is healthy or tested. Check the original listing, especially for a group of cats.

The archive below the current listings shows cats we no longer find in any monitored listing, most recently removed first. “Nicht mehr gelistet” does not confirm adoption: a listing might be reserved or withdrawn. The date is the first refresh that found the listing missing, not the adoption date. Failed refreshes don't count as removals. When a matching listing returns, it leaves the archive and keeps its original first-seen date. The archive uses the previous saved snapshot as its baseline; older disappearances cannot be backfilled.

A failed overview leaves that source's last snapshot visibly marked as stale; a failed individual detail page still leaves the index card visible with the metadata from the overview. A recognized empty overview replaces the old snapshot. If every source fails, the workflow stops without replacing the existing site or saving a new snapshot. Fetch errors are logged in the Actions build job. If a shelter updates its markup, adjust its adapter in [`catwatch/sources.py`](catwatch/sources.py) and the corresponding tests.
