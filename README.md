# Katzenradar Graz & Steiermark

A German-language adoption catalog for Graz and Styrian cat listings. GitHub Actions fetches the listings and deploys a static site: no server, system cron job, or SMTP account. The site includes source filters, original listing links, and a “Neu entdeckt” label for listings first seen in the last seven days. The first run establishes the baseline, so all listings found then are initially marked new.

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

The schedule in [`.github/workflows/pages.yml`](.github/workflows/pages.yml) is **06:17 and 18:17 Europe/Vienna**. Scheduled runs are best-effort, and GitHub can disable schedules in inactive public repositories. Use the same workflow for a manual refresh.

The workflow creates a separate `cat-monitor-state` branch for first-seen history and source snapshots. Keep the branch when updating the project; deleting it resets history. The `github-pages` deployment uploads only `dist/`. In a public repository the state branch is also public; it contains listing excerpts and metadata, not credentials. Before publishing, confirm you may display the sources' content and images. To skip embedding photos, set the Actions repository variable `PAGES_NO_PHOTOS` to `true`. Photos are linked from the original hosts, not downloaded or rehosted.

## Sources and failures

Six sources are fetched: the two Katzenhilfe Graz pages, Arche Noah Graz, Landestierschutzverein (cats only), Tiereck Wolfsberg, and SOS Katze. **Willhaben is linked but not fetched** because its [robots.txt](https://www.willhaben.at/robots.txt) prohibits automated access without permission. Some shelter sources include listings outside Styria; check the location provided in the original listing.

“New” means new to this index, not necessarily newly posted. Cards are deduplicated by original link, or by matching names and a shared photo URL, not by name alone. Joint listings stay together. The original source is authoritative for adoption, availability, and contact.

A failed overview leaves that source's last snapshot visibly marked as stale; a failed individual detail page still leaves the index card visible with the metadata from the overview. A recognized empty overview replaces the old snapshot. If every source fails, the workflow stops without replacing the existing site or saving a new snapshot. Fetch errors are logged in the Actions build job. If a shelter updates its markup, adjust its adapter in [`catwatch/sources.py`](catwatch/sources.py) and the corresponding tests.
