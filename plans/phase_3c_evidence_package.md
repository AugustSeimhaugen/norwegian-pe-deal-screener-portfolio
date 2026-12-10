# Phase 3C: single-company sourcing evidence package

Status: approved implementation contract. Recorded 2026-09-28.

The user approved the v1 scope and the implementation refinements in this
contract. This document authorizes the design; the current task writes this plan
only and does not implement application code. Repository baseline inspected:
`7a7af302865bff450649c9b46b325459eb3be09a`, following Phase 3B at `e3b1025`.
Existing unrelated working-tree changes are outside this contract.

## Purpose and scope

Serve an individual sourcing analyst deciding whether one company merits closer
review or outreach. Produce a first-pass sourcing brief that takes a few minutes
to read, with traceable registry facts, cached financial observations, separate
screening assessments, evidence gaps, and deterministic follow-up questions.

The package is not a full diligence report, valuation, credit rating, or investment
recommendation. Generation is explicit, local, and single-company. It makes no
network requests and does not refresh any evidence.

## User flow and output

On a company profile, show the selected account scope and annual period before an
explicit **Generate evidence package** action. Use the existing financial-score
scope preference and annual-selection rules, with an explicit scope choice where
available. Capture and report the actual selection used at generation; if it has
changed since preview, show the updated selection with the generated download.

Return one ZIP containing exactly:

```text
company-<org-number>-<generation-time>/
  brief.html
  evidence.json
```

Use a filesystem-safe UTC timestamp in the name. HTML is self-contained,
print-friendly, and readable offline, with embedded CSS, escaped source text,
no scripts, no remote assets, and no externally loaded fonts. Ordinary source
links may be clickable; permit only safe HTTP(S) links. JSON is a mandatory,
canonical machine-readable evidence attachment, not an optional export.

Generate both files from the same frozen evidence object. No automatic archive,
package-history table, database migration, or background process is introduced.
The downloaded ZIP is the retained snapshot. Native PDF, Word, Excel, and batch
exports are deferred. Browser printing is a convenience, not a supported PDF
export contract. A generated download must remain bound to its company, scope,
and snapshot; rerendering must not silently rebuild its evidence.

## Exact brief contents

Present the following sections in order:

1. **Identity and context:** legal name, organisation number, legal form,
   municipality/county, primary NACE code and description, website, registration
   date, and selected standalone/consolidated scope.
2. **Evidence coverage:** generation time, assessment date, available registry
   import/update metadata, selected accounting period, financial retrieval time,
   accounting-period age, and material missing fields.
3. **Registry screening:** existing score, five components, uncapped total,
   distress cap where applicable, explanations, and supporting status and
   operational signals. Label the registered employee-count signal accurately;
   it is not proof of employer-register membership.
4. **Financial snapshot:** revenue, EBIT, net income, assets, equity, reported
   total debt; EBIT margin, net margin, equity ratio, debt/equity, and revenue
   YoY. Attach period, scope, currency where relevant, and validity explanations.
5. **Financial screening:** existing canonical applicability, coverage, component
   contributions, raw/final total or observed subtotal, triggered caps, policy
   version, parameters, and fingerprint. Registry and financial scores stay separate.
6. **Recent annual comparison:** up to three most recent preferred full-year
   records in the selected scope, displaying revenue, EBIT, and net income.
   Preserve actual year labels and gaps. Include the preceding comparable year
   needed for current YoY when available. No charts or CAGR in v1.
7. **Follow-up questions:** bounded, deterministic questions triggered by evidence
   gaps or existing signals, including missing comparable prior year, stale
   accounting period, missing currency, distress flags, negative EBIT, and
   nonpositive equity. Each observation/question has a rule ID and evidence links.
8. **Sources and limitations:** source references, available retrieval/import
   timestamps, calculation definitions, package identity, explicit exclusions,
   and a short screening-tool disclaimer.

Disclose a newer nonannual record and its period when present; do not substitute
its figures into the annual assessment. A company with registry identity but no
eligible accounts still receives a useful registry-only brief with explanations.

## Evidence schema

Use a versioned JSON contract, initially `company-evidence-v1`. Its top-level
objects are:

| Object | Contents |
| --- | --- |
| `manifest` | Schema version, package ID, UTC generation timestamp, assessment date, application revision/build identifier and reproducibility status, calculation/presentation versions, checksum algorithm and value. |
| `company` | Organisation number, captured registry fields used by the brief/scorer, availability information, source references, and supported import/update metadata. |
| `selection` | Requested/resolved account scope, selected period identity, annual-selection policy identity, and exclusion/unavailability reasons. |
| `financial_records` | Records used in displayed history and calculations: organisation number, start/end dates, account type, currency, relevant reported amounts, source record ID if available, source reference, and retrieval timestamp. |
| `metrics` | Metric ID, numeric result or null, unit, status/reason, formula identity/version, and exact input references. |
| `assessments` | Separate registry and financial results, input references, component calculations, coverage, caps, explanations, full policy parameters, and identities/fingerprints. |
| `observations` | Deterministic factual statements and follow-up questions, with rule IDs and evidence references. |
| `limitations` | Structured coverage, freshness, provenance, and reproducibility limitations. |
| `exclusions` | Explicit absence of peers, news, user notes, AI narrative, valuation, and diligence conclusions. |

Use stable IDs for records and JSON Pointer references for dependencies. Example:

```json
{
  "metric_id": "ebit_margin",
  "value": 0.08,
  "unit": "ratio",
  "status": "available",
  "reason": null,
  "formula_version": "package-metrics-v1",
  "inputs": [
    "/financial_records/fy2025/operating_profit",
    "/financial_records/fy2025/revenue"
  ]
}
```

Package formula/selection identifiers describe reuse of existing calculations;
they must not rename or imply a change to canonical financial scoring policy.
Use existing domain field names in captured records, such as `annual_result` for
net income. Amounts remain in reported currency units; ratios remain fractions.
Display rounding/scaling affects HTML only. Unknown numeric values are JSON
`null` with a reason. Reject NaN and Infinity. Preserve original input types where
needed to reproduce current scorer behavior rather than silently cleaning inputs
into different values.

Capture the records actually needed by the brief and calculations, plus compact
period-selection evidence for excluded or alternative records sufficient to
explain and reproduce selection. Do not export raw provider JSON or unrelated
companies. Selection evidence includes period identities, relevant ordering fields,
and exclusion reasons; it need not duplicate unused financial amounts.

## Snapshot and reproducibility model

1. Open one dedicated read-only SQLite connection and begin an explicit read
   transaction before reading company, metadata, and financial rows.
2. Capture a consistent snapshot of the required rows. Do not compose existing
   getters that initialize the database or open separate connections.
3. Freeze the assessment date in UTC, requested/resolved scope, policy parameters,
   algorithm identities, and application build/revision information.
4. Close the read transaction after capture; calculate and render from the frozen
   in-memory inputs, without further database reads.
5. Produce canonical JSON, its checksum, HTML, and the ZIP from that same object.

Retain actual inputs, not just pointers into the mutable cache. The existing
financial cache can overwrite an observation sharing the same period identity.
Later refreshes must not affect an already generated package.

The package supports inspection of inputs/formulas/results and recalculation with
the recorded application revision and policy parameters. It is not a standalone
execution environment or an official filing archive. A checksum checks integrity;
it does not authenticate a source or prove that accounts were the latest filing.
Byte-identical ZIP files across generation times are not required.

Record unavailable build identity or relevant uncommitted implementation changes
as an explicit limitation. Do not claim exact code reproducibility from a commit
hash alone when the running implementation differs from it. Do not include source
code, local paths, or arbitrary Git diffs in the package. Missing Git metadata must
not prevent an otherwise valid brief.

## Canonical serialization and checksum definition

Use one explicit, versioned serialization profile for the Python application:
`python-json-v1`, implemented as UTF-8 encoding of
`json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
allow_nan=False)`, without a BOM or trailing newline. Object keys must be strings.
Arrays have deterministic domain order; serialize dates/timestamps as ISO strings.
This is the application's canonical profile, not a claim of RFC 8785 conformance.
External verifiers must reproduce this profile; arbitrary JSON reserialization is
not guaranteed to preserve number encodings.

`manifest` records the serialization profile and
`checksum: {"algorithm": "sha256", "value": "<lowercase hex>"}`.
To compute or verify the digest:

1. Copy the complete evidence object and remove only `manifest.checksum`.
2. Serialize that object with `python-json-v1`.
3. Compute SHA-256 over those exact UTF-8 bytes.
4. Store the digest in `manifest.checksum.value` and serialize the complete object
   using the same profile as `evidence.json`.

All other fields, including package ID and generation timestamp, are covered.
The package ID is an independent generated identifier, not a self-referential hash.
The checksum covers structured evidence, not HTML or ZIP bytes. Display the same
package ID and evidence checksum in HTML to link the two files. HTML/JSON agreement
is enforced by shared rendering inputs and tests, not by claiming HTML is signed.

## Missing, incomplete, and inapplicable data

- Preserve zero separately from unknown. Show unknown values with concise reasons.
- Never fill a gap using another period/scope, substitute zero, implicitly rescale
  currency, or perform FX conversion.
- Reuse existing metric denominator and comparability rules. Unknown currency
  prevents monetary comparisons/growth requiring known currency, while valid
  within-period ratios can remain available. Do not visually imply comparable
  monetary trends across currencies.
- Reuse existing full-year, annual-selection, applicability, and freshness policies.
- All three financial metrics are required for a full score. Known core metrics
  without growth yield an observed subtotal out of 80; missing a core metric yields
  components only. Never normalize partial coverage to 100.
- Preserve current cap semantics, showing triggered caps and applying them only
  where the existing assessment applies them. Do not invent capped partial totals.
- No eligible full-year record means no annual assessment. Identify available
  nonannual periods without annualizing them.
- Future selected periods withhold assessment under existing policy. Do not silently
  fall back to an older year to obtain a score.
- Missing/invalid primary NACE and excluded financial-sector divisions preserve
  existing unavailable/not-applicable results. Factual financial presentation may
  still be available; it must not imply model applicability.
- Distinguish accounting-period age from retrieval age. Refreshing old accounts
  does not make their period current. Unknown timestamps remain unknown.
- Label the summary “Evidence coverage,” not a confidence percentage.

## Implementation refinements confirmed by repository inspection

### Registry evidence wrapper

`calculate_registry_score` accepts an assessment date and industry mapping but
returns no complete policy snapshot. Add an evidence wrapper around the existing
scorer that records captured inputs, reference date, actual industry mapping,
legal-form points/defaults, component maxima, age/operational rule identities,
distress cap, results, and policy fingerprint. Preserve current score behavior.
Capture rule parameters as well as implementation identity; do not infer a
canonical registry policy version that does not currently exist.

### Financial evidence reuse

`assess_financials` already exposes policy parameters/fingerprint, assessment date,
components, coverage, caps, freshness, and current/prior evidence. Reuse it and
existing metric functions rather than creating another scoring implementation.
Its early returns can omit period/evidence details for unavailable or inapplicable
assessments, so package snapshot/selection capture must be independent of the
assessment object's evidence list. Preserve these statuses accurately.

### Dedicated read-only capture

Existing `get_company` and `get_financials` initialize the database and use
separate connections. A dedicated reader must use `connect(read_only=True)` and
one explicit transaction, select only needed columns, and never call initialization
or migration paths. Missing/incompatible storage produces an actionable error,
not a write or automatic repair during generation.

### Honest registry provenance

Stored registry rows expose `last_updated_at`, and metadata can expose the inventory
import time; there is no field-level provenance history. Partial profile refreshes
can retain older imported fields. Report timestamps using their supported meanings,
not as evidence that every field was freshly verified. Identify derived county
information as derived from municipality codes where applicable. Never invent a
field-specific retrieval time, filing time, or source revision. Disclose provenance
limits in both outputs.

## Exclusions

No peer comparisons, cohort snapshots, percentiles, news metadata/content/URLs,
news association decisions, AI-generated narrative, sentiment, valuation, investment
recommendation, or full diligence conclusions. The news cache is never read.
No user shortlist notes/contact information, raw source JSON, credentials, arbitrary
local file paths, unrelated company data, automated outreach, or external processing.
No changes to scoring policy, data refresh behavior, or the underlying business-data
schema. State visibly that peers and news are not included.

## Acceptance criteria

1. Explicit single-company generation produces the specified ZIP, showing actual
   scope/period and a useful registry-only brief when accounts are unavailable.
2. Capture is consistent across registry, metadata, and financial reads in one
   read-only transaction; generation makes zero network calls and database writes.
3. Every analytical value and generated observation traces to captured inputs and
   calculation/rule identities. Selection decisions are inspectable and reproducible.
4. Scores and metrics match existing functions for identical inputs, scope, and
   assessment date; canonical policies remain unchanged.
5. Registry wrapper captures actual rules and inputs; financial policy evidence is
   reused. Provenance claims never exceed stored metadata.
6. Later cache updates and UI rerenders cannot silently change an existing generated
   package; company/scope changes cannot serve a mismatched download.
7. Tests cover absent accounts, missing core values/currency/prior year, explicit
   zeros, invalid denominators/nonfinite values, scope/currency mismatches,
   stale/future periods, nonannual records, distress/caps, and sector applicability.
8. HTML and JSON agree on values, scope, dates, coverage, and limitations; partial
   assessments are never displayed as full scores.
9. Canonical JSON validates against the versioned schema. Checksum verification
   succeeds, excludes only its defined field, and detects evidence tampering.
10. HTML works offline and safely renders untrusted text and URLs. Files contain
    no excluded data, credentials, executable source content, or remote assets.
11. Tests use fixtures/mocks/temporary databases, including a snapshot consistency
    test and generation-path checks for no network or writes. Do not touch real
    imported data. Run relevant regressions and the established full suite before
    implementation acceptance.
12. The hypothetical example below reproduces its stated metrics and score results.

## Worked hypothetical example

All facts are invented; use a synthetic fixture organisation number, never a real
company's data. Company: **Fjord Verksted AS**, Bergen, NACE `33.120`, registered
more than ten years before the assessment date of 2026-09-28. All three distress
flags are confirmed false; VAT and registered employee-count signals are true and
a website is present. Its NACE code has no configured attractiveness-prefix match.

Standalone FY2025 runs 2025-01-01 through 2025-12-31, retrieved 2026-09-20. No
comparable FY2024 record is cached. All six core financial figures are available.

| Item | Value |
| --- | ---: |
| Revenue | NOK 50,000,000 |
| EBIT | NOK 4,000,000 |
| Net income | NOK 2,500,000 |
| Assets | NOK 40,000,000 |
| Equity | NOK 12,000,000 |
| Reported total debt | NOK 28,000,000 |
| EBIT margin | 8.0% |
| Net margin | 5.0% |
| Equity/assets | 30.0% |
| Debt/equity | 2.33x displayed; full calculated precision retained |
| Revenue YoY | Unknown: comparable prior year unavailable |

Registry score: **90/100** = status 30 + company type 20 + age 20 + neutral
industry 10 + operational signals 10. No distress cap applies.

Under `financial-v1`, 8% EBIT margin maps to component score 65 and contributes
29.25/45; 30% equity/assets maps to 75 and contributes 26.25/35. Growth is unknown.
The result is **55.5 of 80 available points**, no full score out of 100, and no
triggered financial caps. Neither period nor retrieval age crosses existing
freshness thresholds at the assessment date.

Deterministic observation: “FY2025 accounts report an 8.0% EBIT margin and a 30.0%
equity ratio. Revenue growth cannot be assessed because comparable FY2024 accounts
are not cached. The financial assessment contains a subtotal of 55.5 out of 80
available points.”

Follow-up question: “Obtain comparable FY2024 standalone accounts to assess
revenue growth.” Attach references to the current record and missing-prior-year
selection reason. State that peer comparisons and news are excluded. Make no
claim about recurring revenue, customer concentration, management quality,
acquisition suitability, or valuation.
