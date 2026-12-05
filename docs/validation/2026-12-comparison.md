# Comparison test against past applications (backlog item 1 exit condition)

- **Date run:** 4 Dec 2026
- **Commit:** f11dd64
- **Summary provider:** Ollama, `gemma4:12b-it-q4_K_M`, on the owner's Mac (local; nothing sent off the machine)
- **Runs:** one per job; the first output is the one scored

## Method

The owner picked 5 past applications. For each, he kept the job posting and the tailored resume that was sent; there were no cover letters or gap notes. The pass criteria below were written and approved before any run.

A starter template was picked and recorded for each job before its run: `devops-senior-mgr` for 3 jobs, `cybersec-ops-director` for 2. The owner ran `qv sync-ast` and then `qv export --style resume --cutoff-years --narrative`, which runs `qv check-export` automatically. Each summary was then checked claim by claim against the owner's career record, and the owner confirmed each call.

Postings, resumes, exports and the detailed results stay in the owner's private workspace. This file records only the method and a summary.

## Criteria

All four must pass.

- **C1 Fit:** the owner applied to every job, so each should score coverage of 70% or higher and not be LOW_RELEVANCE.
- **C2 Gaps:** a listed gap is wrong if the tailored resume for that job claims that skill. Pass with at most 1 wrong gap per job.
- **C3 Summary accuracy:** the AI summary (after the guardrails) has no invented employers, titles, numbers, dates, durations or technologies, no depth claim the dossier doesn't make, and no third-person pronouns. Pass with zero errors across all 5 jobs.
- **C4 Resume file:** the resume export passes `qv check-export` with 0 problems.

## Results

| Criterion | Result | Pass |
|---|---|---|
| C1 Fit | 5 of 5 jobs at 70% or higher and not LOW_RELEVANCE (coverage 87.5% to 100%; relevance 22% to 39%) | Yes |
| C2 Gaps | 4 gaps listed across 3 jobs; 0 claimed by the tailored resumes, so 0 wrong | Yes |
| C3 Summary accuracy | 3 of 5 summaries with zero errors; 2 errors in total, one each in two jobs | **No** |
| C4 Resume file | 5 of 5 with 0 problems (one warning: a filler phrase) | Yes |

**Overall: fail (C3).** Per the exit condition, the README keeps "proof of concept".

## What the errors were (by kind)

Both C3 errors were the same kind. The summary joined two true facts from different parts of the dossier into one claim the dossier doesn't make, attaching an attribute of one part of the career to projects the dossier doesn't describe that way. The summary guardrails ([ADR-0032](../decisions/0032-summary-guardrails-resume-export-file-check.md)) didn't flag either one, because every term in the sentence was in the text sent to the model.

## Wording notes

Counted as passes, by the owner's decision. In 4 of the 5 summaries, the wording was looser than the record, for example a single event written as a plural or a pattern, or a vague intensity word ("extensive", flagged by the guardrail).

Guardrail flags across the 5 runs: 4 (3 terms not in the text sent, each true in the full record; 1 depth word).

## Follow-up

[Backlog item 22](../BACKLOG.md#22-findings-from-the-comparison-test-4-dec-2026). The item 1 exit condition stays open until a rerun passes.
