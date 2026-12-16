# Florida source data (Stage 6, org finder)

Small Florida extracts of public data, refreshed with `python run.py --refresh-sources`
(last refresh: 2026-12-14). Do not edit by hand: the next refresh overwrites them.

| File | Rows | Source | Terms |
|---|---|---|---|
| cities.csv | 411 | US Census Bureau, Vintage 2025 population estimates, SUB-EST2025 (https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/cities/totals/sub-est2025.csv) | US government work, public domain (17 U.S.C. 105) |
| counties.csv | 67 | same file (SUMLEV 050) | public domain |
| school_districts.csv | 67 | NCES Common Core of Data, LEA directory 2024-25 (https://nces.ed.gov/ccd/Data/zip/ccd_lea_029_2425_w_1a_073025.zip); regular districts only | public domain |
| health_centers.csv | 54 | HRSA, Health Center Service Delivery and Look-Alike Sites (https://data.hrsa.gov/DataDownload/DD_Files/Health_Center_Service_Delivery_and_LookAlike_Sites.csv); one row per organization | public domain (federal data, no usage limits stated) |
| dotgov_fl.csv | 426 | CISA .gov registry (https://raw.githubusercontent.com/cisagov/dotgov-data/main/current-full.csv); fallback copy, the run fetches it live | public domain |
| wikidata_sites.csv | 440 | Wikidata P856 "official website" by FIPS code (P882 county, P774 place), https://query.wikidata.org/sparql | CC0 |

Wikidata is community-edited: its URL is only a candidate. Every URL, from any source,
is accepted only after the page loads and names the organization (osivex/org_verify.py).
A school district's population is its county's (Florida districts are county-wide).
Clinics have no employee count in any source, so `employees` stays empty.
