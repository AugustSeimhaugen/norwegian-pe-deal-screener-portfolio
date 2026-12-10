# Norwegian PE Deal Screener

## Project Goal

Build a portfolio-quality software/data project: a Norwegian private equity sourcing and company analysis tool.

The tool should be a web app that lets users search and screen Norwegian companies using public registry data, starting with Brønnøysundregistrene open data.

It should feel like a lightweight private equity sourcing platform where users can:

- Find companies
- Filter by industry, location, company type, and status
- Open a company profile
- See a basic “PE attractiveness score” based on available data

This is a summer portfolio project for a Data Science for Business student interested in private equity, corporate finance, and data analytics.

Prioritize a clean, working MVP over overengineering.

---

## Important Data Sources

### 1. Brønnøysundregistrene Enhetsregisteret Open Data

Use the full downloadable CSV as the initial base dataset.

Relevant endpoint:

`https://data.brreg.no/enhetsregisteret/api/enheter/lastned/csv`

Requirements:

- Use this to populate the local database.
- Do not download the CSV on every app search.
- Download/import it manually or through a refresh script.

### 2. Brønnøysundregistrene Enhetsregisteret API

Use this for optional company-level refresh when a user opens a specific company profile.

Relevant pattern:

`https://data.brreg.no/enhetsregisteret/api/enheter/{orgnummer}`

### 3. Regnskapsregisteret / Annual Accounts

Add this later if feasible.

For the first MVP, make the architecture ready for financial statements, but do not block the project on this.

---

## Preferred Tech Stack

- Python
- Streamlit for the first frontend
- pandas for data cleaning
- SQLite for MVP database
- SQLAlchemy if useful
- requests for API calls
- plotly or matplotlib for charts if needed
- python-dotenv if environment variables are needed
- pytest for basic tests

Do not start with React, FastAPI, Docker, PostgreSQL, or cloud deployment unless the MVP is already working.

Keep the first version simple and local.

---

## Core MVP Features

### 1. Data Ingestion

Create a script that:

- Downloads or reads the Brreg CSV file
- Cleans column names
- Normalizes organization numbers as strings
- Parses relevant fields
- Stores the data in a local SQLite database
- Adds a metadata table storing `last_imported_at`

### 2. Search Page

Build a Streamlit dashboard where the user can:

- Search by company name
- Search by organization number
- Filter by municipality
- Filter by county if available
- Filter by organization form, for example AS
- Filter by NACE industry code/name if available
- Filter by registration status, bankruptcy, liquidation, etc. if available

Show results in a clean table.

### 3. Company Profile Page

When a user selects a company, show:

- Company name
- Organization number
- Organization form
- Municipality
- County
- Business address if available
- NACE code and industry description
- Registration date if available
- VAT registration if available
- Employer registration if available
- Bankruptcy/liquidation flags if available
- Website if available

Add a button:

**Refresh from Brreg API**

This should:

- Call the company-specific API endpoint
- Update/display the latest available information for that company

### 4. PE Attractiveness Score

Create a transparent scoring model.

Since the first MVP may not have financial statements yet, make the first scoring version based only on available registry data.

Example score components:

- Company type score: AS gets higher score than sole proprietorships/associations
- Status score: active companies score higher; bankrupt/liquidated score very low
- Age score: companies older than 3 years score higher than very new companies
- Industry score: configurable industry attractiveness by NACE code
- Employer/VAT registration score: companies registered as employers/VAT get a small positive signal

Output:

- Total score from 0 to 100
- Breakdown by component
- Short explanation of why the company scored high/low

Make it clear in the UI that this is a simple screening score, not a real investment recommendation.

### 5. Saved Shortlist

Allow the user to:

- Add companies to a shortlist/watchlist
- Store shortlist entries in SQLite
- View a shortlist page with selected companies and scores

### 6. Data Freshness

Show:

`Data last imported: YYYY-MM-DD HH:MM`

Add either:

- A manual **Refresh database from CSV** function
- Or a command-line refresh script

Do not require live updates. Private equity analysis does not need stock-market-style real-time data.

---

## Suggested Project Structure

```text
norwegian-pe-screener/
├── app.py
├── README.md
├── requirements.txt
├── .gitignore
├── data/
│   ├── raw/
│   └── processed/
├── src/
│   ├── __init__.py
│   ├── config.py
│   ├── database.py
│   ├── ingest_brreg.py
│   ├── brreg_api.py
│   ├── scoring.py
│   ├── filters.py
│   └── utils.py
├── pages/
│   ├── 1_Search.py
│   ├── 2_Company_Profile.py
│   ├── 3_Shortlist.py
│   └── 4_About.py
└── tests/
    ├── test_scoring.py
    └── test_cleaning.py
```

---

## Implementation Approach

Start by inspecting the CSV schema.

Do not assume exact column names.

Write code that prints or logs the available columns, then map them into a cleaner internal schema.

Internal company schema should include as many of these as are available:

- `org_number`
- `name`
- `org_form_code`
- `org_form_description`
- `municipality`
- `municipality_number`
- `county`
- `county_number`
- `nace_code`
- `nace_description`
- `registered_date`
- `is_vat_registered`
- `is_employer`
- `is_bankrupt`
- `is_under_liquidation`
- `is_under_forced_liquidation`
- `website`
- `postal_address`
- `business_address`
- `raw_json` or `raw_data` if useful

---

## Database Tables

### 1. `companies`

Fields:

- `org_number` primary key
- `name`
- `org_form_code`
- `org_form_description`
- `municipality`
- `county`
- `nace_code`
- `nace_description`
- `registered_date`
- `is_vat_registered`
- `is_employer`
- `is_bankrupt`
- `is_under_liquidation`
- `website`
- `last_updated_at`

### 2. `shortlist`

Fields:

- `id` primary key
- `org_number`
- `notes`
- `created_at`

### 3. `metadata`

Fields:

- `key`
- `value`

### 4. Optional later: `financials`

Fields:

- `org_number`
- `year`
- `revenue`
- `operating_profit`
- `net_income`
- `equity`
- `total_assets`
- `debt`
- `employees`
- `source`
- `imported_at`

---

## Scoring Model

Create a function:

```python
def calculate_pe_score(company: dict) -> dict:
    ...
```

Return:

```python
{
    "total_score": 72,
    "components": {
        "company_type": 20,
        "status": 25,
        "age": 15,
        "industry": 8,
        "operational_signals": 4
    },
    "explanation": [
        "Active AS company",
        "Older than 3 years",
        "Registered for VAT",
        "No bankruptcy or liquidation flags"
    ]
}
```

### Initial Scoring Weights

- Status: 30 points
- Company type: 20 points
- Age: 20 points
- Industry attractiveness: 20 points
- Operational signals: 10 points

### Example Logic

- If bankrupt or liquidation flag is true, cap score at 20.
- AS gets 20/20 for company type.
- ASA gets 15/20.
- ENK gets 5/20.
- Other forms get 8–12 depending on type.
- Active normal status gets full status score.
- Age:
  - `<1 year`: 5
  - `1–3 years`: 10
  - `3–10 years`: 18
  - `>10 years`: 20
- Industry attractiveness:
  - Configurable dictionary by NACE prefix.
  - For unknown industries, give neutral score.
- Operational:
  - VAT registered adds points.
  - Employer registered adds points.
  - Website adds points if available.

---

## UI Requirements

- Use Streamlit.
- Sidebar filters.
- Main result table.
- Company profile should be readable and not overloaded.
- Use clear labels and explanations.

Add disclaimers:

- “This is a screening tool, not investment advice.”
- “Scores are heuristic and based on public registry data.”

---

## README Requirements

Write a strong README for GitHub that explains:

- What the project does
- Why it is relevant to private equity sourcing
- Data sources
- Tech stack
- How to run locally
- Current limitations
- Future roadmap

The README should include the roadmap below.

### Phase 1

- Brreg company database
- Search/filter dashboard
- Company profile page
- Registry-based PE score
- Shortlist

### Phase 2

- Financial statements from Regnskapsregisteret
- Revenue/profitability/debt metrics
- Peer comparison
- Company trend charts

### Phase 3

- AI-generated investment memo
- News/search integration
- Export shortlist to Excel/PDF
- More advanced scoring model

---

## Quality Requirements

- Write clean, beginner-friendly code.
- Add comments where useful, but not excessive comments.
- Avoid giant functions.
- Use functions for cleaning, database writes, scoring, and API calls.
- Handle missing data gracefully.
- Do not crash if columns are missing.
- Add basic tests for the scoring function.
- Keep everything runnable locally.

---

## First Task

1. Create the project structure.
2. Create `requirements.txt`.
3. Create a first version of the Brreg CSV ingestion script.
4. Create the SQLite database schema.
5. Create a minimal Streamlit app with:
   - Title
   - Data last imported
   - Search input
   - Basic company table
6. Then stop and summarize what was built and how to run it.

---

## Important

Do not try to build every phase at once.

Build the smallest working version first, then iterate.
