# immo-finder

[![tests](https://github.com/angelgf22/immo-finder-claude/actions/workflows/tests.yml/badge.svg)](https://github.com/angelgf22/immo-finder-claude/actions/workflows/tests.yml) [![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

> An assisted ImmoScout24 rental search for any city in Germany, built as a [Claude Code](https://code.claude.com) plugin.

🚧 **Work in progress** — all five commands (`setup`, `message`, `search`, `review`, `apply`) are implemented and unit-tested; the contact-form step still needs its first supervised live run.

## What it does

| Command | What happens |
|---|---|
| `/immo-finder:setup` | Guided questions: city (any German city), household, budget (any amount), dates, flat features (incl. no ground floor and a maximum floor without an elevator), free-text extra wishes, districts or commute time and transfers, area priorities and application details. Every preference has a "Flexible" option. Saves a local profile and has you log in to ImmoScout24 yourself. |
| `/immo-finder:message` | Your landlord message, written by Claude Opus following German rental-application best practices. Edit it in English; the German version (the one that is sent) is regenerated from it. |
| `/immo-finder:search` | Opens an ImmoScout24 search built from your profile (rent, rooms, size, features, districts or a radius around your commute destination), reads every result page, drops clear mismatches and Plus-only listings you cannot contact yet, opens only the most promising new listings, triages them with Claude Haiku, estimates commutes, checks area facts and real routes (with transfers) for the 30 finalists only, and ranks them (deterministic score + Claude Sonnet). Listings already seen are never shown twice. A run takes about 5–10 minutes. |
| `/immo-finder:review` | Shortlisted flats as compact cards, four at a time, each with a scam-risk indicator (🟢🟡🔴 and the reasons): like, dislike (with an optional reason) or decide later. Plus-only listings you like wait until their 48-hour window ends. |
| `/immo-finder:apply` | Sends all the flats you liked in one batch: your Like (on a card showing the German opening line) is the confirmation. Opus double-checks the texts first; a flat whose text changed is shown again. You only solve CAPTCHAs. Up to 30 a day. |

## How it works

```mermaid
flowchart LR
    subgraph You
        S["/setup<br/>profile + login"]
        B["ImmoScout24 search<br/>built from your profile"]
        R["/review<br/>like · dislike"]
        C{"Confirm each<br/>message + form"}
        K["Solve CAPTCHA<br/>tick privacy box"]
    end
    subgraph Scripts ["Python scripts (deterministic)"]
        X["result pages → prefilter + rank<br/>open the best, normalize"]
        F["hard filters<br/>budget · rooms · dates · WBS"]
        A["finalists: area facts + route<br/>OSM · Transitous"]
        SC["base score 0–100<br/>explainable parts"]
        Q["apply queue<br/>caps · recheck · mark"]
    end
    subgraph Models ["Claude models (pinned)"]
        H["Haiku · triage +<br/>commute estimate"]
        SO["Sonnet · score + texts"]
        O["Opus · final check<br/>+ message writer"]
    end
    S --> B --> X --> F --> H --> A --> SC --> SO --> O --> R --> Q --> C --> K --> Sent(["Sent via ImmoScout24"])
```

Each step stores its result in a local `listings.json` with a status history (`filtered → triaged → scored → ready_for_review → liked → applied`), so runs can stop at any point and resume, and nothing is processed or sent twice.

## Design decisions

| Decision | Why |
|---|---|
| **Assisted mode** instead of a crawler | ImmoScout24's terms forbid bots querying its database. The plugin runs one search built from your own profile, reads result pages first so it only opens promising listings (45 per run by default, hard cap 60), pauses briefly between pages, and only runs when you start it. |
| **Scripts first, models second** | Extraction, filtering, area data, scoring and caps are plain Python (standard library only, unit-tested). Models get small, pre-filtered batches and judge only what code cannot: wording, red flags, how a flat fits you. |
| **Model ladder with a cost ceiling** | Haiku triages everything that passes the filters (and estimates the commute), Sonnet scores and writes card texts, Opus writes your message and double-checks only the flats you like, right before sending. Every skill and agent pins its model; Opus never above `high` effort; tests fail if this changes. |
| **Unknown is not "no"** | Missing data never rejects a listing; it scores neutral and is shown as unknown. Estimates (warm rent, commute, approximate location) are labelled as such. |
| **Human in the loop for everything outward** | Nothing is sent to a flat you have not liked, and a Like is given on a card that shows the German line that will be added to your approved message; changed texts need a new OK. The plugin never solves CAPTCHAs, types passwords, accepts cookie banners or terms, uploads documents or buys anything; it ticks the privacy-notice box only if you say so for that run. |
| **Edit in English, send in German** | You control the content in a language you are comfortable with; Opus keeps the German version natural and formal (*Sie*). Per-listing greeting and one-line hook show the landlord the ad was read. |
| **Privacy by design** | Your profile, messages and listings live in `${CLAUDE_PLUGIN_DATA}` on your machine, outside the repository. Only the commute destination and listing locations are sent to public geodata APIs. Tests use synthetic data only. |

## Requirements

- Claude Code (terminal or desktop app)
- Either the [Claude in Chrome](https://claude.com/chrome) extension (recommended) or the Claude desktop app's built-in browser
- Python 3.10+ (standard library only)
- An ImmoScout24 account

## Install

From GitHub, inside Claude Code:

```
/plugin marketplace add angelgf22/immo-finder-claude
/plugin install immo-finder@immo-finder
```

For local development, from a clone:

```bash
claude --plugin-dir ./ --chrome
```

Then run `/immo-finder:setup`. A typical session: open your ImmoScout24 search sorted by newest → `/immo-finder:search` → `/immo-finder:review` → `/immo-finder:apply`.

## Development

```bash
python -m unittest discover tests
python scripts/profile.py validate profile.example.json
```

CI runs the same tests on Python 3.10–3.14 ([workflow](.github/workflows/tests.yml)). Tests never touch the network or real listings.

Project layout:

```
.claude-plugin/   plugin + marketplace manifests
skills/           /setup /message /search /review /apply (orchestration, one SKILL.md each)
agents/           triage (Haiku) · scorer (Sonnet) · final-check, message-writer (Opus)
scripts/          extraction (JS), normalising, filters, area data, scoring, store, runners
references/       message guidelines, contact-form mapping
datasets/         optional city datasets (format only, none shipped yet)
docs/             research notes, page structure, implementation plan
tests/            unit tests + synthetic fixtures
```

Research notes: [docs/research.md](docs/research.md). Roadmap: [docs/implementation-plan.md](docs/implementation-plan.md). Changes: [CHANGELOG.md](CHANGELOG.md).

## Data sources and attribution

- Area facts: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (Nominatim, Overpass API).
- Commute: an estimate by the triage model for every listing; real public-transport routes with transfers from [Transitous](https://transitous.org) ([data sources](https://transitous.org/sources/)) for the 30 finalists of a run; a straight-line estimate when neither is available.
- All public APIs are called sparingly, with caching and an identifying User-Agent.

## Licence

[MIT](LICENSE).

## Disclaimer

This project is not affiliated with or endorsed by ImmoScout24 / Scout24. ImmoScout24's terms of use prohibit automated querying of their database by bots or scripts. immo-finder is designed as a personal assistant that acts in your own browser on pages you open, but **you are responsible for using it in line with the portal's terms**. Use at your own risk.
