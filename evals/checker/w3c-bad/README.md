# W3C BAD ground truth

`barriers.csv` lists the barriers that W3C's evaluation reports name for the four
inaccessible ("before") pages of the Before and After Demonstration (BAD):

- https://www.w3.org/WAI/demos/bad/before/reports/home.html
- https://www.w3.org/WAI/demos/bad/before/reports/news.html
- https://www.w3.org/WAI/demos/bad/before/reports/tickets.html
- https://www.w3.org/WAI/demos/bad/before/reports/survey.html

How the list was made (read 2026-12-11):

- The barrier descriptions are our own short summaries, not W3C's text.
- The reports are organized by success criterion and repeat one failure under several
  criteria. Each barrier appears once per page here, with all the criteria it falls under.
- Only level A and AA criteria are kept: our checker runs the WCAG 2.0/2.1 A and AA
  rules only. AAA entries (1.4.6, 1.4.8, 1.4.9, 2.1.3, 2.4.8–2.4.10, 3.1.4, 3.2.5) and
  F24 under 1.4.6/1.4.8 are dropped.
- The reports work by criterion and do not say where on the page a barrier is. A
  barrier counts as found by axe when a confirmed axe finding on the same page uses one
  of the rules in `axe_rules`. An empty `axe_rules` means no axe A/AA rule can detect
  that barrier, so only manual testing can find it.
- `issue_type` uses the vocabulary in `osivex/evals/issue_types.py`.

Unit: one barrier *type* per page, not each occurrence. Recall here means "share of
the barrier types on the page that axe points to", which is a coarser number than a
per-instance count.
