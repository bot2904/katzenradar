{
  "id": "f34bdeb7",
  "title": "Build a cron-driven cat shelter monitor with email alerts",
  "tags": [
    "feature",
    "cat-shelters"
  ],
  "status": "open",
  "created_at": "2026-12-18T23:39:16.789Z"
}

## Goal
Monitor adoptable cats from Graz and Styrian listings and email a digest of cats that have not been reported before.

## Initial sources
- [Katzenhilfe Graz – Vermittlungstiere](https://katzenhilfe-graz.at/vermittlungstiere/)
- [Katzenhilfe Graz – Externe Vermittlung](https://katzenhilfe-graz.at/externe-vermittlung/)
- [Arche Noah Graz – Katzenvergabe](https://www.aktivertierschutz.at/katzenvergabe/)
- [Landestierschutzverein – Zu vergeben](https://www.landestierschutzverein.at/wp/zu-vergeben/) — cats only
- [Tiereck Wolfsberg – Katzen](https://www.tiereck.at/katzen/)
- [SOS Katze – Zuhause gesucht](https://soskatze.at/zuhause-gesucht)
- [Willhaben – Hauskatzen in der Steiermark](https://www.willhaben.at/iad/kaufen-und-verkaufen/marktplatz/katzen/hauskatzen-4969?areaId=6&sfId=8a888438-c476-442d-b5ba-4f36a18f8e50&rows=30&isNavigation=true)

## Fetching and deduplication
- Run headlessly on Debian. Each cron invocation runs one check and exits. Set the schedule in cron at deployment time (roughly twice a day); do not hard-code it. No preference for programming language or state storage.
- Give source-specific fetchers a shared interface. Return currently available cats in a common format: name, description, image URLs, listing URL, sex/gender, breed, age, and any other metadata the source provides. Allow missing fields.
- Deduplicate within each source and merge cross-source listings when they can be reliably identified as the same cat. Persist which cats have been reported across runs; do not email a cat again if it disappears and later returns.

## Email and error handling
- On the first run, send one digest containing all currently listed cats from sources that were fetched successfully. On later runs, send one digest if there are new cats; otherwise send no email.
- Make SMTP settings and digest recipients configurable. For each cat, show a photo inline when available, its name, sex/gender, a link to its listing, and all other available metadata.
- Mark cats as reported only after the SMTP server accepts the digest, so a failed send can be retried on the next run.
- If a fetcher fails, write the error to a log file and continue with the other sources. Include a summary of fetcher failures at the end of any digest sent for that run. If there are no new cats, log the failures without sending an error-only email.
