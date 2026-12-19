# Is the Annual Information Statement (AIS) a source of truth?

**No.** Treat it as a checklist of what others reported, not as the figures to file.

## What the tax department says

From the [official AIS FAQ](https://www.incometax.gov.in/iec/foportal/ais-faq):

- **Can be incomplete.** It holds what the department has at present; "there may be other
  transactions relating to the taxpayer which are not presently displayed" (Q-3).
- **The taxpayer stays responsible** for checking everything and reporting complete and accurate
  information (Q-3).
- **Can overlap.** Values are de-duplicated by pre-defined rules (Q-5), and taxpayers can send
  feedback on an entry (Q-10). "Duplicate / included in other information" is one of the choices
  ([NSDL's FAQ](https://investor.nsdl.com/portal/en/kb/articles/faqs-on-annual-information-statement-ais-26-10-2023)).
- For TDS/TCS, the AIS itself says to rely on Form 26AS where the two differ.

## What a real AIS showed

- The same dividend appeared twice: once from the company's TDS return and once from its SFT report.
- Superseded entries stayed listed, marked "Inactive".
- A dividend recorded in the portfolio was absent from the AIS.
- The portfolio was wrong too: dividends after a bonus issue ignored the bonus shares.

## What the app does

- Counts Active entries only, and takes the larger of a payer's TDS and SFT reports.
- Fills blank interest and dividend cells, lists every payer, and asks for a check. Typed figures win.
- Questions repeated entries, and reports differences from the portfolio without picking a side.
- Takes TDS credits from Form 26AS, never from the AIS.
