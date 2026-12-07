# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

`1.0.0` will be tagged after the first supervised end-to-end run on a live ImmoScout24 contact form.

## [0.1.0] — 2026-12-07

### Added
- `/immo-finder:setup`: guided profile for any German city (household, budget, dates, features, districts or commute, area priorities, application details), browser choice and CAPTCHA notice; profile validation with warnings.
- `/immo-finder:message`: landlord message written by an Opus agent; edit the English master, German regenerated; guidelines in `references/message-guidelines.md`.
- `/immo-finder:search`: assisted reading of the user's open search, read-only page extractors, normalised listing records, deterministic hard filters, Haiku triage, OpenStreetMap area facts, commute times (VBB, Transitous, estimate fallback), explainable base score, Sonnet scoring texts and Opus final check.
- `/immo-finder:review`: like / dislike / later cards, Plus-only waiting window, dislike-reason feedback.
- `/immo-finder:apply`: per-listing message composition with safety checks, per-run and per-day caps, recheck before sending, batch confirmation, user-solved CAPTCHAs, result tracking.
- Local JSON store with status history; all user data kept in `${CLAUDE_PLUGIN_DATA}`.
- Unit tests on synthetic data, including checks that every skill and agent pins an allowed model; GitHub Actions CI; MIT licence.
