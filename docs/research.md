# Phase 0 — Research notes

Research done before building the ImmoScout24 rental-finder plugin for Claude Code (any city in Germany).
Status labels: ✅ confirmed from an official or primary source · ⚠️ partly confirmed · ❓ not confirmed yet (verify in a real browser session).

---

## 1. Claude Code plugin format ✅

Source: official docs — [plugins reference](https://code.claude.com/docs/en/plugins-reference), [sub-agents](https://code.claude.com/docs/en/sub-agents), [skills](https://code.claude.com/docs/en/skills), [marketplace reference](https://code.claude.com/docs/en/plugins/marketplace-reference).

**Layout.** Only `plugin.json` lives in `.claude-plugin/`; every component sits at the plugin root.

```
immo-finder/
  .claude-plugin/plugin.json      # only "name" is required
  skills/<skill-name>/SKILL.md    # preferred over commands/ for new plugins
  agents/<agent>.md               # subagents
  scripts/                        # referenced via ${CLAUDE_PLUGIN_ROOT}
```

- Commands are namespaced: a skill `setup` in plugin `immo-finder` runs as `/immo-finder:setup`. This avoids collisions with other `/setup` commands.
- `${CLAUDE_PLUGIN_ROOT}` (install path, read-only) and `${CLAUDE_PLUGIN_DATA}` (persistent data dir) resolve inside skill and agent Markdown. **User state (profile, listings) should live in `${CLAUDE_PLUGIN_DATA}` or the user's project, never in the plugin folder.**
- `commands/` is the legacy form; use `skills/`.

**SKILL.md frontmatter (relevant fields):** `name`, `description`, `argument-hint`, `disable-model-invocation` (true = only runs when the user types it — right for `/setup` and `/apply`), `allowed-tools`, `model`, `effort`, `context: fork` + `agent`.

**Subagent frontmatter:** `name`, `description`, `tools`, `model` (`haiku` · `sonnet` · `opus` · full model ID · `inherit`), `effort` (`low` … `max`, availability depends on model), `maxTurns`, `color`, `skills`, `memory`.
Plugin-shipped agents **ignore** `hooks`, `mcpServers`, `permissionMode` and `initialPrompt`.
→ The Haiku → Sonnet → Opus pipeline maps cleanly to three subagents with `model` + `effort` set in frontmatter.

**Testing & publishing:**
- Local: `claude --plugin-dir ./immo-finder`, `/reload-plugins` after edits, `claude plugin validate ./immo-finder --strict`.
- Publish: add `.claude-plugin/marketplace.json` (`name`, `owner.name`, `plugins[{name, source}]`) to the GitHub repo; users run `claude plugin marketplace add <owner>/<repo>` and install from `/plugin`.

---

## 2. ImmoScout24

### 2.1 Terms of use ✅ — important constraint

Source: [Verbraucher-AGB, version 17.02.2024](https://www.immobilienscout24.de/agb/verbraucher-agb.html).

- **§ 8.2** forbids automated querying of the database by scripts, bots, crawlers or similar software, bypassing the search mask, and data extraction; users may only view individual listings through ImmoScout24's own search.
- **§ 8.3** forbids building your own database from queried data or reusing it commercially.
- **§ 6.1 / 6.3** users are responsible for their communication; breaches can lead to removal of messages, termination, or blocking of database access.
- No explicit rule on bulk/automated contact requests was found, but § 6.3 sanctions apply to communication misuse.
- The [API terms](https://api.immobilienscout24.de/terms-of-use/) also forbid crawling; the official API is for licensed partners, not for tenants.

**Design consequence:** the plugin must not behave like a scraper. See § 6 "Open decisions".

### 2.2 Anti-bot measures ⚠️

- Plain HTTP fetches of search and listing pages return **HTTP 401** (tested during research).
- Open-source clients report CAPTCHAs for scripted browsers plus active rate limiting and blocking ([wiestju/ImmoScout](https://github.com/wiestju/ImmoScout)).
- → Work only in the user's real, logged-in browser at human pace; pause on CAPTCHA and let the user solve it.

### 2.3 Premium (MieterPlus / "Plus") ✅

Sources: [Exklusive Anzeigen](https://www.immobilienscout24.de/lp/MieterPlus/exklusive-anzeigen.html), [premium membership](https://www.immobilienscout24.de/meinkonto/premium-mitgliedschaft.html).

- "Exclusive" listings can only be contacted by Plus members during the first **48 hours**.
- Plus members' requests are placed at the top of the landlord's inbox and the profile is tagged.
- Plus members can attach verified income, rent-payment, identity and credit documents (created via online banking).
- → `/setup` asks whether the user has Plus; without it, exclusive listings younger than 48 h are flagged "wait" instead of "apply".

### 2.4 Contact form ⚠️

- Landlords configure which fields are mandatory ("KontaktPlus"), so the form varies per listing ([source](https://www.immobilienscout24.de/anbieten/gewerbliche-anbieter/tipps/anwender-tipps/anwender-handbuch/VermarktungAkquiseMarkenbildung/Vermarktung/Kontaktemanagen/KontaktPlus.html)).
- ❓ Exact field list (salutation, name, email, phone, address, household size, income, employment, pets, move-in date, message) — to inspect in a live session.
- → `/apply` must map profile fields to whatever fields are present and stop if a required field has no profile value.

### 2.5 Listing (expose) structure ❓

Not confirmable without a browser session (pages return 401 to plain fetches). To inspect in phase 1:
- Labels for Kaltmiete, Nebenkosten, Heizkosten, Gesamtmiete (Warmmiete), Kaution, Zimmer, Wohnfläche, Bezugsfrei ab, Etage, Einbauküche, Balkon, Haustiere, WBS, befristet / unbefristet, möbliert.
- How a deactivated listing looks (message vs redirect vs 404).
- How "Tauschwohnung" (swap) and "exklusiv" listings are marked.
- Search URL parameters (price, rooms, area, districts, sort by newest). Region path `/de/berlin/berlin` is confirmed.
- Whether a German commute-time search exists (ImmoScout24 **Switzerland** has [travel-time info](https://www.immoscout24.ch/c/en/guide/features/travel-time-information); not found for .de).

---

## 3. Landlord message — best practices ⚠️

Sources: [ImmoScout24 application tips](https://www.immobilienscout24.de/wissen/mieten/wohnungsbewerbung-tipps.html), [immowelt](https://www.immowelt.de/ratgeber/mieten/anschreiben-wohnung), [WG-Gesucht (EN)](https://www.wg-gesucht.de/en/service/finding-a-home/how-to-write-a-flatshare-or-apartment-application), [Berliner Sparkasse](https://www.berliner-sparkasse.de/de/home/privatkunden/immobilien/ratgeber/wohnungsbewerbung--tipps-fuer-bewerbungsmappe.html), [Hertie School](https://www.hertie-school.org/en/news/detail/content/housing-how-tos-berlin-flat-hunting-basics-part-2).

Rules distilled for the message generator (wording is ours, not copied):

1. **Write in German**, formal *Sie*; address the landlord by name when the listing shows one.
2. **Short**: roughly 100–150 words; landlords receive hundreds of messages.
3. **First sentence is listing-specific**: mention one or two concrete details of the flat to show the ad was read.
4. **Who is applying**: household size, occupation, employer type, contract type (permanent / probation), net household income.
5. **Reliability signals without clichés**: avoid "responsible, quiet, tidy"; use facts (non-smoker, no pets, long-term plans, stable job).
6. **Documents ready**: SCHUFA, last 3 payslips, Mietschuldenfreiheitsbescheinigung, ID, employment contract; offer to send immediately.
7. **Viewing**: flexible availability, phone number for quick contact.
8. **Speed matters**: answer new listings fast; a template plus a per-listing first sentence is the right trade-off.
9. Proofread; no exaggeration (landlords verify).

Pipeline: base template written once by Opus (EN editable → DE generated); per listing only the opening line and any listing-specific facts are adapted.

---

## 4. Area data sources (Germany-wide)

The plugin works for any German city (decided 2026-12-07). Each need has a nationwide source, with a better Berlin-specific source where one exists. Every result records which source it came from so the scorer can state its confidence.

| Need | Germany-wide | Berlin (better) | Fallback |
|---|---|---|---|
| Commute time | [Transitous](https://transitous.org/api/) (MOTIS) ⚠️ | [v6.vbb.transport.rest](https://v6.vbb.transport.rest/api.html) ⚠️ | Straight-line distance × mode speed, labelled "estimate" |
| Stations, supermarkets, parks, nightlife | [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) ✅ | same | Skip the criterion, say so |
| Safety | City-level PKS crime rate (Häufigkeitszahl) for cities ≥ 100k inhabitants, from the [BKA PKS](https://www.bka.de/DE/AktuelleInformationen/StatistikenLagebilder/PolizeilicheKriminalstatistik/pks_node.html) ⚠️ | Kriminalitätsatlas per Bezirksregion ([preface](https://www.berlin.de/polizei/_assets/service/kriminalitaetsatlas-berlin---vorwort.pdf)) ⚠️ | "No data" — never guess per street |
| Lively vs residential | OSM density of bars, cafés, restaurants around the listing | same | Model's general knowledge, labelled low confidence |

Notes:
- **Transitous**: free, community-run, best-effort; the official page has an "API usage" section that must be read before use (secondhand reports mention a non-commercial clause and a daily limit). Cache per listing, keep volume low. The project explicitly does not showcase "vibecoded" apps, so do not ask to be listed.
- **VBB REST**: free, no key, ~100 req/min, community mirror of the Berlin-Brandenburg journey planner; covers Berlin and Brandenburg only.
- **Overpass**: free, rate-limited per IP (HTTP 429). One query per listing, cache aggressively, no retry storms.
- **Safety outside Berlin** is city-wide only (PKS publishes per city/district, not per neighbourhood). The scorer must say "city-level data" instead of pretending to know the street. Some cities publish their own small-area statistics; these can be added later as city plug-ins.
- Data licences (Berlin atlas .xlsx, BKA tables) to be checked before shipping precomputed tables.

All area scores are **estimates**; the user verifies at the viewing.

---

## 5. Model pipeline (feasible as designed)

| Stage | Agent | Model / effort | Input |
|---|---|---|---|
| Hard filter | `triage` | `haiku`, `high` | Compact JSON per listing (not raw HTML) |
| Scoring + message adaptation | `scorer` | `sonnet` | Filtered listings + profile + area data |
| Final check | `final-check` | `opus` | Shortlist + drafted messages only |
| Base message | `message-writer` | `opus` | Profile (once, after `/setup`) |

Cost control: deterministic scripts do parsing, commute and POI lookups; models only judge.

**Cost policy (decided):** only Haiku, Sonnet and Opus are used; Opus effort is capped at `high` (no `xhigh` / `max`). The most expensive model tier is never used. Every skill and agent sets `model` explicitly — never `inherit`, which would pick up whatever model the user's session runs — and skills never pass a model override when launching agents. `tests/test_plugin_structure.py` enforces this. The interactive skills (`setup`, `message`) run on Sonnet at `medium` effort.

---

## 6. Decisions

1. **Staying within ImmoScout24's terms (§ 8.2) → Assisted mode (decided).** The user opens their own saved search in their own browser; the plugin reads only the page the user has open plus a small, capped number of listings per run, at human pace, always started by the user. Every send needs the user's confirmation, CAPTCHAs are solved by the user, and the README states that users are responsible for complying with the portal's terms. Rejected alternatives: alert-based input (email parsing) and manual paste-only input.
2. Persistence: `${CLAUDE_PLUGIN_DATA}` (survives plugin updates, outside any git repo, so personal data is never committed).
3. Like/dislike UI for the MVP: in-chat multiple choice; a local swipe page is a later improvement.
