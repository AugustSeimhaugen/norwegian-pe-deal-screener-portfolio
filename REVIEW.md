# Code Review

This is a historical review of the October 2026 development checkout. Its
verdict and test results apply to the target below. See the [portfolio README](README.md)
and [evaluation summary](docs/evaluation.md) for the current descriptions.

- **Reviewed target:** Uncommitted changes relative to HEAD `a14ac65780d6b67bcfa91e01f603c46797a76081`, including tracked modifications (`.gitignore`, `PROJECT_STATE.md`, `README.md`, `plans/phase_3d_llm_sourcing_memo.md`, `requirements.txt`, `src/evidence_package_views.py`) and untracked files (`src/memo_*.py`, `tests/test_memo.py`, `tests/memo_evaluation_cases.py`, `evaluation/phase_3d_gpt6_luna_*.json`, `tests/fixtures/memo_evaluation_manifest_v*.json`, and `tests/fixtures/memo_evaluation_v*/*`).
- **Review date:** 2026-10-06
- **Scope:** Final independent review of Phase 3D evidence-grounded sourcing memo implementation and evaluation evidence against `plans/phase_3d_llm_sourcing_memo.md`.
- **Verdict:** CHANGES REQUIRED

## Review Status

The Phase 3D implementation delivers a portfolio-quality, structurally grounded AI sourcing memo architecture that thoroughly solves the semantic hallucination risk identified during earlier iterations. The core software implementation, evaluation artifacts, and gate metrics satisfy the technical requirements set out in `plans/phase_3d_llm_sourcing_memo.md`:

1. **v4 ID-Only Architecture & Elimination of Model-Authored Prose:**
   - The provider response schema (`memo-response-v4`) strictly restricts the model to: `schema_version`, `status` (`draft` or `abstained`), `abstention_reason` (null or enum), `observation_ids` (1–6 unique IDs), and `follow_up_question_ids` (0–5 unique IDs).
   - The model has no channel to author titles, summaries, interpretations, values, rationales, citations, or free text.
   - All rendered observation statements, interpretations, question texts, and cited facts are 100% Python-owned and instantiated from allowlisted evidence before the provider call. Model-authored unsupported prose is structurally impossible.

2. **Package-Bound IDs, Catalogue Eligibility & Canonical Placement:**
   - Candidate observation and question IDs are deterministically salted with the frozen evidence package checksum (`seed = {"binding": checksum, ...}`). Cross-package ID spoofing or replay is impossible.
   - Response validation strictly enforces catalogue eligibility, array boundaries, uniqueness, and mode constraints.
   - Canonical placement (`memo-placement-v1`) maps every rule to exactly one section (`executive` or `financial`). The model returns a single flat priority ranking (`observation_ids`); Python partitions observations into sections, preserves their relative ordering within each section, and omits empty optional sections. The model cannot bypass placement or fail hidden section quotas.

3. **Mandatory Disclosures & Independence from Selection:**
   - Mandatory disclosures (registry signals, coverage caveats, assessment denominators, score caps, and gaps) are identified during projection and rendered into HTML unconditionally, completely independent of the model's selected IDs.

4. **Deterministic Fixed-Order Baseline:**
   - The frozen `memo-fixed-order-v2` policy operates over the identical eligible candidate sets, unified ID schema, canonical placement policy, and HTML renderer without calling a provider.
   - It provides a true, reproducible comparison baseline that isolates whether the LLM's prioritisation adds genuine analytical value over fixed heuristic ordering.

5. **Evaluation Records & Human Rubric Verification:**
   - Evaluation records under candidate model `gpt-6-luna` are complete and verified across development (10 cases), observed regressions (01, 06, 10), and refreshed held-out acceptance cases (13, 15, 16, 17, 18).
   - Human held-out usefulness scoring on the approved 1–5 rubric recorded 5/5 cases at score 4 or higher (4 cases at 5/5, 1 case at 4/5), satisfying Criterion 8. In 4 of 5 cases, LLM selection demonstrated clear incremental value over both `brief.html` and the fixed-order baseline by contextualizing priority questions and observations to the company's specific risk profile.
   - Zero material unsupported claims or misleading questions were observed across all 18 evaluated cases and 10 repeat runs (Criterion 6 satisfied).

6. **Sensitive-Case Repeats & Stability:**
   - Sensitive-case repeats across fixtures 03, 06, 08, 14, and 15 (10 additional completed attempts) confirmed high stability. Fixtures 03, 14, and 15 produced 100% identical selections and order across all three runs.
   - In fixtures 06 (negative EBIT) and 08 (registry distress), minor ratio-selection variability occurred in secondary observations, but in all runs the critical risk factor (operating loss, registry distress) and its corresponding follow-up question were retained at top priority. This variability is fully acceptable under the plan's stated stability criteria.

7. **Artifact History & Anti-Leakage:**
   - Historical artifacts (v1 dev/holdout runs including Luna's original failure on fixture 10, v2 dev runs, v3 fixture 02 protocol regression, and manifests v1–v4) are preserved intact with matching cryptographic digests.
   - Developer prompt examples use only development fixtures 02 and 03; zero original or refreshed held-out fixtures were exposed.

8. **Reason for CHANGES REQUIRED:**
   - Acceptance cannot be granted yet because the working tree's project documentation (`PROJECT_STATE.md` and `README.md`) directly contradicts the completed evaluation reality and describes an obsolete response contract. Updating these documents is required to complete the milestone.

---

## Critical

No issues found.

---

## High

No issues found.

---

## Medium

### Medium — Project state documentation contradicts final v4 contract and records completed evaluation gates as open

- **File / Function:** `PROJECT_STATE.md` — Section "Next planned phase and unresolved gates"
- **Lines:** 214–216, 229–237
- **Finding:** `PROJECT_STATE.md` contains two material inaccuracies regarding the current Phase 3D state:
  1. Lines 214–216 describe an obsolete partitioned model response schema ("ordered eligible executive-observation, financial-observation, and question IDs") rather than the approved unified v4 contract (`observation_ids` and `follow_up_question_ids`) adopted on 2026-10-06.
  2. Lines 229–237 state that no live model calls or paid evaluations have been authorized, that model selection and human usefulness scores remain open, and that acceptance criteria 6 and 8 remain open. In reality, the working tree contains completed, verified live v4 evaluation records (`evaluation/phase_3d_gpt6_luna_v4.json`), recorded human held-out review scores (`evaluation/phase_3d_gpt6_luna_v4_human_review.json`), and sensitive repeat results (`evaluation/phase_3d_gpt6_luna_v4_sensitive_repeats.json`), which successfully satisfy criteria 6 and 8 with candidate model `gpt-6-luna`.
- **Why it matters:** `PROJECT_STATE.md` is the authoritative ledger of project implementation status. If committed in its current state, it misleads readers into believing that Phase 3D is un-evaluated and that acceptance criteria remain unmet, while documenting a superseded response contract.
- **Recommended fix:** Update `PROJECT_STATE.md` to:
  - Accurately describe the unified v4 `observation_ids` and `follow_up_question_ids` response contract.
  - Record that the live v4 evaluation (18 runs), human review (5/5 held-out cases scored >= 4/5), and sensitive repeat runs (10 runs) were completed successfully.
  - Record that criteria 6 and 8 are satisfied and that `gpt-6-luna` is accepted as the production model configuration.

---

## Low

### Low — `README.md` does not document the accepted production model configuration

- **File / Function:** `README.md` — Section "AI sourcing memo (Phase 3D)"
- **Lines:** 842–843
- **Finding:** `README.md` states: "There is no default production model or pricing until the approved live evaluation is run." Now that the approved live evaluation has been run and verified with candidate `gpt-6-luna` achieving release acceptance, `README.md` should document this validated configuration.
- **Why it matters:** Acceptance criterion 4 and lines 498–501 of `plans/phase_3d_llm_sourcing_memo.md` require selecting and recording the production configuration based on evaluation results.
- **Recommended fix:** Update `README.md` to explicitly specify `gpt-6-luna` and its pricing metadata (`openai-standard-2026-10-04`, checked 2026-10-04, $0.10 / $0.50 per million tokens) as the evaluated and accepted model configuration.

---

## Suggestions

- **Suggestion 1 — Pre-existing test runner interaction in `tests/test_news_views.py`:**
  - *Context:* `tests/test_news_views.py::test_ambiguous_results_remain_candidates_and_no_result_claims` fails because Streamlit's `AppTest` asserts that the refresh button is disabled prior to the subsequent script rerun.
  - *Note:* Verified as pre-existing at HEAD (`a14ac65`) and completely unrelated to Phase 3D. Inserting an intermediate `page.run()` between search and refresh synchronizes widget state.

---

## Verification Notes

- **Working-Tree Status & Baseline:**
  - Evaluated against HEAD commit `a14ac65780d6b67bcfa91e01f603c46797a76081`.
  - Reviewed tracked modifications in `.gitignore`, `PROJECT_STATE.md`, `README.md`, `plans/phase_3d_llm_sourcing_memo.md`, `requirements.txt`, and `src/evidence_package_views.py`.
  - Reviewed untracked additions in `src/memo_*.py`, `tests/test_memo.py`, `tests/memo_evaluation_cases.py`, `evaluation/phase_3d_gpt6_luna_*.json`, and `tests/fixtures/memo_evaluation_*`.
  - `git diff --check` passed with zero whitespace or formatting errors.
  - Python compilation check (`python3 -m py_compile src/*.py tests/*.py`) succeeded across all new and modified modules.

- **Test Suite Execution:**
  - `python3 -m pytest tests/test_memo.py` passed with 113/113 tests green in 7.12s.
  - `python3 -m pytest tests/test_streamlit.py` passed with 6/6 tests green in 6.22s.
  - `python3 -m pytest tests/test_evidence_package.py` passed with 28/28 tests green in 1.52s.
  - Full test suite passed with 345 passing tests and 1 failure (`tests/test_news_views.py`), which was verified as pre-existing at HEAD and unrelated to Phase 3D.

- **Cryptographic Hash & Reproducibility Verification:**
  - All SHA-256 digests referenced across `evaluation/phase_3d_gpt6_luna_v4.json`, `evaluation/phase_3d_gpt6_luna_v4_human_review.json`, `evaluation/phase_3d_gpt6_luna_v4_sensitive_repeats.json`, and `tests/fixtures/memo_evaluation_manifest_v4.json` were recomputed from disk and verified to match bit-for-bit:
    - Manifest v4 SHA-256: `6633c85755916b4df8e3780f7dcc38c0fc846f95065635e00847e6333ff979d7`
    - v4 Evaluation Record SHA-256: `1444962a43c37e14e5765aaa46537625b5ac69b7b83b4c299d07f081b2acfd6f`
    - Human Review Record SHA-256: `8f9726d7d35aaf1b06e2340db20a5a694722eafcf605d2a2c778302acf5b974b`
    - All 18 snapshot fixtures (`tests/fixtures/memo_evaluation_v4/*.json`) verified against manifest digests.
  - Code hash verification: Code hashes recorded in generation metadata (`projection_code_hash`, `observation_catalogue_code_hash`, `question_catalogue_code_hash`, `categorical_implication_code_hash`, `validator_code_hash`, `renderer_code_hash`) match `hashlib.sha256(inspect.getsource(fn).encode()).hexdigest()` on current source code bit-for-bit.

- **Safety & Isolation:**
  - All automated test and verification routines operated offline using synthetic fixtures and mocks (`FakeMemoProvider`).
  - No live network requests or OpenAI API calls were made during review verification.
  - Zero access or modifications to the local SQLite database occurred.

---

## Resolved Since Previous Review

No defect findings were active in the immediately preceding review (Phase 3C, 2026-09-29), so there are no prior defect resolutions to carry over.
