# Landlord message guidelines

Rules for the first message sent to a landlord through ImmoScout24's contact form.
Distilled from German rental-application guides (ImmoScout24, immowelt, WG-Gesucht, Berliner Sparkasse, university housing offices); see `docs/research.md` for sources.

## Goal

Get invited to a viewing. The message is read in seconds among dozens or hundreds of others, so it must be short, concrete and easy to trust.

## Rules

1. **German, formal "Sie".** The German text is what gets sent. The English text is the editable master and must say exactly the same thing.
2. **Length:** 90–150 words in German, without greeting and signature. Shorter beats longer.
3. **Structure:**
   1. `{{greeting}}` — filled per listing: "Sehr geehrte Frau X," / "Sehr geehrter Herr X," / "Sehr geehrte Damen und Herren," (English: "Dear Ms X," / "Dear Mr X," / "Dear Sir or Madam,").
   2. `{{listing_hook}}` — one listing-specific sentence, filled per listing (it proves the ad was read). In German it follows the comma of the greeting, so it starts **lowercase** unless it begins with a noun.
   3. Who is applying: household size, occupation, employment type, how long employed, net household income.
   4. Facts that build trust (only true ones from the profile): non-smokers, no pets, long-term plans, quiet household.
   5. Documents ready to send immediately (list only those in `documents_ready`).
   6. Viewing: flexible availability, phone number.
   7. Closing: "Mit freundlichen Grüßen" + full name + phone.
4. **No clichés.** Avoid "responsible, reliable, tidy, quiet tenants" as adjectives; state facts instead.
5. **No invention.** Every fact must come from the profile. Never invent an employer name, income, document or hobby.
6. **No sensitive extras.** Do not include date of birth, nationality, address, bank details, ID numbers or exact salary breakdowns. Net household income as one figure is fine and expected.
7. **Probation / fixed-term / self-employed:** do not hide it; balance it with documents and stability (e.g. "SCHUFA and payslips available immediately").
8. **Pets / children:** mention them plainly; hiding them leads to rejection later.
9. **Tone:** warm but businesslike; no exclamation marks; no emojis.
10. **Placeholders:** only `{{greeting}}` and `{{listing_hook}}`. Everything else is fixed text.

## Per-listing adaptation

For each listing only the two placeholders change:
- `{{greeting}}`: use the contact person's name and salutation if the listing shows them, otherwise the neutral form.
- `{{listing_hook}}`: one sentence, max ~25 words, mentioning one or two concrete features of the listing that match the household's priorities (location, balcony, kitchen, commute). Never mention the price as a positive ("cheap").
