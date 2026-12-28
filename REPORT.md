\# Mini Clinical Data Platform

\*\*Answer: 66 patients.\*\*



\## Design

CSVs -> DuckDB (in memory) -> clean and log -> pseudonymise and date shift -> clinical.duckdb -> count-only API.



\## Cleaning (rows affected)

\- Exact duplicate observations removed: 1,249

\- Invalid medication stop dates blanked: 70

\- eGFR unit mL/min relabelled to mL/min/{1.73\_m2}: 14,640

\- Enzyme unit \[iU]/L relabelled to U/L: 30

\- Globulin in g/dL instead of g/L, rejected: 10

\- Unknown patients, invalid event dates: none found

\- Blank stop dates are kept (ongoing)

\- Calendar dates used as written; drug names reduced to generic by simple rules



\## Privacy

Only allow-listed columns are kept. IDs are keyed hashes. Each patient's dates shift by 1-365 days either way. Counts under 10 are refused.



\*\*Combined queries:\*\* subtracting two allowed counts can reveal one person. I would log queries per user, refuse a query whose patient set differs from an earlier one by fewer than 10, limit query volume, and round or add noise.



\## Bad input tests

Convertible unit: converted. Wrong unit, impossible date, unknown patient, duplicate: rejected and logged. Single-patient query: refused.



\## Own feature

verify.py recomputes the answer from the raw files and compares. Idea: my first unit rule rejected 14,680 rows while the answer looked fine, so results need an independent check.



\## Limits and left out

No login or UI; protection against combined queries is not coded; the database holds row-level pseudonymised data and must stay private; race, gender and shifted birth date could still help re-identify someone.



\## AI log

Used Claude to write the pipeline, API, tests, verify script and report draft. It got wrong: the first unit rule rejected valid eGFR and enzyme rows, and verify.py used a DuckDB call my version rejects. Changed: checked units in the raw data, added relabelling rules, fixed the call.

