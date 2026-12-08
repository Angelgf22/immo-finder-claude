---
name: search
description: Assisted ImmoScout24 search for immo-finder. Opens a search built from the user's profile in their browser, reads all result pages, filters on what the results show, opens only the most promising new listings, triages them with a cheap model and ranks the best 30 for review. Run after /immo-finder:setup.
argument-hint: "[max listings to open, default from profile]"
disable-model-invocation: true
allowed-tools: Read, Write, Bash(python *), Agent
model: sonnet
effort: medium
---

# immo-finder search

Run this conversation in English. You are an assistant acting in the user's own browser, **not a crawler**: one search built from the user's own profile, a capped number of listings, only while the user is here.

## Files

- Profile: `${CLAUDE_PLUGIN_DATA}/profile.json` — if missing, tell the user to run `/immo-finder:setup` and stop.
- Store: `${CLAUDE_PLUGIN_DATA}/listings.json`
- Run folder: `${CLAUDE_PLUGIN_DATA}/runs/<YYYYMMDD-HHMM>/` (create it) for `search.json`, `page_<n>.json`, `raw.json`, `batch*.json`, `triage_<n>.json`
- Search URL builder: `python "${CLAUDE_PLUGIN_ROOT}/scripts/search_url.py" build --profile … --cache …`
- Extraction snippets (read the file, run its content with the browser's JavaScript tool): `${CLAUDE_PLUGIN_ROOT}/scripts/extract_results.js`, `${CLAUDE_PLUGIN_ROOT}/scripts/extract_expose.js`
- Runner: `python "${CLAUDE_PLUGIN_ROOT}/scripts/search_run.py" <command> …` (prints JSON)
- Scoring runner: `python "${CLAUDE_PLUGIN_ROOT}/scripts/score_run.py" <command> …` (prints JSON); API cache in `${CLAUDE_PLUGIN_DATA}/cache/`; reports in `${CLAUDE_PLUGIN_DATA}/reports/`
- German template: `${CLAUDE_PLUGIN_DATA}/messages/template.de.md`

Use the browser stored in `profile.browser` (`chrome-extension` → Claude in Chrome tools; `built-in` → the desktop app's browser tools). If those tools are not available, say so and offer the other browser; do not continue without one.

## Rules

- Hard limits: at most `run.max_listings_per_run` listings opened per run (default 45, never more than 60, even if the user asks for more); at most 30 result pages; one browser tab; `pause` between every page you open.
- **CAPTCHA, block page, login wall or anything unexpected → stop immediately**, tell the user what you see, and wait for them. Never try to solve or bypass a CAPTCHA.
- **Cookie banner:** do not choose for the user. Ask them to pick (suggest rejecting non-essential cookies), then continue.
- Read only. Never click contact, save, favourite or any other button that changes something.
- Do not pass a `model` or `effort` override when launching agents.

## Steps

1. **Start.** Run `search_run.py stats --store …` and tell the user in one line what is already known ("Seen so far: 120 · applied: 4 · waiting for Plus: 3"). Say that a run usually takes 5–10 minutes, that you will post progress, and that nothing is sent to anyone.
2. **Search URL.** Run `search_url.py build`. Save the output as `search.json`. Show the `filters` and the area (`label`) in one line. If `urls` is empty, ask the user to open their search on ImmoScout24 sorted by newest and use that tab's URL instead.
3. **Read all result pages.** For each URL in `urls` (one per district, or one radius search): navigate the tab to it, then repeat:
   - run `extract_results.js`, save to `page_<n>.json`, run `results --store … --profile … --results page_<n>.json`;
   - `blocked` → stop (see Rules). `no_results_list` on the first page → navigate to `fallback.url` instead (if any) and continue there;
   - stop this URL when `next_page` is empty, after `max_pages` pages, or when **two pages in a row** report `nothing_new` (everything older was read in earlier runs);
   - otherwise `pause`, then navigate to `https://www.immobilienscout24.de` + `next_page`.
   Post one progress line per few pages ("page 6/14 · 38 new candidates").
4. **Pick.** Run `pick --store … --profile …`, adding `--center <lat>,<lon> --radius <radius_km>` when `search.json` has a `center`. If `to_open` is empty, say there is nothing new worth opening and show the stats (step 10). Otherwise tell the user how many listings you will open and the `estimated_minutes`.
5. **Open listings.** For each id in `to_open`, in order:
   - run `pause` (1–2 s);
   - navigate the same tab to `https://www.immobilienscout24.de/expose/<id>`;
   - run `extract_expose.js`; if the result has `blocked: true` or `unknownPage: true`, stop and tell the user;
   - collect the result.
   Give a one-line progress update every few listings ("12/45 read"). Save all results as a JSON list to `raw.json`.
6. **Filter and triage.** Run `ingest --store … --profile … --raw … --batch-out batch.json`. It rejects clear mismatches, sets Plus-only listings aside (they come back when their window ends) and writes `triage_parts`. Launch one `immo-finder:triage` agent per part **in parallel** (same message), each with its part file and its own output `triage_<n>.json`. Then run `apply-triage --store … --batch batch.json --triage triage_1.json --triage triage_2.json …`. Mention any `problems` in one line.
7. **Finalists** (no API calls). Run `score_run.py finalists --store … --profile … --out finalists.json`. It ranks everything that passed triage using the triage model's commute estimate, drops listings whose estimate is clearly over the limit, and keeps the best 30.
8. **Area data and real routes for the finalists only** (the browser is no longer needed). Run `score_run.py enrich --store … --profile … --cache … --only finalists.json`. It looks up stations, supermarkets, parks and bars nearby (OpenStreetMap) and the real public-transport route with transfers (Transitous, at most 5 s per request; after two failures it keeps the estimates). Mention `problems` in one line.
9. **Score.** Run `score_run.py score --store … --profile … --template-de … --batch-out scorer_batch.json --only finalists.json`. If `to_scorer` > 0, launch `immo-finder:scorer` with that batch and `scores.json` as output, then run `apply-scores --store … --batch scorer_batch.json --scores scores.json --final-out final_batch.json`. The scored listings are now ready for review. (The Opus final check runs later, in `/immo-finder:apply`, only for the flats the user likes.)
10. **Report.** Run `score_run.py report --store … --out "${CLAUDE_PLUGIN_DATA}/reports/<run>.md" --since <run start>` and show the top 10 rows of the Markdown table in chat (the full report is in the file). Then add:
    - the run's numbers from `stats` ("Seen so far: 165 (+45 today) · ready for review: 30 · applied: 4 · waiting for Plus: 6");
    - how many promising listings were left unopened for the next run (`left_for_next_run` from `pick`);
    - that area facts are approximate (© OpenStreetMap contributors) and commutes marked "est." are estimates; routes are from Transitous.
11. **Next step:** `/immo-finder:review` to like or dislike the shortlisted flats. Suggest running search again later — new listings appear all day and speed matters.
