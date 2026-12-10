# AI memo evaluation

The evaluation asks whether model-based prioritisation improves a short sourcing draft when the candidate facts, observations and questions are fixed. It measures selection and ordering. Python determines candidate eligibility, verifies selected IDs, and renders all claims and citations.

## Method

- **Fixture split.** The v4 manifest freezes 10 development cases, three observed regressions and five held-out synthetic cases. Earlier diagnostic runs are preserved separately. The manifest records cases exposed during development so their results can be interpreted separately from held-out results.
- **Baselines.** Human review compared the v4 model output with the Phase 3C evidence brief and a deterministic fixed-order memo. The fixed-order variant uses the same candidate catalogue and rendering path, isolating the choice and ordering of IDs.
- **Verification.** Automated checks cover response validity, candidate membership and policy constraints. Human review evaluated sourcing usefulness, material omissions, grounding, relevant follow-up questions and expected editing effort. Two extra passes on five sensitive cases checked that key signals and caveats survived variation.

## Recorded results

| Check | Result |
| --- | --- |
| Final v4 run | 18/18 valid drafts, with zero failures or abstentions across all splits |
| Held-out usefulness | 5/5 reached at least 4/5. Four beat both baselines and one tied both |
| Material grounding issues in human held-out review | Zero recorded on the five reviewed cases |
| Sensitive-case repeats | 10/10 valid drafts. Secondary selections or ordering varied on some repeats while key signals and caveats were retained |

The recorded model was GPT-6 Luna. These results describe that configuration and the frozen fixtures. The small synthetic sample limits generalisation to real deals. The records do not establish reviewer independence or blinding. Repeats reuse cases and do not increase the held-out sample size. Offline tests can verify software behavior and artifact integrity, while live model output may vary.

## Evidence and reproduction

- [Frozen fixture manifest and split](../tests/fixtures/memo_evaluation_manifest_v4.json)
- [Final v4 run](../evaluation/phase_3d_gpt6_luna_v4.json), [held-out human review](../evaluation/phase_3d_gpt6_luna_v4_human_review.json) and [sensitive-case repeats](../evaluation/phase_3d_gpt6_luna_v4_sensitive_repeats.json). These are sequential records. The initial run's acceptance fields reflect its stage before human review and repeats.
- [Evaluation rubric and design contract](../plans/phase_3d_llm_sourcing_memo.md#evaluation-fixtures-and-split)

After installing the dependencies, run `python -m pytest -q tests/test_memo.py tests/test_evidence_package.py` with the virtual environment's interpreter. This checks the local pipeline and fixture integrity using mocks. The recorded live runs and human ratings remain separate evidence.
