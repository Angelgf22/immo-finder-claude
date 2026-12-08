# ImmoScout24 page structure (phase 2.0 inspection)

Inspected on 2026-12-07 in a real browser, **not logged in**, read-only: one search result page (rentals, a large German city, sorted by newest) and four expose pages (a normal listing, a Plus-only listing, a swap listing, a removed listing). No form was submitted. No listing content is copied here; only structure, field names and formats.

> ImmoScout24 can change any of this at any time. The extractor must check that the objects below exist and fall back to label-based text parsing if they do not.

---

## 1. Search result page

URL pattern: `https://www.immobilienscout24.de/Suche/de/<state>/<city>/wohnung-mieten?sorting=2`
- `sorting=2` = **newest first** ("Aktualität (neueste zuerst)") ✅
- Pagination: `&pagenumber=<n>`, 20 results per page ✅; follow `paging.next` from the structured data (it may rewrite filters into the path, e.g. `wohnung-mit-fahrstuhl-mieten`)

### Search URL parameters (checked 2026-12-08, logged out) ✅

| Filter | Parameter | Example |
|---|---|---|
| Warm rent max | `price=-<max>` + `pricetype=calculatedtotalrent` | `price=-1500.0` → chip "bis 1.500 € Warmmiete" |
| Rooms | `numberofrooms=<min>-<max>` (either side optional) | `numberofrooms=2.0-` |
| Living space | `livingspace=<min>-` | `livingspace=50.0-` |
| Features | `equipment=` comma list | `builtinkitchen`, `balcony`, `lift` |
| District (Berlin) | path `/Suche/de/berlin/berlin/<district-slug>/wohnung-mieten` | `treptow-koepenick` (ä→ae, ö→oe, ü→ue) |
| Other city | path `/Suche/de/<state-slug>/<city-slug>/wohnung-mieten` | `/de/nordrhein-westfalen/koeln/` |
| Radius | `/Suche/radius/wohnung-mieten?geocoordinates=<lat>;<lon>;<km>` | `centerofsearchaddress` is optional; the page rounds the radius for display |

- An unknown city slug answers **HTTP 410** → the plugin keeps a radius fallback around the city centre.
- With `pricetype=calculatedtotalrent` the result attributes show `totalRent` (warm) instead of `baseRent`; `extract_results.js` reads both. Some entries also carry `priceAssessment` (e.g. `FAIR_OFFER`).
- `exclusioncriteria=swapflat` was ignored (dropped from `paging.next`), so swap listings are still filtered by title.
- Result entries' addresses give the neighbourhood (Ortsteil), not the Bezirk; `wgs84Coordinate` only when the address is public.

### Structured data ✅
The page embeds the full result model in a global object:

```
IS24.resultList.resultListModel.searchResponseModel["resultlist.resultlist"]
  .paging              { pageNumber, pageSize, numberOfPages, numberOfHits, next }
  .resultlistEntries[0].resultlistEntry[]   // 20 entries
     .realEstateId     number
     .hasNewFlag       "true" | "false"     (strings, not booleans)
     .attributes[0].attribute[]  { key, value }  keys: baseRent ("1.234 €"), livingSpace ("60,46 m²"), rooms (number), priceAssessment (optional)
     ["resultlist.realEstate"]
        .title
        .address.description.text   "Street 1, District, City"   (street may be missing)
        .address.wgs84Coordinate { latitude, longitude }          (only when the landlord shows the exact address)
        .privateOffer      "true" | "false"
        .paywallListing    { active: "true" }   → Plus-only listing (see § 3)
        .galleryAttachments.attachment          array — or a single object when there is exactly one photo
        .energyEfficiencyClass (optional)
```

Quirks to handle:
- Booleans are strings (`"true"` / `"false"`).
- A one-element list is an object, not an array (XML→JSON conversion); always normalise with `asList()`.
- `wgs84Coordinate` is absent when the street is hidden → geocode by postcode/district (precision `area`).
- The result list only has **cold rent** (`baseRent`); warm rent, deposit and dates need the expose page.

Expose links: `a[href*="/expose/<id>"]`.

---

## 2. Expose page (`/expose/<id>`)

### 2.1 Structured data ✅
Three global objects, all readable with a small read-only script:

**`window.utag_data`** (analytics data layer, flat strings):

| Key | Meaning | Format |
|---|---|---|
| `obj_regio1` / `obj_regio2` | state / city | `Hamburg` |
| `obj_regio3` | district | `<Name>_Bezirk` (strip `_Bezirk`, underscores = spaces) |
| `obj_regio4` | neighbourhood (Stadtteil) | `Jenfeld` |
| `obj_zipCode` | postcode | |
| `obj_baseRent` | cold rent | `1240.73` (dot decimal) |
| `obj_serviceCharge` | utilities (Nebenkosten) | `264` |
| `obj_heatingCosts` | heating costs | `101` |
| `obj_totalRent` | warm rent | `1605.73` |
| `obj_noRooms` | rooms | `3` |
| `obj_livingSpace` | m² | `83.72` |
| `obj_floor` | floor | `5` |
| `obj_hasKitchen` / `obj_balcony` / `obj_lift` / `obj_cellar` / `obj_garden` / `obj_barrierFree` | features | `y` / `n` |
| `obj_petsAllowed` | pets | `y` / `n` / `negotiable` / `no_information` |
| `obj_picturecount` | photo count | |
| `obj_privateOffer` | private landlord | `true` / `false` |
| `obj_typeOfFlat` | flat type | `apartment`, `no_information`, … |
| `obj_heatingType` | heating | `central_heating`, … |

`obj_street` / `obj_houseNumber` exist only when the address is public.

**`IS24.expose`**:

| Field | Use |
|---|---|
| `isDeactivated` | listing deactivated (still shown) → status `inactive` |
| `galleryData.imageCount` | photo count (cross-check with `obj_picturecount`) |
| `startRentalDate`, `endRentalDate`, `minRentalTime`, `maxRentalTime` | temporary rentals (befristet) when set |
| `baseRent`, `totalRent` | rents (string, dot decimal) |
| `isExclusiveExpose` | **not** the Plus 48 h window (it was `true` on a normal listing); ignore |

**`IS24.contactLayerModel`**:

| Field | Use |
|---|---|
| `isFreemium` + `configuration.freemiumSettings { dateStarted, duration: 48 }` | **Plus-only window**: contactable only by Plus members until `dateStarted + duration` hours |
| `certificateOfEligibilityNeeded` | **WBS required** |
| `configuration.<field>` | contact form fields: `MANDATORY` / `OPTIONAL` (see § 4) |

**`IS24.premiumStatsWidget.exposeOnlineSince`**: ISO timestamp the listing went online.

### 2.2 Visible labels (fallback parser) ✅
Key/value pairs are `<dl>` elements; many carry stable test classes `is24qa-<field>` and `is24qa-<field>-label`.

| Label | Example format | Note |
|---|---|---|
| Kaltmiete | `1.240,73 €` | German number format |
| Nebenkosten | `+ 264 €` | leading `+` |
| Heizkosten | `+ 101 €` / `in Nebenkosten enthalten` | text when included |
| Gesamtmiete | `1.605,73 €` | |
| Geschätzte Gesamtmiete | | **estimate by ImmoScout24**, not the landlord → mark `warm_rent_estimated` |
| Kaution o. Genossenschaftsanteile | `3722.19`, `2811`, free text | inconsistent format; may contain text like "Mieten ohne Kaution" |
| Bezugsfrei ab | `08.12.26`, `15.12.2026`, `sofort`, `nach Vereinbarung` | two-digit and four-digit years |
| Zimmer | `3` | |
| Wohnfläche ca. | `83,72 m²` | |
| Etage | `5`, `2 von 4` | |
| Haustiere | `Nein` / `Ja` / `Nach Vereinbarung` | |
| Typ | `Etagenwohnung`, … | |

Description sections (headings): **Objektbeschreibung**, **Ausstattung**, **Lage**, **Sonstiges** — input for the Haiku triage (excerpt only).

### 2.3 Special cases

| Case | How it looks | Detection |
|---|---|---|
| **Removed listing** ✅ | HTTP **410**, heading "Angebot nicht gefunden" | status code or heading → `inactive` |
| **Deactivated listing** ⚠️ | page still served | `IS24.expose.isDeactivated === true` (not seen live yet) |
| **Swap listing (Tauschwohnung)** ✅ | **no structured flag**; title starts with "Tauschwohnung:", text mentions "Tausch", photo captions may name a swap portal | regex on title + description (Python), confirmed by Haiku |
| **Plus-only (48 h)** ✅ | `contactLayerModel.isFreemium === true`; in the result list `paywallListing.active` | compute end of window from `freemiumSettings` |
| **WBS required** ✅ | `contactLayerModel.certificateOfEligibilityNeeded` | also check description text ("WBS", "Wohnberechtigungsschein") |
| **Cookie banner** ✅ | modal on first visit ("Alle akzeptieren" / "Einstellungen verwalten") covers the page | the skill asks the user to choose; prefers rejecting non-essential cookies |

---

## 3. Plus-only listings (MieterPlus)

- In the result list: `paywallListing: { active: "true" }` (7 of 20 newest results in the sample).
- On the expose: `contactLayerModel.isFreemium: true`, `freemiumSettings.duration: 48` (hours) and `dateStarted`.
- Rule for the plugin: if the user has no Plus and `now < dateStarted + 48 h` → status `waiting_exclusive` with the opening time; never try to contact it earlier.

---

## 4. Contact form (from `contactLayerModel.configuration`, not submitted)

Seen on a listing while logged out. Landlords configure the fields, so the plugin must read `configuration` on **each** listing before filling.

| Field | Seen as | Profile source |
|---|---|---|
| `salutation` | MANDATORY | `applicant.salutation` |
| `firstName`, `lastName` | MANDATORY | `applicant.first_name/last_name` |
| `emailAddress` | MANDATORY | `applicant.email` |
| `street`, `houseNumber`, `postcode`, `city` | MANDATORY | **new:** `applicant.current_address` (see below) |
| `phoneNumber` | OPTIONAL | `applicant.phone` |
| `message` | OPTIONAL | composed German message |
| `moveInDate`, `moveInDateType` | OPTIONAL | `search.move_in` |
| `numberOfPersons` | OPTIONAL | `household.adults + children` |
| `hasPets`, `petsInHousehold` | OPTIONAL | `household.pets` |
| `income` | OPTIONAL | `applicant.net_household_income_monthly` (likely a range picker) |
| `employmentRelationship` | OPTIONAL | `applicant.employment_type` |
| `applicationPackageCompleted` | OPTIONAL | ImmoScout24's own application package — **never touch** |
| `smoker`, `numberOfAdults`, `numberOfKids`, `rentArrears`, `liabilityInsurance`, … | not active on this listing (object/null) | map when present |

Other observations:
- `contactForm.captchaData { captchaId, userAnswer }` → the form can require a **CAPTCHA** on submit; the user solves it.
- `contactForm.sendButtonDelay` → the send button is delayed; wait for it, do not force it.
- `showPrivacyPolicyAcceptanceCheckbox` → a privacy-policy checkbox may appear; this is accepting terms, so the **user** ticks it.

### Consequence for the profile
The contact form requires the **current postal address** (street, house number, postcode, city), which the profile does not have yet. Add `applicant.current_address` (asked in setup step 7, used only to fill this form, never in the message).

### Still to inspect (phase 5, logged in)
DOM selectors of the form fields, the send button and the success message; how fields are prefilled from the ImmoScout24 account; the income field format.
