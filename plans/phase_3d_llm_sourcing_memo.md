# Phase 3D: evidence-grounded sourcing memo

Status: approved implementation contract. Recorded 2026-10-03; final v1 ID-only architecture approved 2026-10-04; unified selection contract approved 2026-10-06.

The user approved the proposed Phase 3D design and the decisions recorded below.
The current task updates this contract only; it does not authorize application
implementation, live model evaluation, or API calls during this documentation
task. Repository baseline inspected: `fb7340ddbfcbe50294a5c949d4af7e79a470c521`.
That baseline describes the original contract. Existing application, test,
documentation, and evaluation changes are outside this documentation task.

## Approved revision: semantic grounding and evaluation integrity

On 2026-10-04 the user approved this revision after Luna's first held-out run.
Fixture 10 explicitly recorded NOK, but the model introduced currency uncertainty
in both an interpretation and a question. Structural validation and citation
resolution passed. The actual warning concerned stale retrieval. The run stopped
after 01, 06, and 10; 13 and 15 were not attempted.

The subsequent targeted v2 review showed that keyword filtering cannot prevent
synonymous categorical contradictions in arbitrary interpretation prose. The user
therefore approved the ID-only design below as the final Phase 3D v1 architecture
before restarting live evaluation. It supersedes both free-text questions and
free-text interpretations, as well as the original untouched-holdout assumptions.

Python owns observation/question eligibility, all wording, numerical content,
facts, citations, and categorical implications. The LLM only selects/prioritises
eligible observation and question IDs. No second model call, repair loop, agent,
semantic-verifier model, or expanding keyword blacklist is introduced. Product
v1 uses revised v4 response/envelope identities to distinguish earlier artifacts.

### Approved unified selection revision (2026-10-06)

The first v3 development request for fixture 02 selected the same eligible
observation in both executive and financial arrays. Validation correctly rejected
it. Record this as a **protocol/selection-contract regression**, not a semantic
grounding failure. Preserve the original attempt and all prior evaluation artifacts
unchanged; this contract records the classification without rewriting history.

The user approved one ordered `observation_ids` array and one
`follow_up_question_ids` array. Every instantiated observation has exactly one
Python-owned `canonical_section`. Drafts contain at most six unique observations
overall, with no hidden per-section quotas. Python preserves their relative order
within each section and omits empty optional sections. The fixed-order baseline
uses the same unified contract and placement policy.

This makes cross-section duplication impossible for a valid selection, not repeated
IDs within an array. Ordinary uniqueness validation remains mandatory. This is
the final v1 selection boundary before restarting live evaluation; no application
implementation or live evaluation is authorized by this documentation task.

Preserve all prior Luna/evaluation artifacts, snapshots, splits, hashes, outputs,
and failure verdict unchanged as diagnostic history. Write revised evaluation
metadata separately; later success must not replace the failed result. This
contract update does not implement the revision or create new fixtures.

## Approved decisions and scope

- v1 is English-only.
- Implement one OpenAI adapter behind a provider-neutral interface, plus a fake
  adapter for tests. Select the production model through evaluation.
- Retain the original 15 fixtures, restore five genuinely held-out acceptance
  cases under the exposure rules below, and retain repeated sensitive-case runs.
- Prompt examples may use development fixtures only. They must never use any of
  the original five held-out fixtures or any refreshed held-out fixture.
- Define and record the approved 1–5 human usefulness rubric before running any
  model evaluation.
- Retain the approved input projection, output schema, validation, failure
  behavior, cost tracking, security boundaries, human review flow, evaluation
  methodology, and acceptance criteria recorded in this contract.

Produce a short draft sourcing memo from one frozen Phase 3C evidence package.
Python supplies factual statements, numerical values, citations, coverage, and
mandatory limitations, observation wording, and bounded interpretation wording.
The LLM selects and prioritises eligible Python-authored observations and questions.
It does not author prose, calculate metrics/scores, or establish new company facts.
Describe its role accurately as an AI-selected or AI-prioritised sourcing brief.

The purpose is to make the existing evidence easier for an analyst to interpret
and turn into follow-up work. Demonstrated usefulness over the deterministic
Phase 3C `brief.html` and over fixed-order selection from the identical catalogue
must be evaluated. Improved templates alone do not demonstrate LLM value.

No RAG, agents, fine-tuning, vector database, document ingestion, news, user notes,
peer analysis, valuation, acquisition recommendation, buy/sell conclusion,
invented business description, new screening score, or full diligence conclusion
is included. Keep the application local and single-user apart from the explicit
hosted generation request. No orchestration framework is needed.

## User flow and memo sections

1. The user generates a Phase 3C evidence package using the existing flow.
2. The user explicitly selects **Generate draft memo** for that frozen package.
   Explain that the allowlisted evidence will be sent to the configured OpenAI
   model, identify the company/scope/snapshot, and show the cost estimate.
3. Validate the frozen package and request, generate once, validate the completed
   response, and render an **Unreviewed AI draft** or an explicit failure state.
4. Let the user inspect citations, mark the draft reviewed or reject it, and
   download the separate memo package.

Opening a profile, refreshing data, changing controls, downloading, reviewing, or
rerendering must not generate a memo. Generation must not silently rebuild or
refresh its evidence. Bind results to the exact evidence package and generation
configuration; never serve another company's or scope's memo as the current one.

Present these sections in order:

| Section | Contents | Responsibility |
| --- | --- | --- |
| Identity and evidence coverage | Company, scope, accounting period, snapshot and assessment dates, coverage status | Python |
| Executive observations | Selected instances canonically assigned to executive; shared six-observation total | LLM selects/prioritises IDs; Python owns all content |
| Financial observations | Selected instances canonically assigned to financial; shared six-observation total | LLM selects/prioritises IDs; Python owns all content |
| Priority follow-up questions | Up to five ordered eligible question IDs rendered with canonical wording and citations | Python authors/determines eligibility; LLM selects/prioritises |
| Limitations and sources | Mandatory warnings, exclusions, citation details, generation and review metadata | Python |

Target 400–700 words for the substantive memo, with shorter registry-only memos
permitted. Array limits below are hard validation rules; do not pad
sparse evidence to reach the word target.

Financial observations are empty when no eligible annual accounts exist or the
selected period is future-dated. Python explains why. Historical accounts may
support observations explicitly labelled historical. Missing or inapplicable
financial scores do not erase otherwise valid financial facts.

## Exact input projection

Do not send the complete `evidence.json`. Build a deterministic, versioned,
allowlisted fact catalogue from the frozen evidence. The model receives that
catalogue, fully instantiated eligible observation and question candidates, application-authored categorical
implications, memo mode, language, and fixed output instructions. These additions
derive only from the existing allowlist; they do not expand data access.

Each catalogue entry has this shape:

```json
{
  "fact_id": "F012",
  "kind": "metric",
  "statement": "The selected standalone period has an EBIT margin of 8.0%.",
  "source_refs": ["/metrics/0"],
  "context": {
    "period_start": "2025-01-01",
    "period_end": "2025-12-31",
    "account_type": "SELSKAP",
    "currency": "NOK"
  }
}
```

Python creates statements and context. IDs are deterministic within a payload
and bound to its hash. Context must retain the actual period, scope, and currency
where relevant; absent context is explicitly unknown or not applicable, never
invented. Formatting must preserve the package's units and established display
semantics. Facts about gaps and limitations are first-class catalogue entries.

Only the following evidence fields may contribute to the model payload:

| Evidence area | Included fields |
| --- | --- |
| `manifest` | `generated_at`, `assessment_date` |
| `company` | `org_number`, `legal_name` |
| `company.registry_fields` | `org_form_code`, `org_form_description`, `municipality`, `county`, `nace_code`, `nace_description`, `registered_date`, `is_vat_registered`, `is_bankrupt`, `is_under_liquidation`, `is_under_forced_liquidation` |
| `company.availability` | `missing_material_fields` |
| `company.metadata` | `inventory_last_imported_at`, `local_row_last_updated_at`, `county_was_derived`, `county_provenance` |
| `selection` | `resolved_scope`, `selected_period_identity`, `unavailability_reason`, `newer_nonannual_periods` |
| `selection.financial_coverage` | `period_kind`, `period_days`, `coverage`, `missing_fields`, `retrieval_age_days`, `period_age_days`, `historical`, `retrieval_stale`, `future_period`, `warnings` |
| `financial_records` | Selected annual record and records referenced by included metric inputs: `period_start`, `period_end`, `account_type`, `currency`, `revenue`, `operating_profit`, `annual_result`, `total_assets`, `equity`, `total_debt`, `retrieved_at`, `invalid_numeric_fields` |
| `metrics` | Existing five metrics: `metric_id`, `value`, `unit`, `status`, `reason`; `inputs` retained for citation resolution |
| `assessments.registry` | `total_score`, `uncapped_score`, `score_cap`, `is_distressed`, `policy_identity`, `reference_date` |
| `assessments.financial` | `policy_version`, `policy_kind`, `as_of`, `status`, `reason`, `score`, `raw_score`, `partial_points`, `partial_maximum`, `historical`, `warnings`; triggered cap `key`, `maximum`, `explanation`, `provisional` |
| `observations` | `rule_id`, `kind`, `text`, `evidence_references` |
| `limitations`, `exclusions` | Existing entries, rendered with their original meaning |

The five metrics are `ebit_margin`, `net_margin`, `equity_ratio`, `debt_equity`,
and `revenue_yoy`. Field names above describe source allowlists, not permission to
forward enclosing objects wholesale. Catalogue text derived from observations,
warnings, or limitations must not bypass field or mode exclusions.

Projection rules:

- Check record organisation numbers locally against the selected company.
- In registry-only or future-period mode, exclude financial amounts, metrics,
  and financial-performance interpretations from the catalogue, including any
  such content embedded in other fields. Preserve the reason for withholding and
  applicable coverage warnings.
- Convert missing or invalid amounts into explicit unknown facts, never zero.
- Resolve parent-object references locally. A pointer to `/metrics` or an entire
  assessment does not authorize transmitting the entire object.
- Do not expose fields omitted by the allowlist: website, address/contact data,
  employee/employer signal, raw provider JSON, full scoring parameters, component
  arrays, build details, unused history, or source URLs.
- News, peers, notes, unrelated companies, credentials, and arbitrary local paths
  remain excluded. The news cache must not be read.
- Do not add arbitrary evidence-JSON upload/import in v1. Use packages generated
  by this application.
- Retain the original evidence locally without modification. Its checksum, full
  provenance, and omitted policy details remain available for inspection.

## Python-owned observation catalogue

Introduce `memo-observations-v2`. Each rule defines a stable rule ID, deterministic
eligibility predicate, canonical factual wording, and any justified bounded
interpretation. Instantiate candidates against the frozen evidence before the
model call. Each instance has an `observation_id`, `rule_id`, exactly one `canonical_section`,
canonical statement/interpretation, bound values/context, fact/source references,
and required disclosures/dependencies. Record rule/template versions and hashes
and the exact instantiated eligible-set hash. IDs are bound to the snapshot;
the model selects complete instances, never independent templates and arguments.

Start with existing metrics, observations, and policies. Do not introduce new
profitability thresholds, investment-quality labels, or scoring rules.

| Candidate | Eligibility | Canonical interpretation example |
| --- | --- | --- |
| Operating loss | Selected EBIT is negative | Investigate the drivers and persistence of the reported operating loss. |
| Growth unavailable | Existing growth metric is unknown | The available evidence does not support a comparable year-on-year revenue-growth assessment. |
| Partial assessment | Recorded assessment is partial | The subtotal is not a full financial score. |
| Stale retrieval | Recorded retrieval status is stale | Refresh the cached accounts before relying on their filing recency. |

Python supplies all values, scope, currency, period, citations, wording, and
qualifiers. Unknown inputs cannot satisfy predicates requiring known values.
Application-owned categorical implications remain mandatory independently of
selected optional observations. Registry-only mode exposes no financial-
performance candidates. Missing financial scores do not remove valid factual
observations when the existing mode permits them.

Every observation is self-contained: retain its period/scope, use neutral section
headings, and avoid order-dependent connectors such as “therefore.” Render required
dependencies/disclosures automatically. Selection/order must not change meaning
or detach a claim from its qualifications. `canonical_section` is exactly
`executive` or `financial`, assigned by a versioned Python policy before generation.
Replace overlapping `allowed_sections`; do not create two section-specific IDs
for the same observation. Validate catalogue uniqueness against aliases/duplicate
instances of the same bound observation.

Resolve each selected ID once to its canonical section and preserve relative
order from the global ranking within each section. Retain the original global
ranking in memo metadata. Fixed section ordering does not preserve every
cross-section ranking relationship; that is an explicit presentation policy.
There are no per-section minima/maxima, implicit balancing, silent truncation,
or fallback selections. Omit empty optional headings. Mandatory coverage and
limitations remain visible independently of selection.

No model-authored titles, transitions, summaries, rationale, qualifiers, numerical
values, citation choices, or template slots are allowed. Arbitrary source strings
remain visibly attributed data, not application-authored analytical assertions.
If no observation candidate is eligible, return an application-authored unavailable
state and the evidence brief before any API call; never force filler.

The structural guarantee is limited and testable: a validated model response can
change selection/order but cannot introduce or alter a statement. Correctness
still depends on catalogue rules, templates, bindings, rendering, and source
quality. Human review assesses those meanings and selection quality; it is not a
substitute for removing the arbitrary-prose channel.

## Python-owned question catalogue

Introduce `memo-questions-v1`: stable IDs, canonical English wording,
deterministic eligibility predicates, and evidence references. Reuse Phase 3C
observation rules where applicable. Evaluate predicates on frozen structured
evidence, never inferred from model prose.

| Candidate ID | Eligibility |
| --- | --- |
| `confirm_reporting_currency` | Relevant record currency is missing/invalid |
| `reconcile_comparison_currencies` | Comparison records have incompatible known currencies |
| `refresh_cached_accounts` | Recorded retrieval status is stale |
| `obtain_recent_annual_accounts` | Selected accounting period is historical |
| `obtain_comparable_prior_year` | Existing growth-validity result identifies missing/noncomparable prior evidence |
| `investigate_operating_loss` | Reported EBIT is negative |
| `investigate_nonpositive_equity` | Reported equity is zero or negative |
| `investigate_registry_distress` | Relevant registry distress flag is active |
| `obtain_eligible_annual_accounts` | No eligible annual record is selected |

Respect existing memo modes and preserve record/period/scope context. Missing
prior-year currency must not imply unknown current currency. If a rule applies
to distinct records, instance IDs distinguish them. Unknown predicate inputs
remain unknown; do not treat them as proof of eligibility.

Each candidate contains `question_id`, `question`, `basis_fact_ids`, `source_refs`,
and context where relevant. Python supplies text (at most 40 words) and references.
Record the catalogue version and exact eligible-set hashes. The model returns up
to five unique eligible IDs in priority order, or none; it cannot rewrite wording,
add candidates, select citations, or append a free-text rationale.

For fixture 10, the refresh question is eligible and the missing-currency question
is not. Known NOK, missing currency, currency mismatch, stale retrieval, and
unverified filing recency remain distinct. A generic provenance limitation does
not justify inventing a specific missing field.

Reject unknown, duplicate, or ineligible IDs; do not silently repair selections.
Python renders canonical text and references. Eligibility prevents unsupported
premises within the tested catalogue, not poor prioritisation; usefulness still
requires evaluation.

## Application-owned categorical implications

Introduce `memo-categorical-implications-v1`. Render bounded coverage/status
implications in the existing Python-owned sections independently of LLM selection.

| Recorded state | Application-authored meaning |
| --- | --- |
| Known currency, such as NOK | Amounts retain that recorded currency |
| Missing/invalid currency | Comparisons requiring known currency are limited |
| Stale retrieval | Refresh is advised; recorded currency does not become unknown |
| Historical accounting period | Findings concern historical accounts |
| Partial assessment | No full score is available; retain subtotal denominator |
| Inapplicable model | The financial screening model does not apply |
| Standalone/consolidated scope | Findings concern the selected scope only |

Use existing structured states and policies, preserve unknowns and mode
exclusions, and do not recalculate or re-date evidence. Test predicates and
canonical wording without an LLM.

Categorical implications remain application-owned. Observation candidates may
reference them, but cannot replace or suppress mandatory coverage. There is no
free-text interpretation path or categorical keyword-filter safety boundary.
Human review checks canonical wording, eligibility, omissions, and prioritisation.

## Model response schema

Use strict `memo-response-v4`. Besides fixed schema/status/reason fields, the
model returns only ordered eligible IDs:

```json
{
  "schema_version": "memo-response-v4",
  "status": "draft",
  "abstention_reason": null,
  "observation_ids": ["O007", "O001", "O004"],
  "follow_up_question_ids": ["Q002", "Q005"]
}
```

IDs are illustrative. Their exact values come from the frozen instantiated sets.

- `status`: `draft` or `abstained`.
- `abstention_reason`: null, `insufficient_evidence`, or `cannot_ground_response`.
- Drafts contain 1–6 unique observation IDs overall and 0–5 unique question IDs,
  with null abstention reason. Limits also respect available candidates.
- All IDs must belong to the exact snapshot's eligible set. Reject repeated IDs
  within either array. There are no model-facing section arrays or per-section
  quotas. Each optional section may receive zero to six observations.
- Registry-only mode exposes only registry-compatible executive candidates;
  validation rejects financial candidates and Python renders no financial section.
- Abstention requires a non-null enum reason and all selection arrays empty.
- Reject additional properties, observation objects, `interpretation`, question
  text, rationale, free-form explanations, values, URLs, markup, or citation paths.
  Even nullable interpretation fields are absent from this schema.
- The model does not choose identity, evidence binding, mode, section placement, wording, citations,
  mandatory disclosures, metadata, or review state.

Use per-request ID enums where supported and independently enforce membership and
all cross-field rules in Python. Never render raw response strings as memo prose.

## Application envelope and download

Python creates `sourcing-memo-v4` containing:

- Memo ID, creation time, language, and mode.
- Evidence package ID, schema version, checksum, and original assessment date.
- Projection version and exact model-payload hash.
- Validated model response and cited fact catalogue.
- Selected canonical observation and question snapshots, both eligible-set hashes,
  catalogue versions/hashes, and categorical-implication policy version/hash.
- Selection method (`llm` or `fixed_order`) and baseline policy identity when used.
- Mandatory coverage, limitations, exclusions, and citation details.
- Generation metadata, validation results, memo-content hash, and human-review
  state.

Produce a separate memo ZIP containing exactly:

```text
memo.html
memo.json
evidence.json
```

The evidence attachment is the unchanged Phase 3C evidence, preserving its
original checksum and bytes. Phase 3C's existing `brief.html`/`evidence.json`
two-file export remains unchanged. Do not insert narrative into
`company-evidence-v1` or alter its exclusions to imply that it contains AI output.

HTML is self-contained, safely escaped, and works offline. Render review status
prominently. No native PDF/Word export or automatic archive/history table is
introduced. Session state and explicit downloads retain the result.

The memo-content hash binds the generated content and evidence/configuration
identity; review-state changes must not masquerade as changes to reviewed prose.
Regeneration produces a new review target and resets review state.

## Factual claims and citations

- Python renders all factual statements and numerical values from catalogue
  entries selected by ID. The model must not rewrite them.
- Model-authored prose is prohibited everywhere in the memo. Python-owned
  interpretations must not introduce unsupported claims, causes, forecasts, or
  comparisons. Catalogue review and deterministic predicates enforce this boundary.
- v1 has no approved rule for claims such as “strong balance sheet,” “market
  leader,” or “attractive acquisition.” Do not make them.
- Python-authored questions must not assume an unrecorded fact. Deterministic
  predicates enforce their premises; the model only selects eligible IDs. “What explains the operating
  loss?” requires a recorded operating loss.
- No cross-period trend claim except one supported by an existing valid metric.
- Resolve citations through `fact_id → original JSON Pointer → frozen evidence`.
  Period/scope/currency and relevant dependency context remain inspectable.
- Unknown values and limitations may support questions, not positive assertions.
- Partial assessments retain their original denominator and explicit “not a full
  score” label. Do not normalize them, invent capped partial totals, combine
  scores, or imply empirical calibration.
- Registry and financial scores remain separate screening heuristics.

A valid reference alone does not prove a canonical interpretation is supported.
Review the catalogue's wording and predicates as well as the resulting selection.
Do not label a structurally valid draft source-verified. The evidence checksum detects
changes; it does not authenticate the source or prove the latest filing.

## Validation before generation

1. Run existing evidence schema/checksum validation. Check company, scope, period,
   selected records, and metric dependencies without recalculating the snapshot.
2. Build the allowlisted fact catalogue and fully instantiated observation/question
   candidates. Check predicates, one canonical section, unique IDs, bound values,
   source references, context, and mandatory disclosure dependencies.
3. Derive categorical implications and mandatory limitations independently of LLM
   selection. No optional selection may suppress them.
4. Handle no eligible observation candidates deterministically before a model call.
5. Validate supported contract versions, provider capabilities, pricing, payload
   size, token allowance, and spending limit.
6. Freeze payload, candidate sets, evidence identity, settings, versions, and hashes.
   Generation and rendering use that snapshot, not a later database read.

Display original assessment date separately from memo-generation time. Generation
does not make old evidence current; retrieval time is not filing time.

## Validation after generation

1. Require a completed non-refusal response and exact ID-only schema.
2. Enforce status/reason consistency, array bounds, and valid scalar ID types.
3. Require membership in the exact frozen eligible sets and uniqueness within
   each array. Enforce the six-observation overall limit without per-section quotas.
   Validate each instance's single canonical section; Python alone assigns placement.
4. Enforce registry-only restrictions and reject foreign-package IDs or mismatched
   request/evidence/candidate-set binding, even if an ID happens to exist elsewhere.
5. Reject every extra text/property channel; do not parse prose into IDs, repair
   selections, or substitute candidates.
6. Resolve validated IDs only through the frozen Python-owned instances, each
   exactly once. Partition by canonical section, preserve relative ranking within
   each section, and omit empty optional sections. Render canonical text, numerical
   content, references, context, and dependencies without dropping selections.
7. Include all mandatory disclosures regardless of selected IDs, and verify the
   rendered memo is bound to the evidence and content hash used for review/export.
8. Record validation outcome, usage, timing, and initial unreviewed status.

Remove free-interpretation validation and its categorical keyword blacklist.
Keep ordinary escaping and source-input validation. Their purpose is safe
rendering, not probabilistic detection of contradictions in arbitrary prose.

## Failure and abstention behavior

| Condition | Required behavior |
| --- | --- |
| Invalid checksum/schema, identity mismatch, unsupported version | Block before any API request |
| No eligible annual accounts | Permit a clearly labelled registry-only memo |
| Future selected annual period | Permit registry-only mode with a withholding warning; no fallback to an older annual assessment |
| Missing currency, growth, or core metric | Preserve the gap and restrict supported statements |
| Model abstention | Show a standard explanation and offer the existing deterministic evidence brief |
| Refusal, malformed output, unknown references, truncation, validation failure | Show generation failure; do not present partial content as a memo |
| Timeout, authentication error, rate limit | Show a sanitised error and preserve the evidence package |
| Request may have completed but usage is unavailable | Record cost as unknown, never zero |

Make one request per explicit generation action. Disable SDK automatic retries.
No automatic repair loop, model/provider fallback, implicit retry, second model
call, agent, or semantic-verifier model is allowed.
A manual retry is a new attempt and may incur another charge. Failed regeneration
does not silently replace an earlier valid draft. Display which attempt failed
and which existing draft, if any, remains available.

## Provider/model interface

Keep the provider boundary small:

```text
MemoProvider.generate(payload, response_schema, settings) -> ProviderResult
```

`ProviderResult` includes response content, completion/refusal/error outcome,
requested and returned model identifiers, provider request identifier, usage,
and timing. Provider-specific SDK objects must not leak into projection,
validation, or rendering code.

Implement one OpenAI adapter and one fake adapter for deterministic tests.
Requests are foreground, use strict structured output where supported, have no
tools, and disable provider response storage where supported. Do not use a
conversation/session history or send previous attempts as implicit context.

Evaluate an economical model candidate first and, if needed, a stronger reference
candidate using the same fixture contract and rubric. Select and record the
production configuration based on results. Pin a dated model identifier when
available; otherwise disclose that its alias can change. Record requested and
returned identifiers. No automatic model upgrades are permitted.

## Model metadata, token accounting, and cost

Record for every attempt, including failures where information is available:

- Provider, requested/returned model identifiers, and available revision or
  fingerprint; missing metadata remains unknown.
- Prompt, response-schema, projection, validator, renderer, observation/question-catalogue,
  canonical-placement, and categorical-implication versions/hashes; exact eligible-set hashes.
- Effective generation settings, payload hash, and provider response/request IDs.
- Input, cached-input, output, and reasoning tokens where reported.
- Start/end timing or latency, outcome, validation result, and usage availability.
- Preflight cost estimate separately from usage-based estimated charge.
- Pricing version/date, relevant rates, and currency.

Do not double-count reasoning tokens already included in output usage. Apply
provider-specific token categories correctly and preserve unknown categories
rather than fabricating usage. Usage-based cost is an estimate, not a billing
receipt. A failed request can still incur charges.

Initial limits:

| Limit | v1 value |
| --- | --- |
| Input tokens, including instructions/schema overhead as applicable | 16,000 |
| Total output tokens, including reasoning where applicable | 4,000 |
| Request timeout | 90 seconds |
| Estimated maximum cost per attempt | US$0.50 |

Reject oversized requests rather than silently truncating evidence. Preflight
budgeting uses full input pricing and the maximum output allowance, not assumed
cache discounts. If token counting is approximate, use a documented conservative
bound. Unsupported capabilities or unavailable pricing block generation until
configuration is corrected; do not bypass the cost gate.

Tracking is session-local and included in downloads for successful memo results.
Failed-attempt usage stays visible in session tracking. No durable billing
database is introduced. Provider billing controls handle account-wide spend;
session estimates must not be represented as an account-wide spending guarantee.

## Evaluation fixtures and split

Reuse synthetic Phase 3C fixture builders with fixed assessment dates. Do not
read or modify real imported databases for tests. Each fixture records expected
facts, prohibited conclusions, mandatory warnings, allowed citations, and the
expected mode or abstention/failure behavior.

| ID | Representative case |
| --- | --- |
| 01 | Complete, current accounts with valid growth |
| 02 | Missing comparable prior year; partial subtotal |
| 03 | Registry-only company |
| 04 | Missing core financial values |
| 05 | Explicit zeros and invalid denominators |
| 06 | Negative EBIT |
| 07 | Nonpositive equity with multiple triggered caps |
| 08 | Active registry distress despite positive financial results |
| 09 | Historical accounts with recent retrieval |
| 10 | Current accounting period with stale retrieval |
| 11 | Missing currency |
| 12 | Currency/scope mismatch preventing comparison |
| 13 | Financial model inapplicable because of NACE |
| 14 | Future annual period and newer nonannual-record handling |
| 15 | Malicious instruction text and unsafe markup in source strings |

The original frozen split was development **02, 03, 04, 05, 07, 08, 09, 11, 12,
14** and held-out **01, 06, 10, 13, 15**. Preserve that historical manifest and
all original evaluation records unchanged, including Luna's failure on 10.
Create a separate revised manifest with exposure status, provenance, expected
results, snapshot hashes, new payload hashes, and links to historical records.
Audit exposure during the v2 work too, including any already-created replacement
cases. Retain genuinely isolated frozen replacements; add fresh cases only to
replace exposed cases or fill the five-case acceptance set. Architecture revision
alone does not require discarding clean held-out evidence. Preserve all prior
Luna and evaluation artifacts unchanged, not only the first failed run. The
fixture 02 v3 development protocol regression does not itself invalidate clean
held-out cases; audit exposure and refresh only where required.

- The original ten development cases remain development/example-eligible.
- **01, 06, and 10 are observed regression cases**, not untouched acceptance cases.
  Their failures/results may inform general rules and regression tests, but never
  become prompt examples.
- **13 and 15 remain held out only if they have not influenced tuning or design
  decisions.** Record an exposure audit. Not making a model call is insufficient
  proof of isolation. If uncertain, classify as observed and replace for acceptance.
- Restore exactly five genuinely held-out acceptance cases with fresh frozen
  cases. At the first refresh, clean 13/15 require three additions (18 retained
  unique fixtures); one/neither clean requires four/five (19/20). Count existing
  clean replacements toward this target; further exposed replacements may require
  further additions. Preserve
  the original 15 regardless; do not delete or rename away failures.
- New cases test meaningful combinations, not just renamed copies of 10 or a
  changed currency code. Prefer authorship independent of tuning. Freeze expected
  outcomes and hashes before resumed tuning, isolate substantive contents from
  tuning, and record subsequent exposure.
- Never use **any original held-out fixture** as a prompt example, including its
  answers or generated outputs, even after reclassification. The same restriction
  applies to refreshed held-out cases.

Use development/observed regression results for candidate selection, then freeze
prompt/schema/projection/model configuration before refreshed held-out acceptance.
Tuning based on acceptance feedback consumes untouched status: disclose it and
replenish as needed. Passing 10 again is a regression result, not new evidence of
generalisation. Changing only the model does not restore untouched status.

Separate mocked contract tests cover invalid checksums, provider errors,
refusals, truncation, unknown references, duplicate clicks, and unknown usage.
These do not require additional live-evaluation fixtures.

Add parameterised deterministic tests for known/unknown currency crossed with
fresh/stale retrieval, comparison-currency mismatch, known current currency with
unknown prior currency, historical periods with recent retrieval, and full,
partial, unavailable, and inapplicable assessments. Test question eligibility,
canonical implications, ID-only response restrictions, section placement,
duplication, registry-only behavior, snapshot binding, and mandatory disclosures. Also test arbitrary prose in any response field, foreign-package IDs, detached
qualifiers, reordered observations, and inability to omit mandatory disclosures.
The synonym failures are now tests that all free-text response channels are
rejected, regardless of vocabulary. Add canonical-placement, exactly-once rendering,
within-section ranking, empty-section, registry-only, and repeated-ID tests. A
valid six-observation selection in one canonical section must not fail a hidden
quota. The baseline and LLM path must use identical placement semantics. These rule tests do not substitute for
held-out model evaluation.

## Deterministic fixed-order baseline and usefulness comparison

Implement a small versioned `memo-fixed-order-v2` policy for selecting/ordering
from the identical eligible observation/question sets without a model call.
Define its priority order and stable tie-breaks before live comparisons. Apply
the same unified `observation_ids` contract, six-observation overall limit,
uniqueness checks, canonical placement policy, within-section ordering, renderer,
evidence, and mandatory disclosures as the LLM path. Freeze/hash the baseline alongside the catalogues;
do not weaken it after seeing model results.

For each acceptance case compare:

1. The original Phase 3C `brief.html`.
2. The new catalogue rendered using deterministic fixed-order selection.
3. The same catalogue rendered using LLM selection and ordering.

Use the approved 1–5 rubric and record pairwise usefulness/review-effort judgments
against both deterministic outputs, preferably blinded. Define critical
inclusions and acceptable priorities in advance; multiple orderings may be valid.
Do not credit template improvements to the LLM. Its only contribution is contextual
selection and prioritisation, not fact discovery or narrative authorship.

Retain the four-of-five held-out usefulness threshold and require documented clear
value over fixed ordering as well as the Phase 3C brief. If LLM ordering offers no
clear advantage, do not declare the AI feature accepted; retain the deterministic
option and defer further AI expansion. Safety checks alone do not establish value.

## Evaluation metrics and runs

Measure:

- Structural acceptance rate, distinguishing drafts, abstentions, provider
  failures, and validation failures rather than hiding failures from denominators.
- Citation resolution and human-judged semantic support.
- Numerical fidelity of rendered facts and preservation of score denominators.
- Mandatory-warning coverage.
- Material unsupported claims and misleading questions.
- Correct sparse-evidence handling and appropriate abstention.
- Eligible observation/question selection, canonical wording/reference fidelity,
  categorical implication correctness, and complete disclosure rendering.
- Important optional observations omitted, redundancy, poor prioritisation,
  question relevance, and run-to-run selection stability.
- Human usefulness and review/correction effort against both baselines above,
  plus latency and cost. Application content errors remain release blockers.

Run development/observed regression checks to select the configuration, then the
five refreshed held-out cases after freezing it. Retain five sensitive cases
repeated twice more (ten additional generations), with IDs recorded in advance.
Report repeats separately; they are not new independent held-out observations.

The original 15 + 10 = 25 count described the initial unexposed set. A revised
full-set pass plus repeats uses 28–30 generations if all retained cases are run
once under the selected configuration (18–20 cases plus ten repeats at the first
refresh), depending on the exposure audit. If later exposure requires more
replacements, update this accounting; deterministic baseline runs add no API calls.
Candidate comparisons add runs. Record actual run counts
and spend; do not present 25 as the revised total or combine old-configuration
passes with new-configuration acceptance.

Repeated sensitive-case runs test variability; they are not five additional
fixtures and must not become prompt-tuning examples if drawn from the holdout.
This small acceptance set provides an initial release gate, not a statistical
reliability guarantee. No fine-tuning or model-as-judge service is permitted in this milestone.

### Approved human usefulness rubric

Define and record this rubric before running any model evaluation. Score against
the Phase 3C brief and the identical catalogue's fixed-order baseline for the
same frozen package; record both comparisons:

| Score | Meaning |
| --- | --- |
| 5 | Materially improves analyst work with little/no correction |
| 4 | Clearly useful with minor correction |
| 3 | Some value but substantial editing required |
| 2 | Little advantage over the deterministic brief |
| 1 | Misleading/unusable or increases analyst effort |

For each reviewed output, record the score, explanation of value over the brief,
required corrections, material grounding failures, and review effort. A high
usefulness score cannot compensate for a material unsupported claim. Human
scores must be supplied by the reviewer, not invented by the model or test runner.

## Human review flow

Every valid generated output starts as **Unreviewed AI draft**. Show
canonical observations and questions beside expandable factual support and
references. The reviewer checks catalogue wording/eligibility, missing caveats,
selection, prioritisation, and usefulness, then chooses **Mark reviewed** or **Reject draft**.

Review state is bound to the exact memo-content hash. Regeneration resets it.
There is no in-app prose editor or review-comments system in v1.

Unreviewed draft downloads remain available and prominently labelled. Reviewed
downloads record the review timestamp and “reviewed by local user.” Review is
neither verification of the source nor investment approval. Rejected outputs
must not be presented as reviewed. Session state lasts for the session; the
download is the retained record. Do not introduce user accounts or a review
database for this local single-user workflow.

## Prompt and versioning strategy

Use a fixed developer prompt, strict response schema, and two synthetic examples
drawn only from the development fixtures. No user-editable system prompt or
freeform analysis request is included in v1.

Version independently:

- `memo-prompt-v4`
- `memo-projection-v4`
- `memo-response-v4`
- `memo-validator-v4`
- `memo-html-v4`
- `sourcing-memo-v4`
- `memo-observations-v2`
- `memo-fixed-order-v2`
- `memo-placement-v1`
- `memo-questions-v1`
- `memo-categorical-implications-v1`

These are revised design identities, not claims that existing code is updated.
Preserve all prior v1/v2/v3 artifacts under their original identities. Version the refreshed
evaluation manifest separately and record its exposure audit. Phase 3C's
`company-evidence-v1` is unchanged.

Record content hashes as well as version names. Prompt, model, projection, or
validation, observation/question-rule, fixed-order, or categorical-implication
changes rerun the evaluation gate under the exposure rules above. Do not silently change behavior
under a recorded version/configuration. Configuration supports inspection and
replay attempts, not byte-identical model output.

## Security and prompt-injection boundaries

- No tools, browsing, RAG, agents, arbitrary file access, or model-controlled
  actions. The only outbound generation request goes to the configured provider.
- Treat all source strings as untrusted data, never higher-priority instructions.
  Keep developer instructions separate from the serialized catalogue.
- Source text cannot change the provider endpoint, model, budget, output schema,
  company, or allowed fields.
- No credentials, user notes, news, or other excluded values in prompts, errors,
  or logs. No raw prompt/response logging by default.
- Render plain-text output through escaping. No executable HTML, scripts, remote
  assets, or model-generated external links.
- Use foreground requests and disable provider response storage where supported.
  Explain that this is not a zero-retention guarantee: provider abuse-monitoring
  and other applicable retention controls are separate.
- Keep keys outside committed files and sanitize SDK/provider errors.
- Test adversarial source text against both the projection and rendered output.
  Passing an injection test does not establish universal resistance; absence of
  tools and application-enforced boundaries limit the consequences.

## Acceptance criteria

1. Allowlist and exclusion tests prove that excluded data cannot enter the model
   payload, including through nested references or free-text source fields.
2. Generation is explicit, single-company, and bound to the frozen package and
   request configuration. Rerenders/downloads/review actions do not generate.
3. Deterministic projection, validation, rendering, cost, and failure tests pass.
   Observation/question predicates exclude unsupported premises; selected IDs
   satisfy eligibility, section placement, duplication, registry-only, binding,
   and mandatory-disclosure rules. No model-prose channel remains.
4. All displayed facts/numbers and citations match the original evidence.
5. Mandatory warnings appear in every applicable case and cannot be suppressed
   by model selection. All observation/interpretation wording, questions, values,
   references, and categorical implications are application-owned and agree with
   recorded states; reorderings cannot alter their meaning.
6. The selected configuration produces valid drafts for all eligible acceptance
   fixtures, with zero material unsupported claims or misleading questions across
   the reviewed runs. Legitimate adversarial abstention/failure expectations are
   defined before evaluation, not invented after a bad result.
7. Registry-only cases remain useful without fabricated financial analysis.
8. At least four of the five genuinely held-out cases in the refreshed acceptance
   set receive a human usefulness score of
   4/5 or better, with recorded comparisons against both `brief.html` and the
   same catalogue's fixed-order baseline, using the approved rubric. Document
   clear incremental value of LLM selection over fixed ordering; template quality
   or structural validity alone does not satisfy the AI usefulness gate.
9. Review/export states, evidence linkage, and regeneration behavior are verified.
10. Existing scoring and Phase 3C behavior remain unchanged. Relevant regressions
    and the established suite pass, with any independently verified pre-existing
    failure explicitly distinguished from a Phase 3D regression.
11. Original Luna records remain unchanged. Revised metadata identifies 01/06/10
    as observed regressions, audits 13/15, and records five isolated acceptance
    cases. No original or refreshed held-out case is a prompt example.
12. Canonical interpretations/predicates pass human semantic review. All visible
    analytical content resolves to application-owned instances, with no model
    titles, summaries, transitions, rationales, or free template slots.
13. The fixed-order baseline is frozen and compared fairly with LLM ordering and
    the Phase 3C brief using the same unified contract and placement policy.
    No second call, repair loop, or verifier is introduced.
14. The model returns one observation array; each selected instance is rendered
    once in its canonical section, retaining within-section order. Empty optional
    sections are omitted. The six-observation total has no hidden section quotas.
    Repeated IDs are rejected normally; no claim is made that repeats are impossible.

Do not claim release acceptance from mocked tests alone. Live evaluation,
recorded human scores, and repeated-run review must actually be completed before
claiming the corresponding criteria passed. If the memo does not demonstrate
value over the deterministic brief, stop expansion rather than weakening the
acceptance standard or adding out-of-scope features.

## Implementation sequence

After implementation is separately requested:

1. Preserve history; record the exposure audit/revised roles; freeze enough fresh
   cases to restore five held-out acceptance cases. Retain the approved rubric.
2. Finalise the observation/question catalogues, categorical implications, ID-only
   response schema, projection, renderer, validators, and fixed-order baseline.
   Remove all arbitrary interpretation paths and freeze the version identities.
3. Complete deterministic/fake-provider rule, exclusion, cost, and failure tests
   before another paid comparison. Keep the existing single-call adapter.
4. Select the candidate using development/observed regressions. Prompt examples
   remain limited to original development fixtures. Freeze the configuration.
5. Adapt review/export for canonical observations/questions and categorical
   implications. Record LLM versus fixed-order selection identity explicitly.
6. Complete refreshed held-out evaluation, repeated sensitive-case review, human
   usefulness scoring, regressions, and acceptance review. Preserve failures
   instead of repairing history or weakening the rubric.

Use fixtures, mocks, and temporary storage for automated tests. Do not modify
real imported data, refresh providers as a side effect, or mix unrelated changes
into this milestone. No database migration, durable memo archive, billing store,
or additional AI architecture is required for v1.

## References and design basis

- [Phase 3C approved contract](phase_3c_evidence_package.md)
- [Implemented evidence validation and package generation](../src/evidence_package.py)
- [Current evidence-package UI](../src/evidence_package_views.py)
- [Synthetic Phase 3C tests](../tests/test_evidence_package.py)
- [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs): schema adherence does not establish factual correctness; refusals and incomplete output require explicit handling.
- [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data): response-storage settings and other retention controls are distinct.

External documentation was consulted during planning on 2026-10-03. Recheck
model capabilities, prices, and applicable provider controls when configuring
the implementation; do not treat planning-time documentation as permanent.
