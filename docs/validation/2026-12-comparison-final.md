# Comparison test run after the bullet choice (PRD R31)

- **Date run:** 27 Dec 2026
- **Commit:** 63b4a22
- **Summary provider:** Ollama, `gemma4:12b-it-q4_K_M`, on the owner's Mac (local; nothing sent off the machine)
- **Runs:** one per job; the first output is the one scored
- **Earlier runs:** [`2026-12-comparison.md`](2026-12-comparison.md) (4 Dec 2026, failed C3) and [`2026-12-comparison-rerun.md`](2026-12-comparison-rerun.md) (26 Dec 2026, passed)

## Why it was run

Backlog item 25 changed which bullets are sent ([ADR-0038](../decisions/0038-choose-the-bullets-sent.md)), and PRD R31 requires this test to pass again.

## Method

The same 5 past applications, the same templates and the same C1 to C4 as before, with the stricter C3 of 26 Dec. Two additions, both written before the first run:

- C3 also checks that the role stated (did, managed, directed) matches the career record.
- New C5, main subject: at least 4 of the 5 summaries cover the job's main subject.

Scoring: Claude checked every claim against the owner's career record; the owner then read all five summaries. Claude first scored C3 as 5 of 5. The owner's reading found the error below, and the score was corrected to 4 of 5.

Postings, resumes, exports and the detailed results stay in the owner's private workspace. This file records only the method and a summary.

## Results

| Criterion | Result | Pass |
|---|---|---|
| C1 Fit | 5 of 5 at 70% or higher and not LOW_RELEVANCE (coverage 92.5% to 100%; relevance 22% to 39%) | Yes |
| C2 Gaps | 1 gap listed; 0 wrong | Yes |
| C3 Summary accuracy | 4 of 5 summaries with zero errors | **No** |
| C4 Resume file | 5 of 5 with 0 problems and 0 warnings | Yes |
| C5 Main subject | 4 of 5 (the bar was 4) | Yes |

Guardrail flags: 2, both false alarms, both in the summary that failed.

**Overall: fail (C3).** PRD R31 stays Partly built, and releases stay pre-release.

## The error

By kind: the summary opened by naming two employers, then listed work done at two other employers without naming them, so the paragraph credits that work to the wrong employers. Each sentence is true alone. No guardrail caught it: they check terms and joined facts one sentence at a time, not what the whole paragraph implies.

Likely cause (not tested): the bullets behind those sentences didn't name an employer, and one bullet that stated a title at two employers was used as the opening.

## What improved since 26 Dec

The bullet choice worked. The model chose all 20 bullets in every run from a dossier of 162, and the two summaries that had missed their job's main subject on 26 Dec now cover it.

## What changed besides the code

The owner's dossier was rewritten before this run so that each bullet states his role (122 bullets became 162), so differences from 26 Dec can't be credited to the code alone. After this run, on 30 Dec 2026, he added employers to several bullets and split the title bullet in two; the next run will use that version.

## Finding, outside the criteria

The owner finds the writing style robotic.

## What this doesn't show

5 jobs, one person, one local model, one run per job.

## Follow-up

[Backlog item 29](../BACKLOG.md#29-credit-work-to-the-right-employer-and-write-less-stiffly). Then the 32-summary measurement and this test run again.
