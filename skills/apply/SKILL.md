---
name: apply
description: Send contact requests on ImmoScout24 for the flats you liked in /immo-finder:review. Shows every German message and every form value first and sends nothing without your confirmation; you solve CAPTCHAs and tick any privacy box yourself.
argument-hint: "[max applications this run]"
disable-model-invocation: true
allowed-tools: Read, Write, AskUserQuestion, Bash(python *)
model: sonnet
effort: medium
---

# immo-finder apply

Run this conversation in English. This is the only command that sends anything to a landlord, so it is careful and slow on purpose.

Files and runners:
- Profile `${CLAUDE_PLUGIN_DATA}/profile.json`, store `${CLAUDE_PLUGIN_DATA}/listings.json`, templates `${CLAUDE_PLUGIN_DATA}/messages/` — if any is missing, point to `/immo-finder:setup` and stop.
- `python "${CLAUDE_PLUGIN_ROOT}/scripts/apply_run.py" queue|recheck|mark …` and `review_run.py release` (print JSON).
- Page reader: `${CLAUDE_PLUGIN_ROOT}/scripts/extract_expose.js`. Field labels: `${CLAUDE_PLUGIN_ROOT}/references/contact-form-mapping.md`.
- Work files go in `${CLAUDE_PLUGIN_DATA}/runs/<today>/`.

## Hard rules

- **Nothing is sent without the user's explicit "yes" for that exact listing and text** (step 3). A yes covers only the listings and text shown.
- **Never** solve or bypass a CAPTCHA, type a password, log in, accept or reject the cookie banner, tick privacy-policy / terms / marketing boxes, upload documents, touch the ImmoScout24 application package (`applicationPackageCompleted`, "Bewerbermappe"), or buy or start anything paid (Plus, priority contact). When one of these is needed, stop and ask the user to do it in the browser.
- Use only the browser the profile names (`browser`). Never change the German text after confirmation; if something must change, confirm again.
- Respect the caps the runner computes; the argument may lower them, never raise them. Wait 5–15 s (`search_run.py pause --min 5 --max 15`) between listings: contact forms are where CAPTCHAs appear.
- Do not pass `model` or `effort` overrides to anything.

## Steps

1. **Prepare.** Run `review_run.py release`. Then the **final check** (Claude Opus, only for the flats about to be sent): run `apply_run.py check-batch --store … --profile … --messages … --out <run>/final_batch.json`; launch one `immo-finder:final-check` agent per part **in parallel**, each with its part and its own output `check_<n>.json`; then `apply_run.py apply-check --store … --check check_1.json [--check check_2.json …]`. Then `apply_run.py queue --store … --profile … --messages … --out <run>/apply_plan.json`. If `ready` is empty, explain `blocked` (missing mandatory fields → which profile entries to add with `/immo-finder:setup applicant`; message problems → `/immo-finder:message`; a final-check issue → show it; that listing stays liked and is not sent this run) and `liked_waiting` / `left_today`, then stop.
2. **Remind.** One message: the user must be logged in to ImmoScout24 in the browser, stay nearby for CAPTCHAs and the privacy checkbox, and can say "stop" at any time.
3. **Confirm the batch.** For each ready listing show: title, place, warm rent, link, then the **full German message** that will be sent, its English mirror (marked "for you, not sent"), and the form values as a short list (`Phone: …`, `Persons: 2`, …). Then one `AskUserQuestion` (multiSelect) "Send these applications?" with one option per listing, all meant to be selected, plus free text for changes. Only selected listings go on. If the user wants different wording, stop and point to `/immo-finder:message` (or, for one listing, edit that message in the plan file and show it again for a new confirmation).
4. **For each confirmed listing, one at a time:**
   1. Open the listing URL. Run `extract_expose.js`, save the result to `<run>/recheck_<id>.json`, and run `apply_run.py recheck --store … --profile … --id <id> --raw …`.
      - `action: skip` → tell the user why (removed, Plus-only window) and move on.
      - `action: ask_user` → CAPTCHA/login/unknown page or new mandatory fields: ask the user, wait, retry once; otherwise `mark --result skipped`.
      - `changes` not empty (rent or date changed) → show them and ask whether to still send.
   2. Open the contact form ("Nachricht" / "Anbieter kontaktieren"). If the cookie banner blocks it, ask the user to choose an option themselves.
   3. Fill only the fields in `form_values` and the message, matching labels from the mapping reference. Leave fields that are prefilled with the same value; if a prefilled value differs from the profile, ask which to keep. Never fill a field that is not in `form_values`.
   4. Read the form back and compare with the confirmed values; fix any mismatch before going on.
   5. If a privacy or terms checkbox is shown, ask the user to tick it. If a CAPTCHA is shown, ask the user to solve it and wait for their "done". Respect any send-button delay.
   6. Click send only now. Then read the page: a clear confirmation ("Nachricht gesendet", "Ihre Anfrage wurde versendet" or similar) → `mark --result applied`. An error message → `mark --result failed --reason "<text>"`. Unclear → ask the user what they see before marking.
   7. Pause, then continue with the next listing.
5. **Report.** A short table: listing, result, note. Mention listings still `liked` (caps, skipped) and that the user can run apply again later (respecting the daily cap). Suggest following up only through ImmoScout24's own message inbox.

If the browser shows anything unexpected (new layout, login wall, warning about automated use), stop the run, mark nothing as applied, and tell the user what you saw.
