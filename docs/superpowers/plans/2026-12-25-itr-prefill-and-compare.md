# ITR: pre-filled data, comparison, late and revised returns

Status: in progress

## Goal
Use the department's pre-filled JSON as a second source: fill blanks from it, show where it differs from the tracker, and
produce a file for an original, late or revised return under either regime. The pre-filled file is never edited or passed on.

## Decisions
- Last year's ITR JSON is optional. Old losses start from the department's figure; a different one of ours is a warning.
- Without a pre-filled file everything can still be typed, with Form 16, AIS and Form 26AS. It is recommended, not required.
- Open differences need a confirmation before the file is made; they do not block it.
- Deductions in the pre-filled file are suggestions only (it offers 80TTB to people under 60).
- Schedule FA is part of every generated file that needs it.

## Steps
1. Fixes: SGB interest is other income, Form 16 employee name, ZIP+4, steps never ticked
2. Pre-filled JSON: parser, merge (blanks only, no doubled TDS or challans), upload in Documents
3. Regimes: a late return cannot use the old regime; suggestions say which regime they count in
4. Review: ours, the department's, the difference; a choice per row
5. Filing type: original, late, revised with receipt number and date; a filed return stays as filed
6. Schedule FA in the generated file, checked in the offline utility
7. Tests: both regimes, ITR-1 and ITR-2, original, late and revised; made-up data only. README.md, CLAUDE.md, CONTEXT.md

## Out of scope
Portal upload, ITR-3 and ITR-4, units sold per folio.
