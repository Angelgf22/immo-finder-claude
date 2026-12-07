---
name: search
description: Assisted ImmoScout24 search for immo-finder. Reads the search results the user has open in their browser, opens a small capped number of new listings at human pace, filters them against the profile and triages them with a cheap model. Run after /immo-finder:setup.
argument-hint: "[max listings, default from profile]"
disable-model-invocation: true
allowed-tools: Read, Write, Bash(python *), Agent
model: sonnet
effort: medium
---

# immo-finder search

Run this conversation in English. You are an assistant acting in the user's own browser, **not a crawler**: only the search the user opened, only a few listings, only while the user is here.

## Files

- Profile: `${CLAUDE_PLUGIN_DATA}/profile.json` — if missing, tell the user to run `/immo-finder:setup` and stop.
- Store: `${CLAUDE_PLUGIN_DATA}/listings.json`
- Run folder: `${CLAUDE_PLUGIN_DATA}/runs/<YYYYMMDD-HHMM>/` (create it) for `results.json`, `raw.json`, `batch.json`, `triage.json`
- Extraction snippets (read the file, run its content with the browser's JavaScript tool): `${CLAUDE_PLUGIN_ROOT}/scripts/extract_results.js`, `${CLAUDE_PLUGIN_ROOT}/scripts/extract_expose.js`
- Runner: `python "${CLAUDE_PLUGIN_ROOT}/scripts/search_run.py" <command> …` (prints JSON)
- Scoring runner: `python "${CLAUDE_PLUGIN_ROOT}/scripts/score_run.py" <command> …` (prints JSON); API cache in `${CLAUDE_PLUGIN_DATA}/cache/`; reports in `${CLAUDE_PLUGIN_DATA}/reports/`
- German template: `${CLAUDE_PLUGIN_DATA}/messages/template.de.md`

Use the browser stored in `profile.browser` (`chrome-extension` → Claude in Chrome tools; `built-in` → the desktop app's browser tools). If those tools are not available, say so and offer the other browser; do not continue without one.

## Rules

- Hard limits: at most `run.max_listings_per_run` listings per run (default 10, never more than 20, even if the user asks for more); one browser tab; `pause` between every page you open.
- **CAPTCHA, block page, login wall or anything unexpected → stop immediately**, tell the user what you see, and wait for them. Never try to solve or bypass a CAPTCHA.
- **Cookie banner:** do not choose for the user. Ask them to pick (suggest rejecting non-essential cookies), then continue.
- Read only. Never click contact, save, favourite or any other button that changes something.
- Do not pass a `model` or `effort` override when launching agents.

## Steps

1. **Remind:** "Stay nearby: ImmoScout24 may show a CAPTCHA you'll need to solve."
2. **Search page.** Ask the user to open their ImmoScout24 search (their saved search, or set city and filters themselves) **sorted by newest** ("Aktualität (neueste zuerst)") in the browser, and to say when ready. If no ImmoScout24 tab is open, open https://www.immobilienscout24.de for them. Recommend they also set the price and room filters on ImmoScout24 itself — it saves time and pages.
3. **Read results.** Run `extract_results.js` on that tab. Save the JSON to `results.json`, then run `unseen --store … --profile … --results …`. If it reports `blocked`, stop (see Rules). If `to_open` is empty, say there is nothing new and offer to look at the next page (`next_page`) — only if the user agrees.
4. **Open listings.** For each id in `to_open`, in order:
   - run `pause` (15–45 s, random);
   - navigate the same tab to `https://www.immobilienscout24.de/expose/<id>`;
   - run `extract_expose.js`; if the result has `blocked: true` or `unknownPage: true`, stop and tell the user;
   - collect the result.
   Give the user a one-line progress update every few listings ("4/10 read").
   Save all results as a JSON list to `raw.json`.
5. **Filter.** Run `ingest --store … --profile … --raw … --results results.json --batch-out batch.json`. It rejects clear mismatches and writes the batch for triage.
6. **Triage.** If the batch has listings, launch the `immo-finder:triage` agent with the batch path and `triage.json` as output path (one call; batches above 10 listings → split into calls of ≤ 10). Then run `apply-triage --store … --batch … --triage …`. Mention any `problems` it reports in one line.
7. **Area data** (the browser is no longer needed). Run `score_run.py enrich --store … --profile … --cache …`. It geocodes each candidate (OpenStreetMap), looks up stations, supermarkets, parks and bars nearby, and the commute (VBB in Berlin/Brandenburg, otherwise an estimate). Slow public APIs: tell the user it may take a minute. Mention `problems` in one line.
8. **Score.** Run `score_run.py score --store … --profile … --template-de … --batch-out scorer_batch.json`. If `to_scorer` > 0, launch `immo-finder:scorer` with that batch and `scores.json` as output, then run `apply-scores --store … --batch scorer_batch.json --scores scores.json --final-out final_batch.json`.
9. **Final check.** If the shortlist is not empty, launch `immo-finder:final-check` with `final_batch.json` and `check.json` as output (at most 8 listings — never more), then run `apply-check --store … --batch final_batch.json --check check.json`.
10. **Report.** Run `score_run.py report --store … --out "${CLAUDE_PLUGIN_DATA}/reports/<run>.md" --since <run start>` and show the Markdown table in chat. Then add:
    - plus-only listings the user cannot contact yet (no Plus in profile), with the time they open;
    - how many new listings are left for the next run;
    - that area facts and commute are estimates (© OpenStreetMap contributors).
11. **Next step:** `/immo-finder:review` to like or dislike the shortlisted flats. Suggest running search again later — new listings appear all day and speed matters.
