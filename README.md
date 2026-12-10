# Norwegian PE Deal Screener

A local research tool for early-stage private equity sourcing in Norway. It turns public company and accounting records into a searchable shortlist, makes the basis of each screening score inspectable, and packages the evidence behind a draft sourcing memo.

## What it does

- Screen Norwegian companies by industry, geography, legal form and registry signals. Save a shortlist and export it as CSV.
- Inspect cached financial trends, compare available peers, and see separate registry and financial screening scores with their inputs and limitations.
- Export a company’s frozen evidence as an HTML brief and canonical JSON. Optionally ask an LLM to prioritise observations and questions for a reviewable sourcing memo with source references.

![Streamlit company screener with filters, registry scores and three synthetic companies](docs/images/screener.png)

*Actual app running on synthetic data. The company profile can [generate and download the evidence package locally](docs/images/evidence.png) with AI generation disabled.*

[View the rendered AI sourcing memo](docs/images/memo-replay.png) from an offline replay of GPT-6 Luna v4 held-out case 17. The app validated the recorded IDs against the original synthetic evidence and rendered the draft without a new API call.

## Architecture

```mermaid
flowchart LR
    A["Brreg registry CSV and APIs"] --> B["Python ingestion and refresh"]
    B --> C["Local SQLite registry and financial cache"]
    C --> D["Python metrics, scoring and evidence snapshot"]
    D --> E["Deterministic HTML brief and evidence JSON"]
    D --> F["Python selects eligible candidates"]
    F -->|Explicit request| G["LLM ranks observation and question IDs"]
    G --> H["Python validates IDs and renders cited draft"]
    F --> H
    N["Optional GNews search"] --> M["Separate news cache and profile view"]
```

The model returns IDs from a bounded catalogue. Python owns eligibility, wording, figures, citations, caveats and the finished document. The app validates the selection against the frozen evidence and shows the result as an unreviewed draft. News stays in a separate informational view.

## AI evaluation

The recorded GPT-6 Luna v4 run produced 18 valid drafts across 10 development cases, three observed regressions and five held-out synthetic cases. All five held-out drafts scored at least 4/5 in human review, and four scored higher than both the evidence brief and a fixed-order memo with the same candidate catalogue as the AI memo. Ten additional sensitive-case runs assessed repeatability. The sample is small and synthetic, and the records do not establish blinded or independent scoring. [Methodology, artifacts and limitations](docs/evaluation.md)

## Run locally

From the repository root, use Python 3.11 or newer. The commands below use the virtual environment directly.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

On macOS or Linux, use `python3` to create the environment and `.venv/bin/python` for the remaining commands. Tests use fixtures and mocks. They require no API keys or full registry import.

For real registry data, download and import the full public inventory, then start the app. The import can take time and creates a local database.

```powershell
.\.venv\Scripts\python.exe -m src.ingest_brreg --download
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Basic screening and evidence export work without API keys. Financial refresh uses Brreg. Optional integrations require separate configuration for [news](docs/technical-guide.md#provider-setup-optional-no-subscription-purchased) and [AI memo generation](docs/technical-guide.md#ai-sourcing-memo-phase-3d).

## Repository guide

| Area | Start here |
| --- | --- |
| UI, import and data access | [app.py](app.py), [ingestion](src/ingest_brreg.py), [SQLite](src/database.py) |
| Screening and analysis | [Registry scoring](src/scoring.py), [financial scoring](src/financial_scoring.py), [peer methodology](docs/technical-guide.md#phase-2c-cached-financial-peer-comparison) |
| Evidence and AI workflow | [Evidence package](src/evidence_package.py), [model input](src/memo_projection.py), [response validation](src/memo_validation.py), [memo assembly](src/memo_service.py) |
| Tests and design records | [Tests](tests/), [technical guide](docs/technical-guide.md), [design plans](plans/), [historical review](REVIEW.md) |

## Scope and provenance

This is an independent, local, single-user portfolio project. Financial and peer coverage depends on cached records. The scores are screening heuristics, and memo drafts require human review before use in diligence. News coverage and company associations are incomplete, and news does not affect the scores or memo.

AI coding assistants were used during development for implementation, tests, documentation and review. The versioned rules, test fixtures and evaluation records document the engineering decisions and validation.

The application code is available for portfolio review under default copyright. Brønnøysundregistrene makes registry and structured accounting data available under NLOD 2.0. The included test and demo examples use synthetic data. [Code and third-party data terms](docs/technical-guide.md#code-and-third-party-data-terms)
