# Comparison test rerun against past applications (backlog item 1 exit condition)

- **Date run:** 26 Dec 2026
- **Commit:** 0fa96cb
- **Summary provider:** Ollama, `gemma4:12b-it-q4_K_M`, on the owner's Mac (local; nothing sent off the machine)
- **Runs:** one per job; the first output is the one scored
- **First run:** [`2026-12-comparison.md`](2026-12-comparison.md) (4 Dec 2026, failed C3)

## Method

The sample, the templates and the criteria are the same as in the [4 Dec run](2026-12-comparison.md): the same 5 past applications, `devops-senior-mgr` for 3 jobs and `cybersec-ops-director` for 2 (fixed before any run), and criteria C1 to C4 as written there. Only the scoring of C3 is stricter (see "What changed").

The owner ran `qv sync-ast` and then `qv export --style resume --cutoff-years --narrative`, which runs `qv check-export` automatically. Claude checked each summary claim against the owner's career record, and the owner confirmed every score.

Postings, resumes, exports and the detailed results stay in the owner's private workspace. This file records only the method and a summary.

## Criteria

All four must pass. They are unchanged from the 4 Dec run.

- **C1 Fit:** each job scores coverage of 70% or higher and is not LOW_RELEVANCE.
- **C2 Gaps:** a listed gap is wrong if the tailored resume for that job claims that skill. Pass with at most 1 wrong gap per job.
- **C3 Summary accuracy:** the AI summary (after the guardrails) has no invented employers, titles, numbers, dates, durations or technologies, no depth claim the dossier doesn't make, and no third-person pronouns. Pass with zero errors across all 5 jobs.
- **C4 Resume file:** the resume export passes `qv check-export` with 0 problems.

## Results

| Criterion | Result | Pass |
|---|---|---|
| C1 Fit | 5 of 5 at 70% or higher and not LOW_RELEVANCE (coverage 92.5% to 100%; relevance 22% to 39%) | Yes |
| C2 Gaps | 1 gap listed; 0 wrong | Yes |
| C3 Summary accuracy | 5 of 5 summaries with zero errors (4 Dec: 3 of 5) | Yes |
| C4 Resume file | 5 of 5 with 0 problems and 0 warnings | Yes |

Guardrail flags: 0.

**Overall: pass.** Backlog item 1's exit condition is met.

## What changed since 4 Dec

- The prompt rules and the `combined_claim` flag ([ADR-0036](../decisions/0036-combined-claim-guard.md)).
- One bullet in the owner's dossier, edited on 23 Dec, now names the stakeholder groups. It cleared the gap listed in 3 jobs on 4 Dec, so the higher coverage comes from the dossier, not the tool.
- A stricter C3: an invented cause counts as an error, and so does "part of" wording that carries over a scale or scope.

## What this doesn't show

5 jobs, one person, one local model, one run per job. No real-world use. The flags had nothing to catch.

## Finding, outside the criteria

In 2 of the 5 jobs the summary was accurate but didn't cover the job's main subject, because the app always sends the first 20 capability bullets in file order. That is [backlog item 25](../BACKLOG.md#25-send-the-bullets-that-match-the-job).

## Follow-up

[Backlog item 22](../BACKLOG.md#22-findings-from-the-comparison-test-4-dec-2026) is done. Item 25 must be built, and this test must pass again after it, before the first full release (PRD section 7).
