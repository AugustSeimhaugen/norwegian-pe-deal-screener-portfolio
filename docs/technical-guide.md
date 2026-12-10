# Technical guide

This guide preserves implementation details and development milestones. See the
[portfolio README](../README.md) for current scope and the quickest way to run the app.

A local Streamlit application for searching Norwegian companies from public
registry data. The project is designed as a lightweight private-equity sourcing
tool: it turns the full Brønnøysundregistrene entity inventory into a searchable
SQLite database with company profiles, a transparent registry screening score,
and a persistent sourcing shortlist.

## Why this project

Private-equity sourcing starts with finding relevant companies in a fragmented
market. Brreg provides authoritative public registry data, but its full dataset is
not an investment workflow by itself. This project creates a simple local layer for
searching that universe and lays the groundwork for transparent screening and
shortlisting.

## Current MVP

- Manual, streamed download of the full Brreg entity CSV
- Schema inspection and logging before import
- Chunked cleaning so the full file does not need to fit in memory
- Stable internal field names and graceful handling of missing columns
- Atomic import through a staging table into SQLite
- Import freshness metadata (`last_imported_at`)
- Indexed name-prefix and organisation-number search
- Filters for legal form, county, municipality, NACE industry, registration
  year, VAT status, registered employee-count signal, and distress status
- Exact total result counts, stable sorting, and SQL-backed pagination
- Selectable result rows with full company profile views
- Explicit single-company detail refreshes from the official Enhetsregister API
- Current-page and filtered-result CSV exports
- Deterministic 0–100 registry screening score with a complete point breakdown
- Persistent shortlist with editable notes and Review, Contact, or Passed status
- Shortlist CSV export and preservation across Brreg company refreshes
- On-demand structured financial statements for a company or the shortlist
- Idempotent SQLite financial cache with source and retrieval timestamps
- Cached revenue, EBIT and net-income histories with currency-separated charts
- Revenue YoY/CAGR, profit margins, equity ratio and debt/equity with calculation notes
- Latest cached financial figures and coverage metadata in shortlist CSV exports
- Cached-only financial peer cohorts by exact NACE industry or two-digit division
- Per-metric peer medians, quartiles and target percentiles with explicit sample counts
- Explicit single-company sourcing evidence packages with an offline HTML brief
  and canonical JSON evidence attachment in one ZIP

The app never downloads registry data during a search. Full Enhetsregisteret
inventory refreshes are explicit command-line operations. A profile can refresh
only its own official company details, while financial refreshes are explicit
per-company or shortlist actions in the UI.

## Data source

The initial source is the [Brønnøysundregistrene Enhetsregisteret open-data CSV](https://data.brreg.no/enhetsregisteret/api/enheter/lastned/csv).
Brreg serves the total inventory as a gzip-compressed CSV. The file can contain
quoted values, embedded quotation marks, and line breaks, so the importer uses a
CSV parser rather than splitting lines manually.

Financial fields come only from Brønnøysundregistrene's official
[Regnskapsregister API](https://data.brreg.no/regnskapsregisteret/regnskap/swagger-ui/swagger-ui/index.html).
The app uses its structured JSON endpoint; it does not scrape company websites or
parse annual-account PDFs. Brreg open datasets are licensed under the
[Norwegian Licence for Open Government Data (NLOD) 2.0](https://data.norge.no/nlod/no/2.0).

## Code and third-party data terms

The original application code is published for portfolio review under default
copyright. This repository grants no separate open-source license.

The app uses open data made available by Brønnøysundregistrene under NLOD 2.0
for the [entity registry](https://www.brreg.no/bruke-data-fra-bronnoysundregistrene/datasett-og-api/)
and [structured financial key figures](https://data.norge.no/en/datasets/8132460c-91ab-3950-a54b-a54ee20c62e9/regnskapsregisteret).
The bundled financial API fixture uses fictional identifiers and amounts in
the shape of the Brreg response. The memo evaluation cases use synthetic data.
Local downloads, databases and news caches are excluded from the repository.
Optional GNews use is subject to [GNews terms](https://gnews.io/legal/terms-of-service)
and applicable publisher rights. Optional AI memo requests use the OpenAI API
under its [data controls](https://developers.openai.com/api/docs/guides/your-data).

## Tech stack

- Python
- Streamlit
- pandas
- SQLite (through Python's standard library)
- requests
- pytest

## Run locally

Python 3.11 or newer is required (the SQLite client uses `Connection.getlimit`).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Download and import the full registry (the download is large and can take time):

```powershell
python -m src.ingest_brreg --download
```

If you already downloaded the file, import it directly:

```powershell
python -m src.ingest_brreg --csv C:\path\to\enheter.csv.gz
```

Databases imported by an early version of this project can be upgraded in
place. This preserves every company row and the original import timestamp while
backfilling VAT, registered employee-count, and derived county fields:

```powershell
python -m src.ingest_brreg --backfill-flags
```

To inspect the current source columns without changing the database:

```powershell
python -m src.ingest_brreg --csv C:\path\to\enheter.csv.gz --inspect-only
```

Start the app:

```powershell
streamlit run app.py
```

Open a company profile and select **Refresh registry data from Brreg** to merge
the latest official Enhetsregister record into that existing local company row.
Fields omitted by the API keep their imported values; explicit nulls remain
unknown. The operation does not replace the company inventory and does not touch
shortlist entries or cached financial records. Optional connection settings are:

```powershell
$env:BRREG_REGISTRY_API_BASE_URL = "https://data.brreg.no/enhetsregisteret/api/enheter"
$env:BRREG_REGISTRY_API_CONNECT_TIMEOUT_SECONDS = "5"
$env:BRREG_REGISTRY_API_READ_TIMEOUT_SECONDS = "30"
```

Open a company profile and select **Refresh financials from Brreg**, or open the
shortlist and select **Refresh financials for shortlist from Brreg**. These are
explicit, on-demand requests. No financial request is made for the complete
company database.

The production structured endpoint currently responds without credentials. Its
generated OpenAPI also declares HTTP Basic authentication, so optional credentials
are supported without being stored in the repository:

```powershell
$env:BRREG_FINANCIAL_API_USERNAME = "your-username"
$env:BRREG_FINANCIAL_API_PASSWORD = "your-password"
```

Do not put credentials in source files or `.env` files that could be committed.
`.env` and Streamlit secrets are ignored by Git. Optional connection settings are:

```powershell
$env:BRREG_FINANCIAL_API_BASE_URL = "https://data.brreg.no/regnskapsregisteret/regnskap"
$env:BRREG_FINANCIAL_API_CONNECT_TIMEOUT_SECONDS = "5"
$env:BRREG_FINANCIAL_API_READ_TIMEOUT_SECONDS = "30"
```

Run the tests:

```powershell
pytest
```

Tests include isolated Streamlit profile/shortlist smoke checks, temporary SQLite
databases, and mocked API responses. They never migrate or refresh the real
database. `pytest.ini` restricts discovery to `tests/`, excluding local data files.

Local downloads and SQLite files are stored under `data/` and ignored by Git.
Schema upgrades are data-preserving and run automatically when the app or importer
opens an older database. The shortlist is stored independently from company rows,
so an atomic Brreg refresh does not delete sourcing notes or deal statuses.
The Phase 2A migration upgrades only the legacy `financials` placeholder table.
Compatible legacy rows are copied to the new period/type identity before the old
table is removed; company and shortlist tables are not rebuilt.
Phase 2B requires no schema migration and keeps all existing cached periods.

## Working with the full dataset

The current Brreg inventory contains approximately 1.17 million companies. The
app keeps that universe in SQLite and loads only the requested result page into
pandas. Filter predicates are parameterized, sort expressions are allow-listed,
and indexes cover name prefixes, organisation numbers, legal form, NACE,
municipality/county codes, registration dates, registry signals, and distress
flags. Small filter dictionaries and recent result pages are cached in Streamlit.

Full filtered CSV exports are capped at 100,000 rows to protect local memory.
The current page can always be exported; narrow the filters before exporting a
larger screened universe.

## Registry-based screening heuristic

The score is deterministic for a given reference date, uses only currently
imported Brreg fields, and is kept in `src/scoring.py` rather than in the
Streamlit UI. It follows five dimensions totaling 100 points:

- Registry status: 30 points when all imported distress flags are confirmed false
- Company type: AS 20, ASA 15, ENK 5, and graduated scores for other legal forms
- Company age: 5 below one year, 10 at 1–3 years, 18 at 3–10 years, and 20 from
  ten years
- Industry attractiveness: up to 20 using a configurable longest-prefix NACE
  dictionary; unconfigured or missing industries receive a neutral 10
- Operational signals: VAT +4, registered employee-count signal +4, website +2

If bankruptcy, liquidation, or forced liquidation is active, the total score is
capped at 20. The breakdown shows the uncapped components and any cap adjustment.
The default NACE-prefix dictionary is a documented module-level constant and can
be replaced when calling the scorer. This is a registry-based sourcing heuristic,
not investment advice or a substitute for financial, commercial, legal, or
operational diligence.

## Shortlist workflow

Open a company profile to add or remove it from the shortlist. Shortlisted
companies can be managed in the dedicated **Shortlist** view, where notes and the
deal status (`Review`, `Contact`, or `Passed`) are editable. The view shows the
latest company registry data and current score, while the shortlist entry itself
remains present if a later Brreg refresh changes or temporarily omits the company.
The complete shortlist can be exported to CSV.
The export now left-joins one latest cached financial record per company. Entries
without accounts are retained with `financial_coverage = Not cached`; missing
figures are blank, not zero. Columns prefixed `financial_` include accounting
period/type, currency, unscaled monetary figures, ratios, source, retrieval time,
coverage and age. Ratios are fractions (`0.2` means 20%); debt/equity is a multiple.
Financial columns come from one record, never a mixture of years or account types.

## Financial-data foundation

`src/brreg_financial_api.py` is a dedicated timeout-bound client for the official
structured Regnskapsregister endpoint. It supports the API's optional year and
account-type (`SELSKAP` or `KONSERN`) filters, optional environment-backed Basic
authentication, explicit handling for authentication failures, timeouts, malformed
payloads, server errors, and HTTP 429 responses.

Normalized records preserve the accounting-period start/end, year, account type,
currency, revenue, operating profit, annual result, assets, equity, short-term
debt, long-term debt, total debt, and interest expense when those fields are
present. For interest expense, both reported components are summed; if only one
component is reported, its value is preserved as a reported subtotal rather than
discarded or treated as a complete total. Interest expense remains SQL `NULL`
only when neither component is reported, while explicit zeroes remain zero. The
source JSON records component presence so completeness stays auditable. Other
missing figures also remain SQL `NULL`; the importer never substitutes zero. The
source response is retained as JSON alongside the official source label, source
record ID, and retrieval timestamp. Repeated refreshes upsert the same
organisation/period/account-type record rather than creating duplicates.

Multi-company financial-cache lookups split organisation numbers into bounded
SQLite parameter batches, rank the latest record within each company, and then
combine the batches in deterministic organisation-number order.

As verified on 30 August 2026, Brreg does not publish a numeric request quota for
the structured key-figures endpoint and does not return rate-limit headers on a
normal response. The app therefore makes no quota assumption: it stays on demand,
does not bulk-fetch the 1.17 million-company universe, and surfaces `Retry-After`
when Brreg returns HTTP 429. Brreg describes this key-figures service as a preview
that may change, so cached source JSON and defensive response validation are kept
for traceability.

## Phase 2B: cached financial analysis

Open a company profile's **Financial statements** section. Choose standalone or
consolidated accounts and Units, Thousands or Millions. The profile shows revenue,
EBIT and net income, historical ratios, revenue growth, and simple trend charts.
**All cached financial statements** retains access to alternative periods and
account scopes excluded from the annual trend. No financial data is fetched just
by opening a profile, changing a chart control or exporting the shortlist.

### Period and amendment policy

`src/financial_policy.py` defines the same ordering for company profiles,
shortlist latest-record queries, exports and financial analysis:

1. Valid periods before invalid periods, then newest accounting-period end first.
2. At the same end date, prefer standalone (`SELSKAP`) over consolidated (`KONSERN`).
3. Within that scope/end date, prefer a full-year period over a stub or extended
   period; remaining ties prefer the earliest start (longest period).

A full year is operationally defined as 365 or 366 inclusive days; fewer days is
a stub and more is an extended period. This is a duration-based heuristic, not a
claim about filing status. Fiscal years need not match calendar years. A stub
ending *later* than the last full year can therefore be the latest record; its
duration is disclosed and its figures are never presented as annualised values.
Standalone and consolidated series are analysed separately, never stitched
together. For the chosen scope, one preferred record per period end is used.

An amended observation has the exact same organisation number, start, end and
account type. It replaces that cached snapshot only if its retrieval timestamp
is at least as recent. Replaying an older retrieval cannot overwrite a newer
snapshot. An invalid legacy retrieval timestamp can be replaced by a known one
on refresh. The most recently retrieved observation is **not** proof of the latest
official amendment: neither the source ID nor the retrieval timestamp is treated
as a filing date. Conflicting versions of the same identity within one API
response are rejected without changing financial rows because amendment order is
not reliably supplied; identical duplicates collapse. Stub periods and different
scopes have different identities and remain stored. The cache stores one observed
version per identity, not an amendment audit trail. Existing shortlist-refresh
transaction boundaries are unchanged.

### Metric definitions and unknown values

All calculations are pure functions in `src/financial_metrics.py`, independent
of Streamlit, HTTP and SQLite. Monetary fields retain the Phase 2A mapping:
revenue is reported operating income (`sumDriftsinntekter`), EBIT is operating
profit (`driftsresultat`), and net income is annual result (`aarsresultat`).

| Metric | Calculation and validity rule |
| --- | --- |
| Revenue YoY | Current revenue / prior revenue − 1; requires consecutive comparable full years |
| Revenue CAGR | (Latest revenue / oldest revenue)^(1 / elapsed fiscal years) − 1 |
| EBIT margin | EBIT / revenue, with positive revenue |
| Net margin | Net income / revenue, with positive revenue |
| Equity ratio | Equity / total assets, with positive assets |
| Debt/equity | Reported total debt / equity, with positive equity; not net debt |

Growth requires the same company, account type, known currency and fiscal
year-end (February 28/29 month-ends are comparable), with full-year durations.
Revenue growth bases must be positive; final revenue may be zero (−100% growth)
but not negative. Zero/negative denominators, missing values and non-finite
results produce **Unknown** with an explanation. Negative profits and negative
equity ratios remain meaningful when their denominators are positive. Missing
figures are never filled from another period or changed to zero.

CAGR uses the oldest and latest selected periods, and displays both dates and
the actual year span. Missing intervening years or revenue values do not prevent
an endpoint CAGR; observed currency, scope, duration or fiscal-year-end changes
do. CAGR does not imply continuous coverage. YoY does not jump over missing years.
Charts show only known full-year amounts in the selected currency, with points
for isolated observations and broken lines at missing years/figures or changes
in comparability. Stub/extended figures remain visible in the tables and latest
cards, but are excluded from annual trend charts and growth.

### Currency, coverage and freshness

Amounts are shown with their reported currency code (for example **NOK**) and
an explicit scale. Thousands divides cached amounts by 1,000; Millions divides
by 1,000,000. CSV amounts remain in reported currency units. There is no implicit
thousands multiplier, FX conversion, inflation adjustment or mixing of currencies.
Unknown currency is labelled, and no currency-based chart or growth is calculated
from it. Within-period ratios do not require a known currency because units cancel.

Coverage is limited to locally cached records. As checked against Brreg's
[official service catalogue](https://data.norge.no/nb/data-services/4dabc5ea-b57b-3b68-9e48-2ff993be3f6e/nokkeltall-fra-arsregnskapet)
on 5 September 2026, the open service describes the **latest filed accounts**;
historical/consolidated access is restricted or may be unavailable. The current
[OpenAPI](https://data.brreg.no/regnskapsregisteret/regnskap/v3/api-docs) exposes
optional year/type parameters but does not guarantee public historical coverage.
Phase 2B therefore analyses what is cached; refreshing a company does not promise
a multi-year history. No alternative provider or bulk historical collection is
used. No live company API request was needed to implement or test this phase.

Use the existing **Refresh financials from Brreg** action for the selected company,
or the explicit shortlist refresh action. Newly observed periods accumulate in
SQLite; an empty API result does not erase previous accounts. If you have access
to a specific earlier year, the existing Python service supports a single-company
request via `refresh_company_financials(org_number, year=2024, account_type="SELSKAP")`;
availability and the optional environment-backed credentials remain subject to
Brreg's access policy. The UI does not issue automatic year-by-year requests.

Profiles disclose selected period range/count, missing core fields, source,
retrieval time, cache age and accounting-period age. The shortlist shows how many
entries have accounts, with per-record retrieval times; CSV also includes age and
completeness fields. Core coverage checks revenue, EBIT, net income, assets,
equity and total debt; “complete core figures” does not mean every API field is
present. Interest expense separately indicates a partial subtotal or both reported
components. Blank financial cells mean unknown. Retrieval age measures cache
freshness, not accounting recency: refreshing old accounts does not make their
period current. Unknown or future timestamps/period ends have unknown age.

Phase 2B adds no financial scoring, database-wide financial filters, peer analysis,
AI, third-party sources or changes to the registry score.

## Phase 2C: cached financial peer comparison

On a company profile, enable **Show cached peer comparison** under **Cached
financial peer comparison**. Choose exact NACE industry or two-digit NACE division,
all companies with cached financials or shortlist only, and standalone (`SELSKAP`)
or consolidated (`KONSERN`) accounts. Only target scopes with a valid full-year
record are offered. Select a target period and the display scale for revenue.
These controls are independent of the Phase 2B historical-analysis controls.

The section shows six metrics: revenue, revenue YoY growth, EBIT margin, net
margin, equity ratio and debt/equity. Each has the target value, peer median,
lower/upper quartiles, target percentile and valid peer count. The compact table
shows the target alongside up to 25 peers per page, including period dates,
currency, source, retrieval time and missing-metric reasons. Choose a metric for
the simple distribution plot. Statistics and the plot always use the complete
eligible cohort, not just the visible page; tied points may overlap.

### Cohort and period methodology

- **Cached population only:** candidates are distinct organisation numbers in
  SQLite's `financials` table, not the 1.17-million-company registry. A company
  without cached accounts cannot be a peer. The target is always excluded from
  benchmark statistics, even if shortlisted; it is displayed separately.
- **Industry:** match the current primary `nace_code` exactly (for example
  `62.010`) or by its first two digits (`62`). Missing/malformed NACE codes and
  cached organisations with no current registry row are excluded. This does not
  reconstruct historical NACE membership or map between NACE classification
  versions. It does not infer industry from a company name or secondary codes.
- **Shortlist:** shortlist-only applies to benchmark companies; the target need
  not be shortlisted. Deal status does not change membership. No automatic
  distress exclusion, size filter or quality weighting is applied.
- **Full years and scope:** use the existing 365/366-inclusive-day full-year
  definition. Stub, extended and invalid periods are excluded. Within one company,
  scope and period-end calendar year, select exactly one full-year record using
  `account_order_key`: latest period end, then the existing deterministic
  start-date preference. Alternative full-year records cannot add observations.
  Exact-identity amendments are already resolved by the Phase 2B cache policy;
  peer comparison neither reinterprets amendment IDs nor changes stored records.
- **Comparison year:** every peer's selected period ends in the same calendar
  year as the selected target period. The `accounting_year` label does not override
  actual dates. Different fiscal month-ends are allowed and disclosed in the
  table; their economic exposure and filing timeliness may differ. Standalone
  and consolidated accounts are never mixed.
- **YoY:** compare the selected full year with that company's preferred full
  year ending in the preceding calendar year. Reuse `revenue_growth` from
  `financial_metrics.py`, including its positive prior-revenue, known matching
  currency and matching fiscal-year-end checks (including February 28/29).
  Missing prior years, changes in currency or fiscal year-end make growth unknown.
  The peer section uses one full year per year; unlike the Phase 2B all-period
  history, intervening stubs/alternatives are not predecessor observations.
- **Currency:** monetary revenue is benchmarked only against peers with the
  same known reported currency as the target. No FX conversion is performed.
  A currency mismatch makes that peer's comparative revenue unknown in the
  table/plot but does not remove it from ratio comparisons. Unknown target currency
  prevents any revenue benchmark. Ratios may span currencies because units cancel;
  each company's own YoY currency must still be consistent across its two years.
- **Missing figures:** use the existing financial metric functions and denominator
  rules. Missing/non-finite figures and invalid denominators are unknown, never
  zero. Explicit zero numerators remain zero when valid. Every metric has its own
  valid peer count; no values are filled from another company or period.

### Statistics and sample-size policy

Peer quartiles use linear interpolation at zero-based position `(n - 1) × p`
in the sorted valid values (`p = 0.25, 0.5, 0.75`; the middle is the median).
They may be displayed with one or two peers as descriptive raw comparisons, with
an **insufficient sample** label. No valid peers means unknown summary values.

The target's deterministic **midrank empirical percentile** is:

`100 × (number of peers below target + 0.5 × number equal to target) / valid peers`

Ties use exact numeric equality before display rounding. The target is not part
of the denominator. All-equal samples give 50%; targets below/above all peers
give 0%/100%. At least **three valid peers for that particular metric**, and a
known target value, are required to display a percentile. Three peers is a
minimum display guard, not evidence of statistical representativeness.
Higher percentiles mean larger numeric values, **not necessarily better outcomes**,
particularly for leverage. There is no composite peer score or investment advice.

### Coverage, exclusions and query limits

These results describe a manually accumulated, potentially biased **local cache**,
not the Norwegian market. Shortlist-only cohorts are additionally selection-biased;
small samples and differing fiscal year-ends can make comparisons misleading.
No extra financial requests are triggered by showing or changing this section.

The UI accounts for all cached company candidates with a first-applicable exclusion
reason: target; outside shortlist (when selected); missing current registry row;
missing/invalid NACE; different industry; missing selected account scope; missing
period-end year; only stub/extended periods; or invalid periods. It separately
reports discarded period records for industry-matching candidates in the chosen
scope/year (unparseable end dates are counted as invalid). Per-metric exclusions,
including currency and denominator failures, are separate and shown in the
summary notes. These counts have different units and should not be added together.
Retrieval times remain cache timestamps, not filing dates or assurance of freshness.

`src/peer_comparison.py` contains pure cohort policy and statistics;
`src/peer_data.py` handles SQLite reads; `src/peer_views.py` only presents results.
The reader uses one read-only transaction, bounded parameter batches (up to 900
organisation numbers, reduced for SQLite's runtime limit), and only needed
financial fields—never source JSON or the full registry in pandas. Query-plan
tests show a covering financial-index scan over cached organisations followed
by primary-key lookups into companies and shortlist. No additional index or
schema migration is required. The existing database and refresh workflow are
unchanged.

There are safety limits of **5,000 industry/population-matching cached candidates**
(before period eligibility) and **50,000 financial history rows** including the
target, across those candidates' cached years/scopes. If either limit is exceeded,
the comparison is refused with instructions to narrow to exact industry or
shortlist. No partial or silently sampled benchmark is returned. Paging changes
only the displayed peer table, never these population or calculation rules.

## Phase 3A: canonical financial screening score

The company profile now displays a financial assessment separately from the
registry score. It measures reported operating profitability, the equity cushion
and recent growth under explicit screening rules. It is not a valuation, credit
rating, default probability or investment recommendation. Peer percentiles,
revenue size, net margin and total debt/equity are not score inputs.

The canonical `financial-v1` configuration lives in
`src/financial_score_policy.py`. Its frozen policy parameters contain weights,
anchors, caps, coverage requirements, freshness ages, scope preference and sector
exclusions. `src/financial_scoring.py` performs pure calculations, and
`src/financial_score_views.py` renders the assessment without database writes or
API calls. Existing score, peer, refresh and database behavior is preserved.

| Component | Weight | Metric percentage -> component score / 100 |
| --- | --- | --- |
| EBIT margin | 45 | -5% -> 0; 0% -> 20; 5% -> 50; 10% -> 75; 20% -> 100 |
| Equity/assets | 35 | 0% -> 0; 10% -> 20; 20% -> 50; 30% -> 75; 50% -> 100 |
| Revenue YoY | 20 | -20% -> 0; -10% -> 20; 0% -> 50; 10% -> 75; 20% -> 100 |

Interpolate linearly between anchors, saturate outside endpoints, and multiply
each component score by its weight / 100. Configuration ratios use fractions
(0.10 = 10%). Calculations retain full precision; totals display one decimal.
These thresholds are design choices, not empirically calibrated industry norms.

Provisional v1 guardrails cap the overall score at 25 for zero/negative equity,
59 for equity/assets strictly between 0% and 10%, and 49 for negative EBIT.
Zero EBIT does not trigger the operating-loss cap; exactly 10% equity/assets does
not trigger the thin-equity cap. Apply the lowest triggered maximum after the
weighted sum. Show raw and final totals and every triggered guardrail. These
caps are screening rules to revisit during calibration, not insolvency tests.
Net losses and registry distress generate warnings without extra financial-score
penalties. Registry distress remains independent of historical financial results.

### Coverage and accounting periods

All three metrics and 100% of scoring weight are required for a full score.
Known EBIT margin and equity/assets without growth produce only an observed
subtotal out of 80 available points. Missing either of these core metrics
produces components only, with no subtotal. Missing data is never zero and
partial assessments are never normalized to a score out of 100. Coverage measures
observed scoring weight, not confidence. Negative EBIT/equity remain known values.

Use the latest preferred full-year period in the selected scope, using the
existing annual selection policy. Default to standalone where annual records
exist; otherwise use consolidated. Do not mix scopes or fill current components
from older records. YoY requires the preceding comparable full year; do not
substitute CAGR. Newer non-annual records are disclosed but do not replace the
annual scoring period. Future selected full-year periods withhold assessment;
invalid periods are excluded by the shared period policy.

A valid primary NACE code is needed to check applicability. Divisions 64–66
(financial-sector companies) receive Model not applicable. Other companies use
the generic operating-company model; classification alone does not establish
suitability, and low-margin or capital-intensive business models need context.
No sector attractiveness points are awarded.

### Freshness, evidence and policy identity

Periods older than 730 days are labelled historical. Retrieval older than 90
days prompts a refresh recommendation without subtracting points. Exactly 730
or 90 days does not cross the corresponding threshold. Missing or future
retrieval timestamps have unknown age. Refreshing old accounts cannot make their
period current. Both ages are assessed against a recorded reference date.

Only full, non-historical canonical assessments are eligible for any future
default current-score ranking; this increment does not add database-wide ranking.
The policy/evidence expander records company identity, scope, current/prior inputs,
source references, retrieval timestamps, assessment date, component calculations,
coverage, caps, policy parameters, version and a SHA-256 parameter fingerprint.
This is a reproducible in-memory assessment, not a new persisted audit-history
table. No schema migration is required.

Future customized configurations must use `kind="custom"` and their own version.
They cannot claim the canonical policy identity or enter canonical ranking.
No user weighting controls are added in this version. Changes to canonical
parameters require a new canonical version and regression examples. Keep the
provisional caps under review during subsequent calibration.

## Project structure

```text
.
├── app.py
├── README.md
├── requirements.txt
├── data/
│   ├── raw/
│   └── processed/
├── src/
│   ├── __init__.py
│   ├── brreg_financial_api.py
│   ├── brreg_registry_api.py
│   ├── config.py
│   ├── database.py
│   ├── evidence_package.py
│   ├── evidence_package_views.py
│   ├── financials.py
│   ├── financial_policy.py
│   ├── financial_metrics.py
│   ├── financial_formatters.py
│   ├── financial_views.py
│   ├── financial_score_policy.py
│   ├── financial_scoring.py
│   ├── financial_score_views.py
│   ├── peer_comparison.py
│   ├── peer_data.py
│   ├── peer_views.py
│   ├── formatters.py
│   ├── gnews.py
│   ├── ingest_brreg.py
│   ├── news.py
│   ├── news_matching.py
│   ├── news_models.py
│   ├── news_policy.py
│   ├── news_store.py
│   ├── news_views.py
│   ├── registry.py
│   └── scoring.py
└── tests/
    ├── test_cleaning.py
    ├── test_brreg_financial_api.py
    ├── test_brreg_registry_api.py
    ├── test_database.py
    ├── test_evidence_package.py
    ├── test_financials.py
    ├── test_financial_metrics.py
    ├── test_financial_scoring.py
    ├── test_news.py
    ├── test_news_views.py
    ├── test_peer_comparison.py
    ├── test_streamlit.py
    ├── streamlit_smoke.py
    ├── test_formatters.py
    ├── test_registry.py
    └── test_scoring.py
```

## Limitations

- Structured financial coverage is limited to what Brreg returns for the requested
  company. Some entities, account types, periods, or figures may be unavailable.
- The Brreg v2 CSV provides `harRegistrertAntallAnsatte` (whether an employee
  count is registered), not a distinct employer-register membership field. The
  UI labels this signal explicitly.
- County is derived from the current two-digit municipality-code prefix. Historic
  or foreign municipality codes may remain without a county name.
- Company-name search is prefix based so it can use the SQLite index efficiently.
- The registry score does not use revenue, profitability, employees, ownership,
  debt, valuation, market information, or qualitative diligence.
- Financial refreshes are on demand; peer analysis is limited to cached records.
  There is no full-universe backfill, advanced charting, PDF extraction, web scraping, AI, or automated
  outreach in this increment.
- No screening score should be interpreted as investment advice.
- The app is local and single-user; SQLite is not intended as the final production
  database for a hosted multi-user service.

## Roadmap

### Phase 1

- Brreg company database
- Search/filter dashboard
- Company profile page
- Registry-based PE score
- Shortlist

### Phase 2

- Financial statements from Regnskapsregisteret (Phase 2A foundation implemented)
- Revenue/profitability/debt metrics (Phase 2B implemented on cached records)
- Company trend charts (Phase 2B implemented; subject to cached historical coverage)
- Cached financial peer comparison (Phase 2C implemented; no market-wide coverage)

### Phase 3

- AI-generated investment memo
- News/search integration (Phase 3B: explicit metadata discovery, disabled by default)
- Export shortlist to Excel/PDF
- Canonical financial screening score (Phase 3A implemented; provisional v1 caps)
- Single-company sourcing evidence package (Phase 3C implemented)

## Phase 3C: single-company sourcing evidence package

Company profiles provide an explicit **Generate evidence package** action. It
captures company, metadata, and cached financial rows in one read-only SQLite
transaction and makes no network request or database write. The selected account
scope and annual period are shown before generation. Generated bytes stay bound
to that company, scope, and frozen snapshot across Streamlit rerenders.

The download is one ZIP containing exactly a self-contained, print-friendly
`brief.html` and a canonical `evidence.json`. Both files come from the same frozen
evidence object and identify the package, policies, inputs, metrics, assessments,
deterministic follow-up questions, limitations, and SHA-256 evidence checksum.
Missing values remain unknown, monetary amounts retain reported currency units,
and existing annual-selection and scoring policies are reused unchanged. A company
without eligible accounts still receives a registry-first brief.

The package excludes peers, news, user notes, AI narrative, valuation, and
diligence conclusions. It is a local sourcing brief, not an investment memo,
official filing archive, supported PDF export, or investment recommendation.

## Phase 3B: informational company news

Company profiles have an explicit **Search news** action. Opening a profile,
changing controls, reviewing an association, or rerendering does not call a news
API. News never changes registry or financial scores and supplies no sentiment
score. There is no article scraping, automatic summary, memo export, background
monitoring, bulk search, or automatic pagination.

### Provider setup (optional; no subscription purchased)

News is disabled by default. To test with an existing GNews API key, set these
environment variables in the same PowerShell session used to launch Streamlit:

```powershell
$env:NEWS_PROVIDER = "gnews"
$env:GNEWS_API_KEY = "YOUR_LOCAL_API_KEY"
$env:GNEWS_PLAN = "free"
```

Never commit a real API key. The adapter uses the supported `X-Api-Key` header,
not a query-string credential. Keys and raw HTTP error bodies are not written to
the news cache or shown in application errors. Do not enable credential-bearing
HTTP wire/debug logging. No live calls are made by the tests.

The free configuration limits requests to 10 articles and 7/30-day windows and
discloses the provider's 12-hour delay and development/testing restriction. It is
not suitable for commercial production. `GNEWS_PLAN=essential` enables 25-result
and 90-day options **only if you separately obtain the appropriate entitlement**;
setting it does not buy or verify a subscription. No paid subscription or
long-term provider choice has been approved. Set `NEWS_PROVIDER=disabled` to stop
new searches. That does not imply account cancellation or immediate cache purge.

Current provider references (checked 2026-09-16):
[pricing](https://gnews.io/pricing),
[authentication](https://docs.gnews.io/authentication),
[search parameters](https://docs.gnews.io/endpoints/search-endpoint),
[terms](https://gnews.io/legal/terms-of-service).

### Replaceable interface and conservative matching

- `src/news_models.py`: normalized metadata contracts, capabilities, query preview
  and `NewsProvider` protocol. No full-article or image field in the contract.
- `src/gnews.py`: initial adapter only; timeout-bound single requests, safe errors,
  metadata validation, no redirects/retries/publisher requests.
- `src/news.py`: explicit orchestration. Only the configuration factory selects
  GNews; matching/storage/UI work with the normalized interface.
- `src/news_matching.py`: deterministic `company_news_match_v1`.
- `src/news_policy.py`: centralized rights, retention/freshness and policy versions.
- `src/news_store.py`: separate disposable SQLite cache and purge command.
- `src/news_views.py`: company-profile controls and attributed source presentation.

Search defaults to the quoted legal name, Norwegian, last 30 days, newest first,
with no publisher-country filter. English/any-language and approved aliases need
explicit selection. The query is previewed; no fallback broadening occurs.

Identity hints use only returned titles/descriptions, not query context or unseen
article content. Exact contextual organisation numbers get an identifier label;
legal names or approved aliases need independent municipality/domain evidence
for a likely label. Name-only and suffix-stripped names remain possible matches.
Unicode normalisation preserves Norwegian letters. Token boundaries and whole
hostnames prevent substring/domain lookalike matches. Conflicting labelled
identifiers and user-marked shared/group aliases remain ambiguous. Locality inside
the company name is not independent evidence. No fuzzy matching or inferred group
relationships are used. The matcher is a conservative heuristic, not an entity
resolution guarantee: article snippets can mention multiple unrelated parties.

Alias approval is explicit and recorded with the search's company snapshot. The
UI conservatively defaults new aliases to potentially shared/group names; it does
not claim to have verified brand exclusivity across the company register. Search
identity changes invalidate the cache key. There is no permanent alias directory.

Confirm/reject controls record **company association only**, not claim accuracy.
Decisions belong to a particular search/result snapshot and expire with it; a
new search needs renewed confirmation, even for an unchanged article. Possible,
unsupported and rejected results remain inspectable separately. No results means
only that this query returned none, never that a company has no relevant news.
Publisher, source URL, provider-reported dates, retrieval time, cache status and
matching reasons remain visible. Missing/invalid dates stay unknown. Duplicate
URLs are collapsed within a response; different publishers are not assumed to
provide independent corroboration of syndicated stories.

### Provider-specific retention and future memo boundary

News lives in **`data/news_cache/news.sqlite3`**, not the company/financial database.
No migration of business data is required. Four tables store search runs, metadata
snapshots, result/match associations and snapshot-specific review decisions.
Result snapshots contain only normalized article metadata, provenance and hashes.
Failures remain UI errors and do not replace a previous successful search.

The initial GNews policy permits a temporary operational cache: fresh for 24 hours
(6 hours for empty results), retained for at most 7 days. These are application
limits, not an assertion of an explicit seven-day contractual grant. Rights are
checked at each access against current policy as well as the recorded policy
version and expiry. Shortening retention, revoking persistence, removing a
provider, or changing a policy version invalidates/purges prior content and its
review decisions. Freshness expiry does not trigger a network call: the user must
search or refresh explicitly. Unknown providers fail closed.

`brave_transient_v1` reserves a **zero-disk-retention** policy for a future Brave
pilot. The normalized pipeline supports transient results, but no Brave network
adapter is enabled yet. Transient results are returned for the current render
only: not placed in Streamlit caches/session state, saved URLs, review records,
exports, logs or memo evidence. Tests exercise this using a mock provider.
Do not enable persistence simply to make a provider interchangeable; provider
terms determine its capabilities independently of the data interface.

Both initial policies deny durable memo export and external AI reuse.
`require_memo_rights` is a fail-closed gate for later integration; manual company
confirmation does not override it. Future memo integration must recheck current
rights and snapshot expiry at use time, separate source verification from company
association, and treat excerpts as untrusted data rather than model instructions.
Permanent archives or reuse grants require a separately approved policy change.

### Cleanup, account termination and backups

Cleanup runs at application rerenders/startup and every cache access. Expired
content is not returned. While the app is closed, no background process runs:
physical deletion occurs on next access or via the command below. An already
rendered browser page is not remotely erased; rerender to update it.

```powershell
# Expire outdated/revoked news only:
python -m src.news_store
# Before provider account termination, purge all results and reviews:
python -m src.news_store --provider gnews
# Or purge all provider news:
python -m src.news_store --all
```

These commands touch only the disposable news cache, never registry data,
financials or shortlists. The UI also offers provider-cache purge. Deleted news
and decisions are not recoverable through the app. SQLite secure-delete and
non-WAL journaling reduce residual content in the active database, but cannot
erase external copies, OS snapshots or provider logs.

**Exclude the entire `data/news_cache` directory from backups, cloud sync and
support bundles.** Git already ignores it; Git ignore is not a backup control.
The application cannot enforce deletion in a backup you make externally. Remove
such copies as required by the provider agreement. On restoration of a project,
discard the cache rather than treating it as permanent evidence. If disk cleanup
fails, the app reports it instead of silently treating the cache as compliant.

### Verification and remaining pilot

Run `python -m pytest -q`. Offline tests cover API errors, query/plan limits,
deterministic ambiguity, malformed data, deduplication, cache keys, expiry,
revocation, failed refreshes, review decisions, transient zero-write behavior,
memo denial and Streamlit click/rerender behavior. Existing score/UI regressions
remain in the suite. No subscription, live coverage test or Norwegian news quality
claim is implied by passing mocked tests. Before operational acceptance, separately
pilot known articles for roughly 20 varied Norwegian companies and assess both
false associations and missed coverage.

## Disclaimer

This is a screening tool and does not provide investment advice. The registry
and financial scores are separate heuristics. The financial score uses eligible,
locally cached accounting figures.

## AI sourcing memo (Phase 3D)

After generating a frozen evidence package, the profile can explicitly generate an English AI sourcing memo from an allowlisted fact catalogue. Python renders facts, citations, categorical coverage/status implications, and versioned catalogues of deterministically eligible observations and follow-up questions. Under the v4 contract, the model returns one ordered array of 1–6 unique eligible observation IDs and up to five question IDs; it authors no memo prose or values. Python places each observation exactly once in its canonical executive or financial section, preserves relative order within each section, and omits empty optional sections. A deterministic fixed-order selection over the identical catalogues is retained as the evaluation baseline. The memo remains separate from the evidence package, starts as an **Unreviewed AI draft**, and downloads as a ZIP containing exactly `memo.html`, `memo.json`, and the unchanged `evidence.json`. Review or rejection is bound to the generated memo content.

Generation requires `OPENAI_API_KEY` plus explicit `OPENAI_MEMO_MODEL`, `OPENAI_MEMO_INPUT_USD_PER_MILLION`, `OPENAI_MEMO_OUTPUT_USD_PER_MILLION`, `OPENAI_MEMO_PRICING_VERSION`, and `OPENAI_MEMO_PRICING_CHECKED_ON` environment values. The evaluated and accepted Phase 3D configuration is `gpt-6-luna`, following successful v4 live evaluation, human held-out usefulness scoring, and sensitive-case repeats. Its recorded pricing version is `openai-standard-2026-10-04`, checked on `2026-10-04`, at **$0.10 per million input tokens** and **$0.50 per million output tokens**. Configure the explicit environment values to match this accepted configuration. Each click makes one foreground request with SDK retries disabled, tools disabled, and response storage disabled. Provider retention and abuse-monitoring controls remain separate.
