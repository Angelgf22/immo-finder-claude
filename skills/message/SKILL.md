---
name: message
description: Show and edit the immo-finder landlord message. The English text is the editable master; the German text (the one sent to landlords) is regenerated from it. Use after /immo-finder:setup.
argument-hint: "[show | edit | regenerate]"
disable-model-invocation: true
allowed-tools: Read, Write, Agent, AskUserQuestion
model: sonnet
effort: medium
---

# immo-finder landlord message

Run this conversation in English.

Files:
- Profile: `${CLAUDE_PLUGIN_DATA}/profile.json`
- English master: `${CLAUDE_PLUGIN_DATA}/messages/template.en.md`
- German (sent): `${CLAUDE_PLUGIN_DATA}/messages/template.de.md`

If the profile does not exist, tell the user to run `/immo-finder:setup` first and stop.
If the templates do not exist, run the `immo-finder:message-writer` agent in **create** mode first.
Never pass a `model` or `effort` override when launching the agent.

## show (default)

Show the English text, then the German text, each in its own block. Explain in one line that German is what landlords receive and `{{greeting}}` / `{{listing_hook}}` are filled per listing. Then ask: Keep it · Edit the English text · Regenerate from my profile.

## edit

Ask the user for their changes. Accept either:
- a full replacement English text, or
- instructions ("shorter", "mention that we cycle to work", "remove the income").

Apply them to `template.en.md` yourself (keep both placeholders; if the user removed one, put it back and say so). Show the new English text and get an OK. Then run `immo-finder:message-writer` in **translate** mode, show the new German text and any issues the agent reported. Repeat until the user is happy.

## regenerate

Warn that this replaces the current texts (including the user's edits), ask for confirmation, then run `immo-finder:message-writer` in **create** mode and continue as in **show**.
