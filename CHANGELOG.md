# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

`1.0.0` will be tagged after the first supervised end-to-end run on a live ImmoScout24 contact form.

### Changed
- Search finds the 30 best new listings across all results ([#1](https://github.com/angelgf22/immo-finder-claude/issues/1)):
  - the search URL is built from the profile (warm rent, rooms, size, required features; one URL per Berlin district, a radius around the commute destination, or the whole city) with a radius fallback;
  - every result page is read and pre-filtered on what it shows (rent, rooms, size, swap and WBS titles) before any listing is opened; the rest is ranked by distance, price, size and photos;
  - up to 45 listings are opened per run (hard cap 60); triage runs in parallel parts of 15; the best 30 reach review;
  - Plus-only listings are set aside when the user has no MieterPlus and come back when their window ends;
  - `search_run.py stats` counts listings seen, opened, applied and waiting, shown at the start and end of a run.
- Faster search ([#2](https://github.com/angelgf22/immo-finder-claude/issues/2)):
  - the triage model (Haiku) estimates commute minutes and transfers for every listing; no API calls at that stage;
  - `score_run.py finalists` drops listings whose estimate is clearly over the limit (+25 %) and keeps the best 30; only they get area data and a real route;
  - commute routes come from Transitous only (VBB REST dropped), 5 s timeout, departure sent in UTC, transfers recorded; after two failures in a row the run keeps the estimates; Overpass time-out 15 s with the same rule;
  - pauses: 1–2 s while searching, 5–15 s between applications;
  - the Opus final check moved from search to `/immo-finder:apply` and runs only on the liked listings about to be sent, in parallel parts of 8;
  - the run time is estimated after picking and shown to the user; transfers appear on cards and in the report.
- More precise criteria and a scam-risk indicator ([#3](https://github.com/angelgf22/immo-finder-claude/issues/3)):
  - budget is asked as a free amount; `/immo-finder:setup budget` changes only the rent;
  - `search.no_ground_floor` and `search.max_floor_without_elevator`, with a floor parser (EG, Hochparterre, Souterrain, "3 von 5", DG); unclear floors go to triage;
  - `location.commute.max_transfers`: real routes with more transfers are dropped (estimates get one transfer of slack), fewer transfers score higher;
  - `search.extra_wishes` (free text): triage rejects only a clearly contradicted **must**, the scorer weighs the rest;
  - scam-risk indicator 🟢🟡🔴 per listing (`scripts/scam.py`): triage scam signals, rent per m² far below the city's usual (median of listings seen, from 15 samples), deposit above the legal maximum, few photos, hidden address, very short text; shown on cards and in the report.
- Fast flow: like now, apply in one batch afterwards ([#4](https://github.com/angelgf22/immo-finder-claude/issues/4)):
  - review cards show the German greeting and opening line (with an English mirror) that will be added to the approved template; a Like records consent to exactly that text;
  - `/immo-finder:apply` sends all liked flats in one batch without per-listing confirmation; flats whose text changed after the Like (e.g. fixed by the final check) are listed in `needs_new_ok` and asked again;
  - one question per batch: whether the plugin may tick the privacy-notice checkbox; CAPTCHAs stay with the user; rent or date changes outside the profile skip the flat;
  - defaults: 30 applications per run and per day (hard cap 30).

## [0.1.0] — 2026-12-07

### Added
- `/immo-finder:setup`: guided profile for any German city (household, budget, dates, features, districts or commute, area priorities, application details), browser choice and CAPTCHA notice; profile validation with warnings.
- `/immo-finder:message`: landlord message written by an Opus agent; edit the English master, German regenerated; guidelines in `references/message-guidelines.md`.
- `/immo-finder:search`: assisted reading of the user's open search, read-only page extractors, normalised listing records, deterministic hard filters, Haiku triage, OpenStreetMap area facts, commute times (VBB, Transitous, estimate fallback), explainable base score, Sonnet scoring texts and Opus final check.
- `/immo-finder:review`: like / dislike / later cards, Plus-only waiting window, dislike-reason feedback.
- `/immo-finder:apply`: per-listing message composition with safety checks, per-run and per-day caps, recheck before sending, batch confirmation, user-solved CAPTCHAs, result tracking.
- Local JSON store with status history; all user data kept in `${CLAUDE_PLUGIN_DATA}`.
- Unit tests on synthetic data, including checks that every skill and agent pins an allowed model; GitHub Actions CI; MIT licence.
