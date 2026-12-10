# Project state

> Historical October 2026 development snapshot. References to uncommitted work
> describe that point in development. The portfolio snapshot includes Phase 3D.
> See the [README](../../README.md) and [evaluation summary](../evaluation.md)
> for the current public description.

Snapshot: 2026-10-03. Repository baseline: `main` at
`fb7340ddbfcbe50294a5c949d4af7e79a470c521` (`feat(evidence): add Phase 3C sourcing package`).

This document summarizes repository evidence, not a new scope approval or release
certification. Sources: [PROJECT_SPEC.md](../../PROJECT_SPEC.md), [README.md](../../README.md),
[REVIEW.md](../../REVIEW.md), Git history/status, current application modules and tests,
and the [reviewer instructions](../../.agents/agents/pe-code-reviewer/agent.md).
The specification is the original product baseline; the README, implementation,
and accepted reviews describe subsequent increments and more specific policies.

## Current project status

The Norwegian PE Deal Screener is a local, single-user Python/Streamlit application
using pandas, requests and SQLite. The registry MVP, financial foundation,
cached financial analysis, peer comparison, separate financial screening score,
informational news discovery, and the deterministic single-company sourcing
evidence package (Phase 3C) are implemented. Phase 3D, an evidence-grounded
LLM sourcing memo, is implemented and successfully evaluated under the final v4
contract in the uncommitted working tree. The accepted Phase 3D model configuration
is `gpt-6-luna`; acceptance criteria 6 and 8 are satisfied. Excel/PDF exports remain
roadmap items.

Search/filtering, company profiles, explicit registry refresh, persistent sourcing
notes/statuses, and CSV exports are available. Financial analysis uses locally
cached official Brreg accounts. News is optional and disabled by default; the
implemented GNews adapter supports explicit metadata searches. There is no
implemented Brave network adapter or live-news quality acceptance recorded.

## Completed phases and milestones

| Phase/increment | Implemented scope | Git evidence |
| --- | --- | --- |
| Initial MVP | CSV ingestion, SQLite and minimal search application | `53514bd` |
| Phase 1 | Screening filters/profiles, registry score and persistent shortlist | `02dcc47`, `425e53e`; review improvements `beebbd2` |
| Phase 2A | Structured Brreg financial client, normalization, cache and explicit refresh | `4636200`; fixes `ae70382`, `acd16e1`; hardening review `9ed1aa6` |
| Phase 2B | Cached financial metrics, growth/trend charts, coverage and enriched shortlist CSV | `a8bee99` |
| Phase 2C | Cached financial peer cohorts, descriptive statistics and per-metric percentiles | `1996cac` |
| Phase 3A | Canonical `financial-v1` screening assessment, separate from registry scoring | `07bd0f4` |
| Phase 3B | Replaceable news contracts, GNews, conservative matching, disposable cache, association review and reuse gates | `e3b1025` |
| Phase 3C | Offline single-company evidence package: read-only snapshot, `company-evidence-v1` JSON with checksum, self-contained `brief.html`, ZIP export | `fb7340d` |

“Implemented” describes checked-in functionality, not guaranteed financial-history
coverage, statistical calibration, live-provider validation or production readiness.

## Latest accepted milestone

`REVIEW.md` as it stood on 2026-09-29 recorded **ACCEPTED** for the Phase 3C
sourcing evidence package against
[plans/phase_3c_evidence_package.md](../../plans/phase_3c_evidence_package.md), with no
defect findings. Its target was uncommitted changes relative to `7a7af30`; those
changes, subsequent review fixes and the review are included in `fb7340d`. The
review is not explicitly a fresh review of that final commit.

The review reports 28 evidence-package tests and 232 passing suite tests, with one
failure (`tests/test_news_views.py::test_ambiguous_results_remain_candidates_and_no_result_claims`)
verified as pre-existing at `7a7af30` and unrelated to Phase 3C. That is historical
verification, not a test run performed for this document. Its two suggestions
(news-view test synchronisation and optional `@page` print margins) remain open.

The earlier Phase 3B review (2026-09-16, **ACCEPTED WITH RECOMMENDATIONS**) left an
optional suggestion to skip a single malformed GNews article instead of rejecting
the batch; it remains unimplemented in `GNewsProvider._normalize`.

## Important policies and constraints

### Local architecture, data and network activity

- Keep the MVP simple and runnable locally; Python 3.11+ is documented. No hosted
  multi-user architecture, automated outreach or deployment is established.
- Import the full registry manually through `src.ingest_brreg`, using schema
  inspection, chunked cleaning and atomic staging. Searches use SQLite, never a
  fresh inventory download. Preserve shortlist entries across inventory refreshes.
- Registry profile refresh and company/shortlist financial refresh are explicit.
  Financial analysis, peer controls and exports do not trigger financial fetching.
  No full-universe financial backfill or automatic historical-year sweep exists.
- Financial data comes from the official structured Regnskapsregister API. No
  PDF extraction, website scraping or alternative financial provider is implemented.
  Historical/consolidated coverage is not guaranteed by available cached data.
- Preserve missing values as unknown/SQL NULL, distinct from reported zero.
  Keep source/provenance and retrieval timestamps; retrieval time is not filing
  time and refreshing old accounts does not make their accounting period current.
- Full filtered CSV exports are capped at 100,000 rows. Registry search uses name
  prefixes, parameterized filters, allow-listed sorting and SQL pagination.
- Credentials stay outside committed files. Do not expose keys in URLs, errors,
  logs or cached news. Real imported data must not be used for experimental tests.

### Financial periods, metrics and peer comparison

- Shared period policy prefers valid periods, newest end date, standalone accounts
  at the same end date, then full-year duration and deterministic start-date ties.
  Full year means 365/366 inclusive days. Keep standalone/consolidated scopes
  separate; do not annualize stubs or mix figures from different records.
- Cache identity is company/start/end/account type. An equal/newer retrieval may
  replace the same identity; older replays cannot. Conflicting versions within a
  response are rejected. This is an observed snapshot cache, not an amendment log.
- Growth requires comparable full years, scope, currency and fiscal year-end.
  YoY cannot skip a missing year; CAGR may use eligible endpoints with gaps that
  are disclosed. Invalid denominators/non-finite values yield unknown.
- No implicit currency scaling or FX conversion. Display scales do not change
  stored/exported amounts. Annual charts exclude stubs/extended periods.
- Peer comparisons use only cached companies, current primary NACE and a selected
  period-end year/scope; exclude the target from statistics. Monetary revenue
  requires matching known currency. Ratios use their own validity rules.
- Percentiles require at least three valid peers for that metric; this is a display
  guard, not representativeness. Disclose cache/shortlist selection bias. Refuse
  cohorts exceeding 5,000 matching candidates or 50,000 history rows rather than
  silently sample. Table pagination does not change the statistical cohort.

### Screening scores

- Registry scoring remains a transparent 0–100 heuristic: status 30, company type
  20, age 20, industry 20, operational signals 10. Active distress caps it at 20.
  The registered employee-count signal is not employer-register membership.
- `financial-v1` is independent: EBIT margin 45%, equity/assets 35%, revenue YoY
  20%, with fixed interpolation anchors in `src/financial_score_policy.py`.
  Provisional caps are 25 for nonpositive equity, 59 for equity/assets strictly
  between 0% and 10%, and 49 for negative EBIT; apply the lowest triggered cap.
- A full financial score requires all three metrics. Two known core metrics give
  an observed subtotal out of 80; missing a core metric leaves components only.
  Never normalize partial coverage to 100 or replace missing values with zero.
- Use a preferred full-year period; valid primary NACE is required and divisions
  64–66 are excluded. Future selected periods withhold assessment. Periods older
  than 730 days are historical; retrieval older than 90 days prompts refresh.
- Canonical changes require a new version and regression examples. Custom policy
  identity cannot masquerade as canonical. No database-wide financial ranking is
  implemented; future default ranking is restricted to full, non-historical
  canonical assessments. Caps remain provisional and uncalibrated.
- News, sentiment and peer percentiles do not affect either score. Scores are
  screening heuristics, not investment advice, valuations or credit ratings.

### News discovery, retention and reuse

- Searches occur only on explicit search/refresh actions. Fresh cache hits avoid
  requests. No automatic pagination, monitoring, scraping, article summaries or
  bulk searching. Default query is quoted legal name, Norwegian, last 30 days,
  newest first; aliases and alternate language choices require explicit selection.
- `company_news_match_v1` uses returned title/excerpt evidence. Labelled company
  identifiers can support identifier matches; legal names/approved aliases need
  independent locality/domain evidence for likely matches. Name-only evidence,
  conflicting identifiers and shared aliases remain ambiguous.
- Confirm/reject records company association, not factual verification. Decisions
  belong to a result snapshot, expire with it and do not transfer to new searches.
  No results does not establish that a company has no relevant news.
- News lives separately in disposable `data/news_cache/news.sqlite3`. Current
  GNews application policy uses 24-hour freshness (6 for empty results) and at
  most 7-day retention; these limits are not a contractual reuse grant.
- Current rights/version/expiry are checked on access; revocation or policy changes
  invalidate/purge content and decisions. Cleanup runs at startup/rerender/access
  or via `python -m src.news_store`; no cleanup daemon runs while the app is closed.
  Disabling the provider alone is not immediate purge or account cancellation.
- Exclude the entire news cache from backups, sync and support bundles; Git ignore
  alone cannot enforce this. Discard restored caches and purge before provider
  account termination. The application cannot erase external copies.
- Reserved `brave_transient_v1` permits no disk/session retention, saved URLs,
  review records or derived evidence. Only mock-provider support is tested.
- Both initial policies deny durable memo export and external AI reuse.
  `require_memo_rights` fails closed; manual association confirmation grants no
  additional rights. Future integration must recheck rights and expiry at use time
  and treat excerpts as untrusted data.

## Current repository state

- Branch: `main`; HEAD before this update: `fb7340d` (Phase 3C), matching
  `origin/main`.
- An existing `.gitignore` addition of `.cptr` is unrelated, remains uncommitted
  and is intentionally left untouched.
- This update records the approved Phase 3D contract alongside this state file in
  a documentation/planning commit. Application code, tests, review, README, Git
  configuration and imported data are unchanged by that commit.
- Local downloads/databases are ignored. The README describes approximately
  1.17 million registry companies, but actual local database contents, freshness,
  integrity, credentials and provider entitlements were not inspected here.
- No new test run or live API request was performed for this snapshot.

## Current review and development workflow

Build bounded increments, keeping product scope and current accepted policies
explicit. The specification says to deliver the smallest working version and
iterate; commit history shows feature increments followed by review/fix work.

The configured independent reviewer at
[.agents/agents/pe-code-reviewer/agent.md](../../.agents/agents/pe-code-reviewer/agent.md)
requires the following when a review is requested:

1. Record the exact target: use an explicitly requested commit/range/diff;
   otherwise all tracked/untracked working-tree changes relative to HEAD, or HEAD
   if the working tree is clean.
2. Read the specification, relevant current documentation, diff and surrounding
   code. Explicit user requirements/current accepted decisions take precedence
   over an outdated baseline; report material conflicts rather than assuming.
3. Check correctness, domain/scoring logic, data integrity, missing values,
   migrations, UI consistency and regressions; distinguish defects from optional
   improvements and avoid unnecessary production-scale complexity.
4. Verify with relevant tests when safe, using fixtures, mocks, temporary databases
   or disposable copies. Do not modify real imported data or make authenticated/
   bulk requests without explicit authorization. Standard suite command is
   `python -m pytest -q`; discovery is limited to `tests/` by `pytest.ini`.
5. Update `REVIEW.md` with target, date, scope, verdict, severity-ranked findings,
   separate suggestions, verification and recently resolved findings. Review alone
   does not authorize source-code edits. Re-read the written review and its diff.

This state-document update is not a new code review and does not replace the
existing verdict. No repository evidence establishes a mandatory PR, CI, merge
approval or deployment process beyond the documented review workflow.

## Phase 3D status and unresolved gates

**Phase 3D: evidence-grounded LLM sourcing memo — v4 implemented and evaluated.**
The authoritative contract is
[plans/phase_3d_llm_sourcing_memo.md](../../plans/phase_3d_llm_sourcing_memo.md)
(originally recorded 2026-10-03; final v4 selection revision 2026-10-06). It produces a short, English-only draft memo from one
frozen Phase 3C package through an allowlisted fact catalogue; Python owns facts,
numbers, citations, categorical coverage/status implications, and canonical
follow-up wording and complete observation instances. The final `memo-response-v4`
contract returns one ordered `observation_ids` array (1–6 unique eligible IDs for a
draft) and `follow_up_question_ids` (0–5 unique eligible IDs), alongside version,
status and bounded abstention metadata. Python assigns each observation exactly
one `canonical_section`, renders it once, preserves relative ranking within each
section, and omits empty optional sections; there are no model-facing section
quotas. The model authors no memo prose or values. The frozen `memo-fixed-order-v2`
policy uses the identical candidates, unified response contract, placement policy
and renderer as the no-model comparison baseline. It is not an investment memo,
valuation or recommendation. Phase 3C exports remain unchanged.

Recorded implementation decisions and completed evaluation:

- The official `openai` Python package may be added as a project dependency for
  the single provider adapter.
- The original frozen split and Luna evaluation records remain immutable diagnostic
  history. Under the revised exposure audit, **01, 06, 10** are observed regressions;
  **13, 15, 16, 17, 18** are the refreshed held-out acceptance set; and development
  remains **02, 03, 04, 05, 07, 08, 09, 11, 12, 14**. No held-out case is a prompt
  example or tuning input.
- The Phase 3D implementation remains uncommitted. Earlier Luna runs and all
  v1/v2/v3 artifacts are preserved as diagnostic history, including the original
  fixture 10 grounding failure and fixture 02 v3 protocol regression. They do not
  count toward final v4 acceptance.
- The authorized v4 live evaluation completed successfully using `gpt-6-luna`:
  10 development cases, 3 observed regressions, and 5 held-out cases produced
  18 valid drafts, with zero failures or abstentions. See
  [the v4 evaluation record](../../evaluation/phase_3d_gpt6_luna_v4.json).
- Human held-out usefulness scoring completed against both the Phase 3C brief and
  v4 fixed-order baseline. Brief / Fixed / Luna scores were **13: 4/4/5,
  15: 4/4/5, 16: 4/4/4, 17: 4/4/5, 18: 4/4/5**. All five Luna outputs scored
  at least 4/5; four scored above both baselines. No material omissions were found,
  question relevance was strong, and expected editing effort was low. Redundancy
  was most noticeable in 16 and 17. See
  [the human evaluation record](../../evaluation/phase_3d_gpt6_luna_v4_human_review.json).
- Two additional passes on sensitive cases **03, 06, 08, 14, 15** completed:
  10/10 valid drafts, zero failures or abstentions, and no material grounding or
  selection issue found. Selections and ordering were identical across all three
  runs for 03, 14 and 15. Secondary selections/order varied for 06 and 08 while
  retaining the operating-loss/distress signal and corresponding question;
  mandatory disclosures remained intact. These repeats satisfied the stated
  stability criteria; exact ordering was not required. See
  [the sensitive-repeat record](../../evaluation/phase_3d_gpt6_luna_v4_sensitive_repeats.json).
- **Acceptance criterion 6 is satisfied:** all 28 final-v4 generations were valid
  drafts with zero material unsupported claims or misleading questions across the
  reviewed original and repeat runs. **Acceptance criterion 8 is satisfied:**
  5/5 held-out Luna outputs met the usefulness threshold, with human-confirmed
  incremental value over both deterministic baselines in 4/5 cases.
- **Accepted Phase 3D model configuration:** `gpt-6-luna`, with unchanged evaluated
  settings and pricing version `openai-standard-2026-10-04`, checked on
  `2026-10-04`: **$0.10 per million input tokens** and **$0.50 per million output
  tokens**. The live record retains exact settings, usage and configuration hashes.

Shortlist Excel/PDF exports remain roadmap items without an assigned phase. CSV
export already exists.

Recorded remaining work and decisions:

- **Operational news acceptance:** README calls for a separate pilot against
  known articles for roughly 20 varied Norwegian companies, measuring false
  associations and missed coverage. No completed pilot is recorded.
- **Provider selection/entitlement:** no paid subscription or long-term provider
  choice is approved. Free/Essential behavior is repository-documented setup,
  not proof of present entitlement or freshly verified external terms. A Brave
  adapter/pilot remains future work.
- **Memo evidence rights:** current policies block news memo export/external AI
  use, and Phase 3D excludes news entirely. Durable archiving/reuse needs a
  separately approved policy change and appropriate rights; company-association
  approval cannot unlock it.
- **Phase 3D review closure:** live evaluation, accepted model/pricing selection,
  human usefulness scoring and sensitive repeats are complete. The 2026-10-06
  [review](../../REVIEW.md) requested only state/README corrections; this update resolves
  those documentation findings without rewriting the review verdict or committing
  the milestone.
- **Financial calibration:** provisional caps/anchors need future calibration;
  the repo records no empirical validation or approved replacement policy.
- **Historical coverage:** no guaranteed multi-year/consolidated coverage or
  alternative sourcing plan is established; analysis remains cache-limited.
- **Optional polish:** skipping individual malformed GNews articles remains a
  review suggestion, not a blocking defect. The previous `connection.getlimit`
  recommendation remains recorded as retained; README requires Python 3.11+.
- **Stale review wording:** the review names an uncommitted pre-commit target.
  This document records that without modifying the historical review or
  claiming a new acceptance decision.
