# ImmoScout24 contact form — field mapping

Source: `IS24.contactLayerModel.configuration` on expose pages (see `docs/immoscout-page-structure.md` § 4).
The field **set** differs per listing; `scripts/apply_run.py queue` only returns values for the fields the listing's form shows.

| Config key | Expected German label (⚠️ unconfirmed, match loosely) | Value from `form_values` |
|---|---|---|
| `salutation` | Anrede | `Herr` / `Frau` (skip if the profile says none and the field is optional) |
| `firstName` / `lastName` | Vorname / Nachname | |
| `emailAddress` | E-Mail | |
| `phoneNumber` | Telefon | |
| `street` / `houseNumber` | Straße / Hausnr. | current address |
| `postcode` / `city` | PLZ / Ort | current address |
| `message` | Nachricht / Ihre Nachricht | composed German message |
| `numberOfPersons` | Anzahl Personen / Personen im Haushalt | number |
| `numberOfAdults` / `numberOfKids` | Erwachsene / Kinder | number |
| `hasPets` / `petsInHousehold` | Haustiere | yes/no; text |
| `smoker` | Raucher | yes/no |
| `moveInDate` (+ `moveInDateType`) | Einzugsdatum / Einzug ab | date, or "flexibel" option if offered |
| `income` / `incomeAmount` | Nettoeinkommen (Haushalt) | number → choose the matching range if it is a dropdown |
| `employmentRelationship` / `employmentStatus` | Beschäftigungsverhältnis | closest option to the given German wording |

## Never touch

- `applicationPackageCompleted` / anything about ImmoScout24's **Bewerbermappe** or document uploads.
- Paid upsells (Plus, "Mieter-Profil", priority contact), newsletter or marketing checkboxes.
- "Save profile" / "update my account data" options: leave as they are.

## Only with the user's yes for this run

- Privacy-notice checkbox ("Datenschutzerklärung zur Kenntnis genommen"): ticked by the plugin only when the user said yes at the start of that apply run; otherwise the user ticks it.

## Still to confirm on the first real run (logged in)

The exact labels and control types, the send button text, the confirmation shown after sending, and whether fields are prefilled from the ImmoScout24 account (if a prefilled value differs from the profile, ask the user which to keep). Record findings in `docs/immoscout-page-structure.md`.
