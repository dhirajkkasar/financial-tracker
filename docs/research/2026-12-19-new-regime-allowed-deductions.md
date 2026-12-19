# Deductions/Exemptions Surviving the New Tax Regime — Section 115BAC(1A) (AY 2026-27 / FY 2025-26)

**Date of research:** 2026-12-19
**Scope:** For the ITR preparation module (`backend/app/engine/itr/`, `backend/app/engine/income_tax.py`,
`backend/app/config/tax_rates/*.yaml`), confirms the *complete* set of Chapter VI-A / Section 10 /
Section 16 / Section 24 / Section 57 provisions that survive under the new regime (default from
FY 2023-24, governed by Section 115BAC(1A) of the Income-tax Act, 1961) — i.e. the exceptions to the
general rule that opting into the new regime forgoes nearly all deductions. Triggered by a question
about whether `80CCD(2)` (confirmed via a real Form 16) and `80CCH`
are the *complete* relevant list for this household (salary, capital gains, FD/RD interest, EPF/PPF/NPS;
no business/rental/defence income).

---

## Verdict

**80CCD(2) and 80CCH are real survivors but not the complete relevant list — two more items matter for
this household even with no business/rental/defence income.** The statutory carve-out itself is narrow
and confirmed from the actual gazette text of the Finance (No. 2) Act, 2024 and corroborated
incometaxindia.gov.in content for Section 115BAC(2): the new regime forgoes Section 10 exemptions for
HRA/LTA/prescribed allowances/MP-MLA allowances/minor's-income-clubbing, Section 16(ii)/(iii)
(entertainment allowance, professional tax), Section 24(b) for **self-occupied** property only, and
*all* of Chapter VI-A **except** 80CCD(2) (employer NPS contribution), 80CCH(2) (Agniveer Corpus Fund),
and 80JJAA (new-employee-cost, business-only). Two things outside that narrow list are nonetheless
directly relevant here: (1) **Section 57(iia)** (family pension deduction) was *never* in 115BAC's
disallowed list at all — it survives automatically, and a 2024 amendment raised its cap from ₹15,000 to
₹25,000 specifically for new-regime filers — relevant only if any household member receives a family
pension; and (2) **80TTA/80TTB** (deduction on savings-account/FD interest) *is* forgone under the new
regime, which is a live, negative correction given this household's FD/RD interest income — any
new-regime computation must not apply it. Separately, gratuity (10(10)), leave encashment (10(10AA)),
and VRS (10(10C)) are exempt under **both** regimes (never part of the disallowed list), so they aren't
"new-regime survivors" at all but are worth confirming the builder doesn't treat them as old-regime-only.

---

## 1. The statutory mechanism: Section 115BAC(2), proviso, clause (i)

Section 115BAC(1A) is the charging provision (rates). Sub-section (2), clause (i) is the operative
disallowance list — it defines total income under the new regime as computed:

> "...without any exemption or deduction under the provisions of clause (5) or clause (13A) or
> prescribed under clause (14) (other than those as may be prescribed for this purpose) or clause (17)
> or clause (32), of section 10 or section 10AA or clause (ii) or clause (iii) of section 16 or clause
> (b) of section 24 [in respect of the property referred to in sub-section (2) of section 23] or clause
> (iia) of sub-section (1) of section 32 or section 32AD or section 33AB or section 33ABA or sub-clause
> (ii) or sub-clause (iia) or sub-clause (iii) of sub-section (1) or sub-section (2AA) of section 35 or
> section 35AD or section 35CCC or under any of the provisions of Chapter VI-A other than the provisions
> of sub-section (2) of section 80CCD or sub-section (2) of section 80CCH or section 80JJAA."
— reconstructed from incometaxindia.gov.in's own published text for Section 115BAC (search-indexed
content from [incometaxindia.gov.in/w/section-115bac-1](https://www.incometaxindia.gov.in/w/section-115bac-1)
and sibling revision pages `-4`, `-5`, `-7`; direct `WebFetch` to these `/w/` pages returned HTTP 403
from this environment, so this is the site's own indexed text as surfaced by search, not a page we
rendered ourselves — see confidence caveats below). Everything else in this document either falls
inside this list (forgone) or is confirmed to fall outside it (survives), cross-checked against
amendment-year legislative text where that text could be fetched directly.

**Reading the list:** the only Chapter VI-A carve-outs are **80CCD(2)**, **80CCH(2)**, and **80JJAA** —
every other Chapter VI-A section (80C, 80CCC, 80CCD(1), 80CCD(1B), 80D, 80DD, 80DDB, 80E, 80EE/80EEA/
80EEB, 80G, 80GG, 80GGA, 80GGC, 80TTA, 80TTB, 80U, etc.) is forgone. Section 24(b) is disallowed **only**
"in respect of the property referred to in sub-section (2) of section 23" — i.e. only for a
self-occupied house; the bracketed qualifier is doing the work that makes let-out-property interest
survive. Section 57(iia) (family pension) is conspicuously **absent** from this list — it was never
disallowed by 115BAC in the first place.

**Amendment history for the two household-relevant carve-outs:**
- **80CCD(2)** was *already* an original carve-out in the 2020-vintage Section 115BAC(2) (the section was
  inserted by the Finance Act, 2020, w.e.f. AY 2021-22, as an optional regime) — it is not a Finance Act
  2023/2024 addition.
- **80CCH(2)** (Agniveer Corpus Fund) was added as a new carve-out by the **Finance Act, 2023**, alongside
  the insertion of Section 80CCH itself, effective from AY 2023-24 (for amounts deposited/contributed on
  or after 1 November 2022, per the Agnipath Scheme's start date). Confirmed via the existence and title
  of CBDT's own "Highlights of Finance Act, 2023" (hosted at
  `incometaxindia.gov.in/documents/20117/14614782/Highlights-of-Finance-Act-2023.pdf`; direct fetch
  blocked with HTTP 403 in this environment) and cross-checked against independent secondary summaries
  (TaxGuru's Finance Bill 2023 direct-tax-amendments writeup, a CBDT "explanatory notes" PDF hosted by
  voiceofca.in) that all converge on the same section number, effective date, and mechanism.
- **80JJAA** is the oldest of the three carve-outs (present in the original 2020 insertion) and is
  business-only — irrelevant to this household (no business/professional income).

---

## 2. Chapter VI-A sections — allowed vs. forgone under the new regime

| Section | Deduction | New regime? | Citation | Notes |
|---|---|---|---|---|
| 80C | LIC, PF, ELSS, tuition, principal repayment, etc. | **Forgone** | 115BAC(2)(i), Chapter VI-A blanket exclusion | Not in the 3-item carve-out |
| 80CCC | Pension fund premium | **Forgone** | 115BAC(2)(i) | |
| 80CCD(1) | Employee's own NPS contribution | **Forgone** | 115BAC(2)(i) | Only `(2)` (employer) survives |
| 80CCD(1B) | Additional ₹50,000 NPS (self) | **Forgone** | 115BAC(2)(i) | |
| **80CCD(2)** | **Employer's NPS contribution** | **Allowed** | 115BAC(2)(i) proviso; limit raised 10%→14% of salary (non-govt employees) by **Finance (No. 2) Act, 2024**, inserting a proviso into s.80CCD(2) itself, w.e.f. 1 April 2025 — verbatim gazette text below | Already confirmed on real Form 16 |
| **80CCH** | Agniveer Corpus Fund (own + Govt contribution) | **Allowed** (80CCH(2) only — Govt's contribution; 80CCH(1), the individual's own contribution, is *not* in the carve-out but is itself tax-free as the Fund is EEE) | 115BAC(2)(i) proviso; s.80CCH inserted by Finance Act 2023, w.e.f. AY 2023-24 | Not relevant — no defence/Agnipath income in this household |
| 80D | Health insurance premium | **Forgone** | 115BAC(2)(i) | |
| 80DD | Disability dependent | **Forgone** | 115BAC(2)(i) | |
| 80DDB | Specified disease treatment | **Forgone** | 115BAC(2)(i) | |
| 80E | Education loan interest | **Forgone** | 115BAC(2)(i) | |
| 80EE/80EEA/80EEB | Home loan (first-time)/EV loan interest | **Forgone** | 115BAC(2)(i) | |
| 80G/80GGA/80GGC | Donations | **Forgone** | 115BAC(2)(i) | |
| 80GG | Rent paid (no HRA) | **Forgone** | 115BAC(2)(i) | |
| 80TTA | Savings a/c interest (≤₹10,000) | **Forgone** | 115BAC(2)(i) | **Directly relevant** — household has FD/RD interest; must not be deducted under new regime |
| 80TTB | Senior-citizen deposit interest (≤₹50,000) | **Forgone** | 115BAC(2)(i) | Same — relevant if any member is a senior citizen with FD/RD interest |
| 80U | Self-disability | **Forgone** | 115BAC(2)(i) | |
| **80JJAA** | New-employee cost (business) | **Allowed** | 115BAC(2)(i) proviso | Business-only; not relevant (no business income) |

**Gazette-verified amendment text (Finance (No. 2) Act, 2024, No. 15 of 2024, assented 16 August 2024),
fetched directly from `egazette.gov.in/WriteReadData/2024/255676.pdf` and extracted in this session —
this is the only section of this document quoted from a primary document this agent rendered itself
rather than via search-snippet reconstruction:**

> "25. In section 80CCD of the Income-tax Act, in sub-section (2), the following proviso shall be
> inserted with effect from the 1st day of April, 2025, namely:— 'Provided that where the total income
> of the assessee is chargeable to tax under sub-section (1A) of section 115BAC, the provisions of
> sub-section (2) shall have effect as if for the words "ten per cent." referred to in clause (b), the
> words "fourteen per cent." had been substituted.'."
— Finance (No. 2) Act, 2024, Clause 25 (amendment of section 80CCD), p. 36–37 of the gazette PDF.

---

## 3. Section 16 — "Deductions from salaries"

| Clause | Item | New regime? | Citation | Notes |
|---|---|---|---|---|
| 16(ia) | Standard deduction | **Allowed** — ₹75,000 for FY 2024-25/2025-26 | *Not* in the 115BAC(2)(i) list at all (only 16(ii)/(iii) are named) — amount raised ₹50,000→₹75,000 by a proviso inserted into s.16(ia) itself by Finance (No. 2) Act, 2024, Clause 10, w.e.f. 1 April 2025 | Gazette-verified verbatim (see below); already confirmed in code as regime-independent |
| 16(ii) | Entertainment allowance | **Forgone** | 115BAC(2)(i) | Govt-employee-only item in practice; not relevant here |
| 16(iii) | Professional tax (employment tax) | **Forgone** | 115BAC(2)(i) | |

**Gazette-verified amendment text (Finance (No. 2) Act, 2024, Clause 10):**

> "10. In section 16 of the Income-tax Act, in clause (ia), the following proviso shall be inserted with
> effect from the 1st day of April, 2025, namely:— 'Provided that in a case where income-tax is computed
> under clause (ii) of sub-section (1A) of section 115BAC, the provisions of this clause shall have
> effect as if for the words "fifty thousand rupees", the words "seventy-five thousand rupees" had been
> substituted;'."
— Finance (No. 2) Act, 2024, Clause 10 (amendment of section 16), p. 31–32 of the gazette PDF.

This confirms the project's existing treatment of 16(ia) as a regime-independent "deduction under
section 16" rather than a Chapter VI-A item — it was never disallowed by 115BAC(2); the 2024 amendment
only *increased its amount specifically for new-regime filers*, it didn't newly "allow" it.

---

## 4. Section 10 exemptions relevant to salaried individuals

| Clause | Item | New regime? | Citation | Notes |
|---|---|---|---|---|
| 10(13A) | HRA | **Forgone** | 115BAC(2)(i) names clause (13A) explicitly | Relevant only if a household member is on the old regime |
| 10(5) | LTA | **Forgone** | 115BAC(2)(i) names clause (5) explicitly | Same |
| 10(14) | Prescribed special allowances (conveyance, etc.) | **Forgone, except allowances CBDT separately prescribes as new-regime-eligible** | 115BAC(2)(i): "...prescribed under clause (14) (other than those as may be prescribed for this purpose)..." | Narrow transport/conveyance-for-disabled type allowances survive by CBDT notification, not by default |
| 10(17) | MP/MLA allowances | **Forgone** | 115BAC(2)(i) | Not relevant — no legislator income |
| 10(32) | Clubbed minor's income exemption (₹1,500/child) | **Forgone** | 115BAC(2)(i) | Not currently relevant |
| 10(10) | Gratuity | **Allowed under both regimes** | Not named anywhere in 115BAC(2)(i)'s list | Never a "new regime exception" — simply never forgone |
| 10(10AA) | Leave encashment | **Allowed under both regimes** | Not named in 115BAC(2)(i) | Same reasoning |
| 10(10C) | VRS compensation (≤₹5 lakh) | **Allowed under both regimes** | Not named in 115BAC(2)(i) | Same reasoning |
| 10(12C) | Agniveer Corpus Fund maturity payment | **Allowed under both regimes** (and itself tax-free, unconditionally, per the Finance Act 2023 insertion alongside 80CCH) | Not named in 115BAC(2)(i) | Not relevant — no defence income |

**Why 10(10)/10(10AA)/10(10C)/10(12C) aren't "exceptions" in the 115BAC(2) sense:** the proviso's
disallowance list is a closed, enumerated set of Section 10 clauses — (5), (13A), (14) [prescribed],
(17), (32). Gratuity/leave-encashment/VRS/Agniveer-maturity clauses are simply not on that list, so they
were never at risk; nothing "carves them back in." This matters for the ITR builder only insofar as it
must not assume *all* Section 10 exemptions are regime-gated — only the five enumerated clauses are.

---

## 5. Section 24(b) — home loan interest

| Scenario | New regime? | Citation | Notes |
|---|---|---|---|
| Self-occupied property | **Forgone** | 115BAC(2)(i): "clause (b) of section 24 [in respect of the property referred to in sub-section (2) of section 23]" — section 23(2) is the self-occupied-property valuation rule | Not currently relevant (household has no self-occupied-with-loan case noted) |
| Let-out (or deemed let-out) property | **Allowed** — interest deduction survives in full under the new regime too | The bracketed qualifier limits the 115BAC(2)(i) disallowance to the s.23(2) (self-occupied) case only; s.24(b) interest on a let-out property is untouched | Loss-set-off rules differ, not the deduction itself (see next row) |
| Set-off of house-property loss against other heads | **Restricted under new regime** (separate from the deduction itself) | 115BAC(2), further clause on loss set-off/carry-forward (not independently re-verified verbatim in this session; consistently reported across secondary sources and matches the general "no inter-head set-off of losses attributable to disallowed deductions" design of 115BAC(2)) | Not currently relevant — no let-out property — but "support it cheaply" per the task's framing: if a let-out property is added later, the *interest deduction* itself still computes identically in both regimes; only loss carry-forward/set-off needs regime-aware handling |

---

## 6. Section 57(iia) — family pension deduction

**Allowed under both regimes — and was never disallowed by 115BAC in the first place; a 2024 amendment
specifically raised the new-regime amount.** The bare-act proviso to section 57(iia) itself (not
115BAC) reads:

> "Provided that in a case where income-tax is computed under clause (ii) of sub-section (1A) of section
> 115BAC, the provisions of this clause shall have effect as if for the words 'fifteen thousand
> rupees', the words 'twenty-five thousand rupees' had been substituted;"
— inserted into section 57, clause (iia), by **Finance (No. 2) Act, 2024, Clause 24**, w.e.f. 1 April
2025; gazette-verified in this session from `egazette.gov.in/WriteReadData/2024/255676.pdf`: "(ii) in
clause (iia), before the Explanation, the following proviso shall be inserted with effect from the 1st
day of April, 2025, namely:— ... as if for the words 'fifteen thousand rupees', the words 'twenty-five
thousand rupees' had been substituted" (p. 35–36 of the gazette PDF).

So: under the **old** regime, the deduction is the lower of ⅓ of family pension or ₹15,000; under the
**new** regime, it's the lower of ⅓ of family pension or ₹25,000 — a case where the new regime is
*more* generous, not merely non-restrictive. **Relevant to this household only if some member receives
family pension income** (a survivor's pension from a deceased person's former employer) — nothing in
the stated scope (salary + capital gains + FD/RD + EPF/PPF/NPS) currently indicates that, so flag as
"support if it ever appears," not urgent.

---

## 7. Other individual-relevant carve-outs worth flagging

- **Section 80CCH(1)** (the Agniveer's own contribution, as opposed to the Government's matching
  contribution under 80CCH(2), which is the one 115BAC(2) explicitly names): both halves of the
  Agniveer Corpus Fund are tax-advantaged in substance (EEE-style), but strictly, 115BAC(2)'s carve-out
  text names only "**sub-section (2)** of section 80CCH" — the Government's contribution. Not relevant
  to this household.
- **Rebate under section 87A**: not a Chapter VI-A deduction and not part of 115BAC(2)'s list at all —
  it's a separate rebate mechanism with its own new-regime-specific threshold (nil tax up to ₹12 lakh
  total income for FY 2025-26, vs. ₹5 lakh under the old regime) — already presumably handled by
  `engine/itr/tax_compute.py`'s regime comparison; flagged here only because it's commonly conflated
  with the Chapter VI-A carve-out question but is structurally unrelated.
- **80TTA/80TTB forgone status (repeated for emphasis):** this is the one item in this document most
  likely to cause a silent correctness bug for this specific household, because FD/RD interest income
  is a confirmed income source and 80TTA/80TTB are the two sections that would otherwise reduce it. Any
  new-regime tax computation path must *not* apply either section.

---

## Household-relevant summary (salary + capital gains + FD/RD interest + EPF/PPF/NPS, no business/rental/defence income)

**Confirmed survivors that are, or plausibly could become, relevant to this household under the new
regime:**
1. **Section 16(ia)** — standard deduction (₹75,000) — already confirmed, regime-independent, code
   already correct.
2. **Section 80CCD(2)** — employer's NPS contribution — already confirmed via real Form 16.
3. **Section 57(iia)** — family pension deduction (₹25,000 cap under new regime) — *only* if any
   household member has family pension income; not currently indicated, but cheap to support.
4. **Section 24(b) (let-out property)** — would survive in full if a let-out property is ever added;
   only the loss-set-off/carry-forward rule, not the deduction itself, needs regime-aware logic.

**Confirmed edge cases, not currently relevant, cheap to support correctly if they appear:**
- **Section 80CCH(2)** — Agniveer Corpus Fund (Govt contribution) — needs defence/Agnipath income.
- **Section 10(10)/(10AA)/(10C)/(12C)** — gratuity/leave encashment/VRS/Agniveer maturity — exempt in
  both regimes; only matters if the Form 16 parser ever has to classify one of these events, and the
  important point is *not* to gate them behind a regime check at all.
- **Section 80JJAA** — business/employer-only, irrelevant to an individual with no business income.

**The one correction/addition beyond the already-known 80CCD(2)/80CCH pair:** 80CCD(2) and 80CCH are
genuinely the *only* two Chapter VI-A survivors relevant to this household's current income mix (80JJAA
needs business income, which this household doesn't have) — so narrowly read, that pair is complete for
Chapter VI-A specifically. But the pair is **not** the complete list of "things that survive the new
regime that this household's numbers touch": **80TTA/80TTB being forgone** (this household has FD/RD
interest that must not pick up a savings-interest deduction under the new regime) and **Section 57(iia)
surviving automatically (not as a Chapter VI-A exception at all)** are the two points most likely to be
missed if the carve-out list is mentally filed only under "Chapter VI-A exceptions."

---

## Confidence / sourcing caveats

- **High confidence, directly gazette-verified in this session:** the Finance (No. 2) Act, 2024
  amendment text for section 16(ia) (standard deduction ₹50,000→₹75,000), section 57(iia) (family
  pension ₹15,000→₹25,000), and section 80CCD(2) (employer NPS 10%→14%) — all fetched and extracted
  directly from `egazette.gov.in/WriteReadData/2024/255676.pdf` (Finance (No. 2) Act, 2024, No. 15 of
  2024) in this session, not taken from a secondary summary.
- **High confidence, but indirectly sourced:** the core Section 115BAC(2)(i) disallowance list itself
  (the enumerated section 10/16/24/32/33/35/Chapter-VI-A clauses). Direct `WebFetch` to
  `incometaxindia.gov.in`'s `/w/section-115bac-*` pages and to `indiacode.nic.in`/`incometaxindia.gov.in`
  Act-text pages consistently returned HTTP 403 in this environment (the site appears to block this
  tool's fetches outright, not gate specific content). The quoted text above is what web search surfaced
  as the site's own indexed content, cross-checked for internal consistency across multiple independent
  search queries that each independently reproduced the same clause list and wording. This is good
  evidence but is not the same as this agent having rendered the primary page itself — a future
  researcher with access to a different fetch path (e.g., a logged-in browser, or indiacode.gov.in's
  non-redirecting form) should verify the exact clause letter/numbering directly.
- **Medium confidence:** the Finance Act 2023 insertion of 80CCH / the 80CCH carve-out into 115BAC(2).
  The attempted direct downloads of the Finance Act 2023 gazette text were either blocked (DNS failure
  on `egazette.nic.in`) or returned an incomplete mirror (a `gstcouncil.gov.in`-hosted copy that is
  genuinely the official gazette — verified by its "REGISTERED NO. DL—(N)04/0007/2003—23 ... No. 8 OF
  2023" header — but the fetched copy's direct-tax chapter was truncated/missing in extraction, jumping
  from Chapter II straight to GST-Act amendments). The 80CCH effective-date and mechanism claims rest on
  convergent secondary sources (TaxGuru's Finance Bill 2023 write-up, a CBDT explanatory-notes PDF
  mirrored by voiceofca.in, and the confirmed existence/title of CBDT's own "Highlights of Finance Act,
  2023" PDF) rather than a verbatim primary quote in this session.
- **Not independently re-verified in this session:** the exact wording of 115BAC(2)'s loss-set-off/
  carry-forward restriction (Section 5 above, row 3) and the precise clause number for the "prescribed
  allowances under 10(14)" CBDT notification mechanism. Both are consistently reported across the
  sources checked but weren't traced to a verbatim primary quote here — flagged rather than asserted
  with the same confidence as the gazette-verified items.
- **Income-tax Act, 2025:** search results surfaced that a wholesale recodification (the Income-tax
  Act, 2025) renumbers Section 115BAC as Section 202, effective from Tax Year 2026-27 (i.e. 1 April
  2026) onward. This does **not** affect FY 2025-26 (AY 2026-27) filings, which this project's bundled
  ITR schemas target under the 1961 Act numbering — but it is a one-time heads-up for whenever this
  project's scope extends to Tax Year 2026-27 (AY 2027-28) filings: all section citations in this
  document will need a 1961→2025 Act cross-reference at that point.
