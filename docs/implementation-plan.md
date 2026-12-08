# Implementation plan — phases 2 to 6

Status on 2026-12-07: phases 0 (research) and 1 (`setup`, `message`, profile validator) are done.
This plan covers everything left until a portfolio-ready 1.0.0.

## Principles that apply to every phase

- **Assisted mode** (see `research.md` § 6): the user starts every run, the plugin reads the search the user has open plus a capped number of listings, at human pace. CAPTCHAs: pause and wait for the user. Nothing is sent without explicit confirmation.
- **Scripts first, models second.** Parsing, normalising, filtering on numbers, distances and caching are deterministic Python (standard library only). Models only judge what needs language understanding. This keeps runs cheap and testable.
- **Cost ceiling:** Haiku, Sonnet, Opus only; Opus at most `high`; every skill and agent pins its model (enforced by `tests/test_plugin_structure.py`).
- **No personal or third-party data in the repo.** User data lives in `${CLAUDE_PLUGIN_DATA}`. Test fixtures are **synthetic** listings written by hand (never copied ImmoScout24 pages: landlord texts and photos belong to others).
- **Everything in English.**

## Data layout (`${CLAUDE_PLUGIN_DATA}`)

```
profile.json                 # phase 1
messages/template.{en,de}.md # phase 1
listings.json                # all listings ever seen, with status history
cache/geo/ cache/area/ cache/commute/   # API caches, keyed by rounded coordinates
reports/<YYYY-MM-DD-HHMM>.md # human-readable run reports
```

Bundled, non-personal datasets go in `datasets/` in the repo (not `data/`, which is git-ignored).

## Listing lifecycle

```
new ──hard filter──▶ rejected (reason)
 │
 └──▶ triaged ──Haiku──▶ rejected (reason) | unsure
          │
          └──▶ scored ──Sonnet──▶ shortlisted ──Opus check──▶ ready_for_review
                                                                    │
                                       disliked ◀── review ──▶ liked ──▶ waiting_exclusive (no Plus, < 48 h)
                                                                    │
                                                                    └──▶ applied | apply_failed (reason) | inactive
```

Every transition is stored with a timestamp, so a second run never processes or contacts the same listing twice.

---

## Phase 2 — `/immo-finder:search` + hard filters + Haiku triage — ✅ built 2026-12-07

Implemented: `scripts/extract_results.js`, `scripts/extract_expose.js` (checked on live pages), `scripts/listing.py`, `scripts/hard_filter.py`, `scripts/store.py`, `scripts/search_run.py`, `agents/triage.md`, `skills/search/SKILL.md`, profile `applicant.current_address` + `run` limits; tests on synthetic fixtures. Live finding: when the landlord gives no warm rent, `IS24.expose.totalRent` holds ImmoScout24's **estimate** — it is flagged `warm_rent_estimated`. The contact-form field set differs per listing (confirmed). Not yet run: a full `/immo-finder:search` session in Claude Code and the Haiku agent on real listings.

**Goal:** from the search the user has open, collect up to N new listings, extract them into compact JSON, and reject everything that clearly does not fit.

### 2.0 Live inspection — ✅ done 2026-12-07, see [immoscout-page-structure.md](immoscout-page-structure.md)
Key findings: result list and expose pages embed structured data (`IS24.resultList…`, `utag_data`, `IS24.expose`, `IS24.contactLayerModel`), so extraction is a small read-only script; Plus-only = `isFreemium` (48 h); WBS = `certificateOfEligibilityNeeded`; removed listings return HTTP 410; swap listings have no flag (text detection); the contact form needs the user's **current address** → add `applicant.current_address` to the profile. Contact-form DOM still to inspect while logged in (phase 5).

Original scope:
User opens ImmoScout24, logs in, opens any rental search. Read-only, 2–3 listings. Record in `docs/immoscout-page-structure.md`:
- result list: how listing IDs/URLs appear, sorting by newest, pagination;
- expose page: German labels and formats for every field below; whether the page embeds structured data (JSON / JSON-LD / a global JS object) that is easier to read than text;
- how a deactivated listing, a Tauschwohnung and an "exclusive" (Plus-only) listing look;
- the contact form: fields, which are required, the send button and the success message (inspect only; **do not send**).
Then write synthetic fixtures in `tests/fixtures/` that mimic the structure.

### 2.1 Listing model — `scripts/listing.py`
Compact record (≈ 30 fields): `id, url, city, district, postcode, street_visible, cold_rent, utilities, heating_costs, warm_rent, heating_included, deposit, rooms, living_space, floor, available_from, available_text, limited_until, furnished, fitted_kitchen, balcony, elevator, pets, wbs_required, swap_listing, exclusive, photo_count, active, contact_name, contact_salutation, description_excerpt (≤ 600 chars), first_seen, last_checked`.
Helpers to parse German formats: `1.234,56 €`, `ab sofort`, `nach Vereinbarung`, `01.03.2027`, `3,5 Zi.`, `Warmmiete` vs `Kaltmiete + NK + HK`.

### 2.2 Extraction
- Preferred: a small read-only JavaScript snippet (`scripts/extract_expose.js`) run through the browser's JavaScript tool, returning JSON.
- Fallback: page text → `scripts/parse_expose.py` (label-based parser).
- Both feed `listing.py` normalisation. Unknown or missing values become `null`, never guesses.

### 2.3 State store — `scripts/store.py`
`add`, `get`, `set-status`, `list --status`, `seen <id>`; atomic writes (write temp file, then rename); schema version field.

### 2.4 Deterministic hard filter — `scripts/hard_filter.py`
Budget, rooms, size, deposit, move-in window, duration, furnished, kitchen/balcony/elevator when `required`, included costs, WBS, swap listings, photo count, active. Output per listing: `pass` or `reject` + machine-readable reason (`over_budget`, `no_photos`, …). A `null` field never rejects; it goes to triage as `unknown`.

### 2.5 Haiku triage — `agents/triage.md` (`model: haiku`, `effort: high`)
Input: a batch of ≤ 10 compact listings (only those that passed 2.4) + the relevant profile fields. Reads the description excerpt for what numbers cannot show: "befristet", Zwischenmiete, Tausch, WBS mentioned in text, what the rent includes, "nur für Senioren/Studenten", scam signals (landlord abroad, payment before viewing, price far below area, keys by post).
Output: strict JSON per listing `{id, verdict: pass|reject|unsure, reasons[], corrections{}, scam_signals[]}` validated by `scripts/validate_agent_output.py`; invalid output → one retry, then `unsure`.

### 2.6 Skill — `skills/search/SKILL.md` (`model: sonnet`, `effort: medium`)
1. Check profile and browser; CAPTCHA reminder.
2. Ask the user to open their saved search (sorted by newest) or open ImmoScout24 for them to navigate; read the result list from the current tab.
3. Pick up to `max_listings_per_run` (default 10, hard cap 20) **unseen** listings; open each with a randomised 15–45 s pause; extract; store.
4. On CAPTCHA, login wall or unexpected page: stop, tell the user, wait.
5. Hard filter → Haiku triage → (phase 3) scoring → report.

### 2.7 Profile additions (schema stays v1, new optional section)
`run: { max_listings_per_run: 10, max_applications_per_run: 5, max_applications_per_day: 15 }` with validator limits.

**Tests:** German number/date parsing, label parser on fixtures, hard-filter rules (one test per reason), store transitions and dedup, agent-output validator.
**Done when:** on a real search, a run processes ≤ 10 new listings, each ends `rejected` with a reason or `triaged`; a second run skips them; a CAPTCHA pauses the run.

---

## Phase 3 — Area data, Sonnet scoring, Opus final check — ✅ built 2026-12-07

Implemented: `scripts/net.py` (cache, per-host pacing, identifying User-Agent), `scripts/geo.py` (Nominatim + Overpass with a mirror fallback), `scripts/commute.py` (VBB → Transitous → estimate), `scripts/score.py`, `scripts/score_run.py`, `agents/scorer.md` (Sonnet, medium), `agents/final-check.md` (Opus, high, ≤ 8 listings), `datasets/safety/` hook (no dataset shipped yet), steps 7–10 of the search skill; tests with mocked network.
Live checks: Nominatim ✅; Overpass main instance returned 502, mirror ✅ (hence the fallback); VBB REST answered in ~19 s once, then timed out / 503 → the estimate fallback is essential.
Transitous terms (read 2026-12-07): open-source + non-commercial only, User-Agent must contain app name, version and a contact URL, link to https://transitous.org/sources/, keep well under 720 plan requests/day. The provider is **off until `net.PROJECT_URL` is set** to the public repo. Its exact `plan` parameters still need a live check.
Not yet run: the scorer and final-check agents on real data; a safety dataset (licence check pending).

Original scope:

**Goal:** rank the listings that survived triage and prepare the per-listing message parts.

### 3.1 Geocoding — `scripts/geo.py`
Nominatim (OpenStreetMap): max 1 request/s, identifying User-Agent, cached. If the street is hidden, use postcode + district centroid and mark `precision: "area"`; distances then become approximate.

### 3.2 Area facts — `scripts/area.py` (Overpass)
One query per listing: nearest U-/S-Bahn/tram/train stop (walking minutes from distance), supermarkets within 500 m, parks within 500 m, bars/cafés/restaurants density within 400 m (lively vs residential), schools/Kitas within 1 km. Cached by coordinates rounded to ~100 m; back off on HTTP 429.

### 3.3 Commute — `scripts/commute.py`
Providers in order: VBB REST (Berlin/Brandenburg) → Transitous (Germany) → straight-line estimate. Bike/walk/car: straight-line × detour factor ÷ mode speed (labelled estimate). Only for listings that passed triage. Read Transitous' usage policy before enabling it; respect its limits.

### 3.4 Safety tables — `datasets/safety/`
- `berlin_bezirksregionen.json`: tier (lower / average / higher) per Bezirksregion from the police Kriminalitätsatlas tables.
- `pks_cities.json`: city-level crime rate tier for cities ≥ 100k inhabitants (BKA PKS).
- Built by `scripts/build_safety_tables.py` (developer-only); each file records source, year and licence. Check licences first.

### 3.5 Scoring
- `scripts/score.py`: deterministic base score 0–100 from priorities (weights by rank: 3-2-1), "preferred" features, commute margin, rent margin, data precision. Fully explainable: returns the points per criterion.
- `agents/scorer.md` (`model: sonnet`, `effort: medium`): reads listing + area facts + base score; writes a 2–3 line summary (pros/cons), may adjust the score by ±10 with a reason, and writes `greeting` and `listing_hook` (German + English) following `references/message-guidelines.md`.

### 3.6 Final check — `agents/final-check.md` (`model: opus`, `effort: high`)
Only the shortlist (top `≤ 8`). Verifies every claim in summaries and hooks is supported by listing data, checks the German, flags anything odd. Output: `ok` or concrete fixes. Shortlisted listings become `ready_for_review`.

### 3.7 Report
Table in chat + `reports/<timestamp>.md`: rank, district, warm rent, rooms, m², available from, commute, score, one-line summary, link, and the counts of rejected listings per reason.

**Tests:** score maths, cache hits/misses, provider fallback (HTTP mocked), Overpass response parsing, report rendering.
**Done when:** a run ends with a ranked shortlist whose every claim is traceable to data, at a predictable cost (Opus sees ≤ 8 listings per run).

---

## Phase 4 — `/immo-finder:review` (like / dislike) — ✅ built 2026-12-07

Implemented: `scripts/review_run.py` (`pending`, `decide`, `release`, `feedback`), `skills/review/SKILL.md` (Sonnet, low), tests. Dislike reasons are stored; using them to tune scoring is left for later. Not yet run inside Claude Code.

Original scope:

`skills/review/SKILL.md` (`model: sonnet`, `effort: low`).
- Shows `ready_for_review` listings as cards: district, warm rent, rooms, m², available from, commute, score, pros/cons, link (and photo link).
- `AskUserQuestion`, up to 4 listings per call: Like · Dislike · Decide later.
- Optional dislike reason (too far, too dark, price…) stored with the listing; later used as feedback for scoring.
- Exclusive listings without Plus: liked → `waiting_exclusive` with the date they open up.

**Later (v1.1):** local swipe page — `scripts/review_server.py` on `localhost` showing photos, writing decisions back to `listings.json`.

**Done when:** every shortlisted listing can be liked or disliked and the choice survives a restart.

---

## Phase 5 — `/immo-finder:apply` (confirmed applications) — ✅ built 2026-12-07 (live form run pending)

`skills/apply/SKILL.md` (`model: sonnet`, `effort: medium`, `disable-model-invocation: true`).
1. Load `liked` listings not yet applied; re-check each is still active (else `inactive`).
2. Assemble the German message: template + `greeting` + `listing_hook` (`scripts/compose_message.py`: no placeholder left, word count within limits).
3. **Batch confirmation:** show every listing with its full German message and the profile fields that will be entered; the user can deselect any. Nothing happens without a clear yes.
4. For each confirmed listing, at human pace: open, open the contact form, fill fields using `references/contact-form-mapping.md` (from 2.0). Missing required field → skip that listing and ask. CAPTCHA → pause for the user. Click send, verify the success message, set `applied` with timestamp.
5. Never: buy or tick paid add-ons, upload documents, accept new terms, or change account settings.
6. Caps: `max_applications_per_run` and `max_applications_per_day` from the profile.

**Tests:** message composition, caps, state transitions (`applied` is final, no double send).
**Done when:** a confirmed batch is sent, each listing ends `applied` or `apply_failed` with a reason, and re-running sends nothing twice.

Built: `scripts/compose_message.py` (fills `{{greeting}}` / `{{listing_hook}}`, blocks unfilled placeholders, length outside 40–190 words, IBAN / birth date / ID numbers), `scripts/apply_run.py` (`queue` with per-run and per-day caps counted from today's history and hard limits 10 / 30, profile → form values only for fields the listing's form shows, never `applicationPackageCompleted`; `recheck` right before sending — removed → `inactive`, Plus window → `waiting_exclusive`, CAPTCHA / login → ask the user, rent or date changes shown; `mark`, which refuses to touch an `applied` listing), `references/contact-form-mapping.md`, `skills/apply/SKILL.md`, `tests/test_apply.py`.
Still open: the first supervised, logged-in run to confirm form labels, the send confirmation text and prefilled account data (record them in `docs/immoscout-page-structure.md`).

---

## Phase 6 — Portfolio polish — partly done 2026-12-07

Done: CI workflow (Python 3.10–3.14), MIT licence, README diagram / design decisions / install / layout, CHANGELOG, CONTRIBUTING. Open: commit identity, demo GIF, evals, `1.0.0` after the live apply run.

| Item | Notes |
|---|---|
| GitHub Actions CI | Run `unittest` on Python 3.9–3.13; badge in README. *Can start now.* |
| LICENSE (MIT) + real owner in `marketplace.json` | Use the GitHub username, not an email. *Can start now.* |
| Commit identity | GitHub no-reply email before the first commit. *Now.* |
| README | Mermaid architecture diagram, "Design decisions" section (assisted mode, cost policy, privacy), install via marketplace, demo GIF. |
| Demo | Recorded with the fictional Max Mustermann profile; no real listings' personal data visible. |
| Evals — `evals/` | Synthetic listings with expected triage verdicts, and message cases checked against the guidelines; runner script using `claude -p`; results table in README. |
| CHANGELOG + `1.0.0` | Tag the release. |

---

## v0.2.0 — Faster, wider search and a quicker flow (GitHub milestone)

Feedback from the first real run: few results (10 listings per run, 6 of them Plus-only), far-away flats (straight-line commute estimates never rejected), slow runs (long pauses and transit API time-outs). Tracked as issues:

| Issue | Scope | Status |
|---|---|---|
| [#1](https://github.com/angelgf22/immo-finder-claude/issues/1) | Search URL from the profile, read all result pages, pre-filter and rank before opening, Plus-only set aside, best 30 to review, counters | ✅ built (`search_url.py`, `prefilter.py`, `search_run.py results / pick / stats`) |
| [#2](https://github.com/angelgf22/immo-finder-claude/issues/2) | AI commute estimate in triage, Transitous for finalists (5 s), shorter pauses, Opus only before sending | ✅ built (`score_run.py finalists`, `commute.py` Transitous-only, `apply_run.py check-batch / apply-check`) |
| [#3](https://github.com/angelgf22/immo-finder-claude/issues/3) | Free budget, floor rules, max transfers, extra wishes, scam-risk indicator | ✅ built (`scam.py`, `listing.parse_floor`, new optional profile fields) |
| [#4](https://github.com/angelgf22/immo-finder-claude/issues/4) | Like now, apply all liked in one batch afterwards | ✅ built (consent recorded on Like, `needs_new_ok`, batch apply skill) |

---

## Order and dependencies

```
2.0 inspection ─▶ 2.1–2.7 ─▶ 3.1–3.7 ─▶ 4 ─▶ 5 ─▶ 6 (README, demo, evals, 1.0.0)
6: CI, licence, commit identity ── can be done any time
```

## Risks

| Risk | Mitigation |
|---|---|
| ImmoScout24 changes its page structure | Label-based fallback parser, fixtures per structure, extractor version in each record, clear error instead of wrong data |
| Account blocked or CAPTCHA loops | Low caps, randomised pacing, user-initiated runs only, stop on the first unexpected page |
| Street hidden → imprecise area data | Precision flag; scores and texts say "approximate" |
| Free APIs (Transitous, VBB REST, Overpass, Nominatim) unavailable or rate-limited | Caching, one provider fallback chain, run still finishes without area data |
| Token cost grows | Scripts do the heavy lifting; Haiku batches of ≤ 10; Opus only on ≤ 8 shortlisted listings |
| Terms of use | Assisted design, disclaimer, no data reuse beyond the user's own shortlist |
