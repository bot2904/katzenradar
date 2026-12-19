{
  "id": "f34bdeb7",
  "title": "Publish a Styrian cat adoption website with GitHub Actions",
  "tags": [
    "feature",
    "cat-shelters"
  ],
  "status": "closed",
  "created_at": "2026-12-18T23:39:16.789Z"
}

## Goal
Monitor adoptable cats from Graz and Styrian listings and publish a static German-language GitHub Pages site instead of sending email. Run twice daily via GitHub Actions, with manual refresh available.

## Sources
- [Katzenhilfe Graz – Vermittlungstiere](https://katzenhilfe-graz.at/vermittlungstiere/)
- [Katzenhilfe Graz – Externe Vermittlung](https://katzenhilfe-graz.at/externe-vermittlung/)
- [Arche Noah Graz – Katzenvergabe](https://www.aktivertierschutz.at/katzenvergabe/)
- [Landestierschutzverein – Zu vergeben](https://www.landestierschutzverein.at/wp/zu-vergeben/) — cats only
- [Tiereck Wolfsberg – Katzen](https://www.tiereck.at/katzen/)
- [SOS Katze – Zuhause gesucht](https://soskatze.at/zuhause-gesucht)
- [Willhaben – Hauskatzen in der Steiermark](https://www.willhaben.at/iad/kaufen-und-verkaufen/marktplatz/katzen/hauskatzen-4969?areaId=6) — link only; its robots.txt prohibits automated access without permission.

## Behavior
- Show currently available listings with photos where available, metadata, the original listing, and source freshness. Handle missing fields and keep joint listings together.
- Deduplicate conservatively. Persist first-seen dates across scheduled runs and do not mark a known listing as new when it reappears.
- If one source fails, keep its previous snapshot visibly marked as stale and update the rest. If every source fails, keep the existing deployment. Log errors in GitHub Actions.
- Include local preview and deployment instructions in `README.md`.

## Verification
- Verified all six fetchable sources live, 14 offline tests, and state branch creation and restoration against an isolated Git remote.
- Enabled GitHub Pages with GitHub Actions and enforced HTTPS. The [first run](https://github.com/bot2904/katzenradar/actions/runs/50415506225) succeeded; [Katzenradar](https://bot2904.github.io/katzenradar/) served 48 listings.
- Scheduled refreshes are configured at 06:17 and 18:17 Vienna time with manual dispatch.
