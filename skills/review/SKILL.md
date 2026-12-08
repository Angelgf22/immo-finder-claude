---
name: review
description: Like or dislike the flats immo-finder shortlisted. Shows each listing as a short card (score, area, rent, rooms, size, commute, pros and cons, link) and records the decision; liked flats are queued for /immo-finder:apply. Run after /immo-finder:search.
argument-hint: "[max cards, default 30]"
disable-model-invocation: true
allowed-tools: Read, AskUserQuestion, Bash(python *)
model: sonnet
effort: low
---

# immo-finder review

Run this conversation in English. Nothing is sent to anyone during review. But tell the user once, at the start: **a Like means "send my application to this flat"** — your approved message with the German opening line shown on the card. `/immo-finder:apply` then sends all liked flats in one go, without asking again for each one.

Files and runner:
- Profile: `${CLAUDE_PLUGIN_DATA}/profile.json`, store: `${CLAUDE_PLUGIN_DATA}/listings.json` — if either is missing, point to `/immo-finder:setup` or `/immo-finder:search` and stop.
- `python "${CLAUDE_PLUGIN_ROOT}/scripts/review_run.py" <command> --store … --profile …` (prints JSON)

## Steps

1. Run `release` first (moves liked Plus-only listings whose window has ended to `liked`); mention released ones in one line.
2. Run `pending --limit <arg or 30>`. If there are no cards, say so and suggest `/immo-finder:search`.
3. Show the cards **in groups of up to 4**. For each group:
   - Print one compact card per listing, numbered, e.g.

     **1 · 82/100 · Moabit (Mitte)** — 1,160 € warm · 2 rooms · 58 m² · from 01.04.2027 · 🚇 commute 24 min · 1 transfer · 🟢
     Bright flat near the U-Bahn; ground floor. ✅ balcony, fitted kitchen ❌ no elevator · [open listing](url)
     ✉️ *"Sehr geehrte Frau Beispiel, die ruhige Lage zum Hof und der Balkon passen sehr gut zu uns."* — "the quiet courtyard side and the balcony suit us very well."

     The ✉️ line is `greeting_de` + `listing_hook_de` (German, what is sent) followed by `listing_hook_en` (for the user). Keep it to that one line; the rest of the message is the template the user already approved.

     Mark estimates ("est.") for warm rent and commute when flagged; show transfers when known. End the first line with the scam-risk emoji (`scam_risk.emoji`); for 🟡 or 🔴 add a line "⚠️ Scam risk: <signals>". For 🔴 also add: "Never pay or send documents before a viewing; consider Dislike." If `plus_only_opens` is set, add "🔒 Plus-only until <local time>: you can like it now; it can be contacted after that time."
   - Then one `AskUserQuestion` call with one question per listing in the group ("1 · Moabit, 1,160 €"), options: **Like (send)** · **Dislike** · **Decide later**. The user may type a short dislike reason via "Other" (e.g. "too dark") — treat any free text as a dislike with that reason unless it clearly says like or later.
   - Record the group at once: `decide --set <id>=like --set <id>=dislike:<reason> --set <id>=later`.
4. After the last group, run `feedback` and summarise in two lines: how many liked (and how many waiting for a Plus window), how many disliked, the most common dislike reasons. If one reason appears 3+ times (e.g. "too far"), suggest adjusting the profile with `/immo-finder:setup <section>`.
5. Next step: `/immo-finder:apply` sends all liked flats in one batch. The user only needs to stay nearby for CAPTCHAs; a flat whose text changed after the Like (e.g. corrected by the final check) is shown again for a new OK.

Never change a listing that is already `applied`. The user can change their mind on liked/disliked listings by running review again on them (say so if asked).
