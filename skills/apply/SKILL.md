---
name: apply
description: Send contact requests on ImmoScout24 for all the flats you liked in /immo-finder:review, in one batch. Your Like was the confirmation; you only stay nearby to solve CAPTCHAs.
argument-hint: "[max applications this run]"
disable-model-invocation: true
allowed-tools: Read, Write, AskUserQuestion, Bash(python *)
model: sonnet
effort: medium
---

# immo-finder apply

Run this conversation in English. This is the only command that sends anything to a landlord. It sends the flats the user **liked** in `/immo-finder:review`: the Like, given on a card that showed the German opening line, is the user's consent to send the approved template with that line. Do not ask again per listing.

Files and runners:
- Profile `${CLAUDE_PLUGIN_DATA}/profile.json`, store `${CLAUDE_PLUGIN_DATA}/listings.json`, templates `${CLAUDE_PLUGIN_DATA}/messages/` — if any is missing, point to `/immo-finder:setup` and stop.
- `python "${CLAUDE_PLUGIN_ROOT}/scripts/apply_run.py" check-batch|apply-check|queue|recheck|mark …` and `review_run.py release` (print JSON).
- Page reader: `${CLAUDE_PLUGIN_ROOT}/scripts/extract_expose.js`. Field labels: `${CLAUDE_PLUGIN_ROOT}/references/contact-form-mapping.md`.
- Work files go in `${CLAUDE_PLUGIN_DATA}/runs/<today>/`.

## Hard rules

- **Send only liked listings, with the text the user agreed to.** If `needs_new_ok` lists a flat (its greeting or opening line changed after the Like, e.g. fixed by the final check), show the new line and get a yes for those flats before sending them. Never change the German text yourself.
- **Never** solve or bypass a CAPTCHA, type a password, log in, accept or reject the cookie banner, tick terms of a paid service or marketing boxes, upload documents, touch the ImmoScout24 application package (`applicationPackageCompleted`, "Bewerbermappe"), or buy or start anything paid (Plus, priority contact). When one of these is needed, stop and ask the user to do it in the browser.
- **Privacy notice checkbox** (the "Datenschutzerklärung zur Kenntnis genommen" box some forms show): tick it only if the user said yes in step 2 of this run; otherwise ask them to tick it on each form.
- Use only the browser the profile names (`browser`).
- Respect the caps the runner computes (default 30 per day); the argument may lower them, never raise them. Wait 5–15 s (`search_run.py pause --min 5 --max 15`) between listings: contact forms are where CAPTCHAs appear.
- Do not pass `model` or `effort` overrides to anything.

## Steps

1. **Prepare.** Run `review_run.py release`. Then the **final check** (Claude Opus, only for the flats about to be sent): run `apply_run.py check-batch --store … --profile … --messages … --out <run>/final_batch.json`; launch one `immo-finder:final-check` agent per part **in parallel**, each with its part and its own output `check_<n>.json`; then `apply_run.py apply-check --store … --check check_1.json [--check check_2.json …]`. Then `apply_run.py queue --store … --profile … --messages … --out <run>/apply_plan.json`. If `ready` is empty, explain `blocked` (missing mandatory fields → which profile entries to add with `/immo-finder:setup applicant`; message problems → `/immo-finder:message`; a final-check issue → show it; that listing stays liked and is not sent this run) and `liked_waiting` / `left_today`, then stop.
2. **Start the batch** — one message, no per-listing questions: "Sending N applications: <short list: place · warm rent>. Stay nearby for CAPTCHAs; say stop at any time." Mention that the user must be logged in to ImmoScout24. Then one `AskUserQuestion` with up to two questions:
   - "Some contact forms ask you to confirm you have read ImmoScout24's privacy notice. Should I tick that box for you on these N forms?" — **Yes, tick it for me** · **No, I'll tick it myself**.
   - Only if `needs_new_ok` is not empty: show those flats' new German line (and the English mirror) and ask "Send these with the corrected line?" (multiSelect, one option per flat; unselected ones stay liked and are not sent).
3. **Send, one listing at a time** (no further confirmation):
   1. Open the listing URL (send in the order of `ready`). Run `extract_expose.js`, save the result to `<run>/recheck_<id>.json`, and run `apply_run.py recheck --store … --profile … --id <id> --raw …`.
      - `action: skip` → tell the user why (removed, Plus-only window) and move on.
      - `action: ask_user` → CAPTCHA/login/unknown page or new mandatory fields: ask the user, wait, retry once; otherwise `mark --result skipped`.
      - `changes` not empty (rent or date changed) → if the new warm rent is above the budget or the date is later than `move_in.latest`, skip it and say why; small changes within the profile → send and mention them in the report.
   2. Open the contact form ("Nachricht" / "Anbieter kontaktieren"). If the cookie banner blocks it, ask the user to choose an option themselves.
   3. Fill only the fields in `form_values` and the message, matching labels from the mapping reference. Leave fields that are prefilled with the same value; if a prefilled value differs from the profile, ask which to keep. Never fill a field that is not in `form_values`.
   4. Read the form back and compare with the planned values and message; fix any mismatch before going on.
   5. Privacy notice checkbox: tick it if the user said yes in step 2, otherwise ask them to tick it. Any other checkbox (terms of a paid service, newsletter, profile sharing) stays untouched. If a CAPTCHA is shown, ask the user to solve it and wait for their "done". Respect any send-button delay.
   6. Click send only now. Then read the page: a clear confirmation ("Nachricht gesendet", "Ihre Anfrage wurde versendet" or similar) → `mark --result applied`. An error message → `mark --result failed --reason "<text>"`. Unclear → ask the user what they see before marking.
   7. Pause, then continue with the next listing.
4. **Report.** A short table: listing, result, note. Mention listings still `liked` (caps, skipped) and that the user can run apply again later (respecting the daily cap). Suggest following up only through ImmoScout24's own message inbox.

If the browser shows anything unexpected (new layout, login wall, warning about automated use), stop the run, mark nothing as applied, and tell the user what you saw.
