# ITR Filing Mechanism for Third-Party Software (AY 2026-27 / FY 2025-26)

**Date of research:** 2026-12-19
**Scope:** Confirms (or corrects) the assumption behind `backend/app/engine/itr/` and
`backend/app/config/itr_schemas/AY2026-27/` — that this project's ITR builder must hand the
user a JSON file for manual import into the government's **Common Offline Utility**, and
can never upload a return directly.

---

## Verdict

**Confirmed, no change.** For a self-built tool that is not a registered e-Return
Intermediary (ERI), "generate AY-specific JSON → import into the official Common Offline
Utility → review/submit from inside the utility" remains the only realistic, sanctioned
path in AY 2026-27. Direct API upload to the e-filing portal (the `Validate and Submit
ITR` / bulk-upload APIs) is gated behind formal ERI registration (Type 1/2/3, ₹4,000 fee,
mandatory DSC, resident-only) and a portal-issued Software Provider ID — nothing in
2025–2026 opened a lighter-weight path for ordinary individuals or non-ERI software. The
project's bundled schemas (`ITR-1_2026_Main_V1.1.json`, `ITR-2_2026_Main_V1.2.json`) are
not reverse-engineered guesses — they match the officially published schema file names and
version numbers for AY 2026-27 exactly, which is the single most reassuring finding here.

---

## 1. What formats does the Common Offline Utility accept for import?

**JSON only, schema-versioned per AY/form.** Per the ITD's own Offline Utility FAQ:

> "For AY 2021-22 onwards, XML is no more the file format for pre-filled data or the
> utility-generated file for upload, it is now in JSON format."
— [Offline Utility for ITRs FAQs](https://www.incometax.gov.in/iec/foportal/help/offline-utility-faq) (accessed 2026-12-19; page shows a dynamic "last reviewed" stamp, no fixed date)

The same page describes exactly two ways data gets into the utility:

> "Based on your PAN and AY you entered, your pre-filled data gets downloaded into your
> ITR form" (live pre-fill from the portal), **or** "Attach the already downloaded JSON
> into the offline utility, and your pre-filled data gets downloaded into your ITR form"
> (import a previously-saved/externally-supplied JSON).

There is also an "Import Draft ITR filled in online mode" path (switching an in-progress
*online* draft into the offline utility), currently limited to ITR-1 and ITR-4 — not
relevant to externally-generated data.

**No CSV or ad-hoc XML import exists for externally-prepared data.** The Excel-based
utilities (`ITR-1`, `ITR-2`, `ITR-3`, `ITR-4` "Excel-based" tools listed on the Downloads
page) are an *alternative authoring surface*, not an alternative import format — they
still validate against, and export to, the same JSON schema for upload. This matches the
project's approach: it targets the JSON schema directly rather than trying to drive an
Excel macro file.

**Schema files for AY 2026-27 are officially published, standalone downloads** — not
something the project had to infer from the utility binary — confirming Question 4 at the
same time:

- ITR-1 JSON Schema: 145 KB, first released 15-May-2026, updated 30-Jun-2026 (schema
  change doc explicitly versioned **V1.1**):
  [ITR 1_Schema change document_AY2026-27_V1.1.pdf](https://www.incometax.gov.in/iec/foportal/sites/default/files/2026-07/ITR%201_Schema%20change%20document_AY2026-27_V1.1.pdf)
- ITR-2 JSON Schema: 381 KB, first released 26-May-2026, updated 13-Aug-2026 (schema
  change doc versioned **V1.2**):
  [ITR 2_Schema change document_AY2026-27_V1.2.pdf](https://www.incometax.gov.in/iec/foportal/sites/default/files/2026-08/ITR%202_Schema%20change%20document_AY2026-27_V1.2.pdf)
- Both are reachable from the Downloads page itself:
  [incometax.gov.in/iec/foportal/downloads](https://www.incometax.gov.in/iec/foportal/downloads)
  (fetched 2026-12-19 — same page also lists the Common Offline Utility, Windows/Mac
  v1.2.5, released 16-Oct-2026).

**This is an exact match to what the repo bundles**: `ITR-1_2026_Main_V1.1.json` and
`ITR-2_2026_Main_V1.2.json` correspond one-to-one to the official V1.1 (ITR-1) and V1.2
(ITR-2) schema releases for AY 2026-27 cited above. The project is tracking the real,
current, officially-versioned schema — not a stale or guessed one.

---

## 2. Is direct API upload available to individuals/non-ERI software, or is Offline-Utility-import the only path?

**Offline-Utility-import (or the utility's own built-in submit step) is the only path open
to an ordinary individual or a self-built tool that hasn't registered as an ERI.** The
distinction the project's docs already draw — "the portal rejects third-party JSON" vs.
"the Offline Utility import has no such gate" — is real and primary-sourced:

- The e-filing portal's programmatic submission surface (`Validate and Submit ITR`,
  `Prefill`, `Add Client`, `e-Verify Return`, `Login`, `Acknowledgement` APIs) is published
  under **API Specifications**, and every one of the seven listed specs is scoped to
  **Type-2 ERIs** acting on behalf of clients who've given consent:
  [API Specifications](https://www.incometax.gov.in/iec/foportal/api-specifications)
  (fetched 2026-12-19; newest file on that page is dated 17-Nov-2021 — these API specs
  have not been revised since 2021).
- The **Bulk ITR Upload** path (upload a JSON produced elsewhere, as a zip, directly to
  the portal) is explicit about its audience: *"this service is available to Type 1 ERIs
  only"* — [Bulk ITR Upload and View (by ERIs) User Manual](https://www.incometax.gov.in/iec/foportal/help/bulkITRuploadandview)
  (fetched 2026-12-19; doc code `FO_77_ERI Bulk ITR Upload and View_User Manual_FAQ_V.0.1`).
- Becoming any flavor of ERI (the only route to API-based or bulk-JSON submission) is a
  formal registration, not a developer-signup: PAN/TAN + registered DSC + resident-only +
  a **₹4,000 registration fee**, with three types:
  - **Type 1** — ITD-prescribed computing infrastructure, submits on behalf of clients.
  - **Type 2** — "their own software application ... file ITR ... through the API
    provided by Income Tax Department" — this is the category a tax-software company
    would need for direct API upload.
  - **Type 3** — develops an *offline utility* (i.e., this is the category NIC/ITD's own
    Common Offline Utility would fall under; a third party could become a Type 3 ERI to
    publish their own offline tool, but that still doesn't grant direct portal API access).
  — [Register for e-Filing (ERI) User Manual](https://www.incometax.gov.in/iec/foportal/help/perform-eri-registration) (fetched 2026-12-19).
- By contrast, the ordinary individual path is described plainly on the portal's own help
  content: *"Individual taxpayers can download the applicable ITR, fill the form, save the
  generated JSON file and then upload it"* — i.e., via the Offline Utility, logged in as
  themselves, with no ERI involved at all.

**On the "Invalid Software Provider ID" claim specifically:** no incometax.gov.in page we
could reach states this error message verbatim (it isn't in the FAQ, the Offline Utility
manual, the Bulk ITR manual, or the API spec index). It does, however, show up consistently
in independent tax-software support/forum threads describing the *exact* failure mode the
project's docs describe — a JSON not carrying a recognized `SWProviderID` being rejected on
upload, e.g. *"Invalid Software Provider ID (SWProviderID) does not have access to upload
this Return"* and *"The software Id is not linked with the ERI"* (seen via search snippets
sourced from kdksoftware.com and caclubindia.com support threads — these are **not**
primary sources and are not being cited as authoritative, only as corroboration of a
mechanism that the primary ERI/API docs above already establish structurally: uploads
through the portal's non-individual channel are gated on a registered, linked software ID).
The safer, fully primary-sourced framing is: *the portal's ERI/bulk-upload and API channels
are structurally restricted to registered Type 1/2 ERIs with an assigned Software Provider
ID; the individual/Offline-Utility channel carries no such gate because it isn't the ERI
channel at all.* That is the distinction the project is relying on, and it holds.

---

## 3. Any 2025–2026 changes to this flow?

Nothing found that changes the structural picture:

- **ERI registration categories (Type 1/2/3) are unchanged.** The current "Register for
  e-Filing (ERI)" manual (fetched 2026-12-19) still describes the same three types, the
  same ₹4,000 fee, the same DSC/residency requirements as in prior years — no new
  lighter-weight tier for software vendors was found.
- **API Specifications page's newest linked document is still dated 17-Nov-2021** — the
  ERI API surface itself (Login/AddClient/Prefill/Submit/Everify/Acknowledgement) has not
  been reissued or extended with a new public/individual-facing endpoint.
- **What did change for AY 2026-27 is purely the schema content and utility build**, not
  the mechanism:
  - Common Offline Utility: Windows/Mac **v1.2.5**, released **16-Oct-2026**.
  - ITR-1 Excel utility **v1.2** (31-Jul-2026); JSON schema **V1.1** (30-Jun-2026, first
    released 15-May-2026).
  - ITR-2 Excel utility **v1.5** (12-Nov-2026); JSON schema **V1.2** (13-Aug-2026, first
    released 26-May-2026).
  - (ITR-3 utility v1.4 / 15-Oct-2026, ITR-4 utility v1.2 / 1-Sep-2026, schemas for both
    updated 30-Jun-2026 — noted for completeness, not used by this project.)
  — all from [Downloads](https://www.incometax.gov.in/iec/foportal/downloads), fetched 2026-12-19.
- A search for a CBDT 2025-2026 press release introducing a vendor/partner API program or a
  revamped "portal 3.0" individual-submission API turned up nothing relevant — only an
  unrelated September 2026 notification about Form No. 98 registration (Rule 332), and
  general AY 2026-27 filing-season coverage with no mention of a new submission channel.

**Practical implication for this project:** no code or process change is needed. The right
ongoing maintenance task is watching the Downloads page each AY for schema-version bumps
(the project already pins to V1.1/V1.2, matching the current release) and re-validating
against the new schema when CBDT revises it mid-year (as happened twice already for AY
2026-27: ITR-1 15-May→30-Jun, ITR-2 26-May→13-Aug).

---

## 4. Are the Offline Utility's JSON schemas themselves officially published?

**Yes — directly, not just inferable from the utility binary.** The Downloads page
publishes, per ITR form and AY, the JSON Schema file itself alongside a companion "Schema
Change Document" PDF that diffs it against the previous version field-by-field. Both ITR-1
and ITR-2 schema-change PDFs for AY 2026-27 were fetched by direct URL above (under
`/iec/foportal/sites/default/files/2026-07/...` and `/2026-08/...`), confirming these are
first-party CBDT/e-Filing-Project documents (both PDFs carry the "Central Board of Direct
Taxes, e-Filing Project" header). This directly answers the "is the project reverse
engineering the schema" concern: it is not — `ITR-1_2026_Main_V1.1.json` and
`ITR-2_2026_Main_V1.2.json` are the names of (or correspond exactly to) real, dated,
versioned, CBDT-published artifacts, obtainable by anyone from the Downloads page.

---

## Confidence / freshness caveats

- **High confidence** on the structural claims (JSON-only import, ERI/API gating, schema
  publication) — each is backed by a live fetch of the relevant incometax.gov.in page on
  2026-12-19, not a cached summary.
- **Medium confidence** on the exact wording of the "Invalid Software Provider ID" error —
  that specific string comes from secondary (forum/vendor-support) sources, not a page we
  could fetch directly on incometax.gov.in. The underlying mechanism (ERI/API-channel
  gating by a linked Software Provider ID) is primary-sourced; the literal error text is
  not. Treat the project's CLAUDE.md quote of that exact string as "very likely accurate,
  not independently verified verbatim here."
- **One PDF fetch failed to render as text** (`ERI API Specification_v1.1.pdf` — came back
  as binary/garbled through the fetch tool); the page metadata confirms it as a genuine
  2021-vintage ITD PDF, but its body content on ERI/SWProviderID specifics could not be
  quoted directly. The API Specifications index page and the Bulk ITR Upload manual covered
  the same ground with quotable text, so this gap doesn't weaken the conclusion, but a
  future researcher with a better PDF reader could tighten this citation.
- **The Offline Utility FAQ and Bulk ITR manual pages both show a dynamic "last reviewed:
  current time" footer** rather than a fixed revision date — freshness for those two pages
  is "as rendered 2026-12-19," not independently dateable beyond that.
- No primary source was found that *affirmatively rules out* some narrow, undocumented
  individual-submission API existing — only that none is advertised, listed, or
  discoverable through the portal's own API Specifications/Downloads/manual pages as of
  this research date. Absence of evidence here is reasonably strong (these are the ITD's
  own canonical listing pages) but not a formal negative confirmation.
