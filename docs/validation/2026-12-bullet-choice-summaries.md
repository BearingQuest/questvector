# Joined-fact errors through the full bullet-choice path (backlog item 25, stage 2)

- **Date run:** 27 Dec 2026, by the owner
- **Commit:** 75d3e42 (branch `feat/choose-bullets`, pull request 91)
- **Summary provider:** Ollama, `gemma4:12b-it-q4_K_M`, on the owner's Mac (local; nothing sent off the machine)
- **Data:** synthetic only, the three 120-bullet dossiers in `tests/fixtures/bullet_choice` (one is the holdout)
- **Command:** `uv run python scripts/measure_bullet_choice.py --app-path --out ~/Downloads/bc-app-full.jsonl`: 4 runs of each of the 8 postings, 32 summaries (16 main, 16 holdout)

## The bar, as written beforehand

Written in [backlog item 25](../BACKLOG.md) on 27 Dec 2026, before any run, and not changed after:

- at most 1 of the 32 summaries has a joined-fact error, and
- at least 30 of the 32 cover the posting's main subject as written in that posting's answer key.

## Results

| Measure | Main (16) | Holdout (16) | All (32) | Bar | Met |
|---|---|---|---|---|---|
| Summaries with a joined-fact error | 0 | 0 | 0 | at most 1 | Yes |
| Summaries that cover the posting's main subject | 16 | 16 | 32 | at least 30 | Yes |

Scored by Claude with the owner's rules, not independently checked.

- **0 of 32 is not proof of zero.** With 32 summaries, a true rate of up to about 9% is still consistent with 0 errors seen, at 95% confidence.
- **Who chose the bullets.** The model chose all 20 bullets in all 32 runs. Word match was never the fallback and filled no place.
- **Flags.** The output check raised 2 flags in all, both false: it flagged "prepared" where the summary said "wrote".
- **Time.** Median 49 seconds per summary (the choice and the summary together), range 16 to 99 seconds, about 26 minutes for the 32. **These timings are from synthetic data.** A real dossier took longer: the owner's own 122-bullet dossier, run in the desktop window on 27 Dec 2026, took several minutes for one summary. Its choice prompt was about twice the size of the fixtures' (2,300 to 2,800 tokens) and over 4,096 tokens, so it needed the 16,384-token window from [ADR-0037](../decisions/0037-ollama-context-window.md). Do not use the 49 seconds to predict a real run.

## A known defect, outside the bar

2 of the 32 summaries have a garbled sentence written by the model ("I and owned the renewal ...", "I and added a prediction range ..."). The facts in them are right, and no check flags them. The bar did not cover this, so it does not change the result above. It is [backlog item 27](../BACKLOG.md).

## What this does and does not show

- It shows that, on these made-up dossiers and this one local model, summaries written from the bullets the app now chooses had no joined-fact error in 32 runs and covered the posting's main subject every time.
- It does not show that the summaries are better than the first-20 baseline: the baseline was not run through this path (there was no baseline arm).
- It is synthetic data, one local model and one run of each posting set, and the postings echo the bullets closely (the limits already recorded for the [stage 1 test](2026-12-bullet-choice.md) apply).
- The word-match path that every remote provider uses was not part of this measurement: the model chose the bullets in every run.
- The comparison test on the owner's past applications has **not** been run again, so PRD R31 stays Partly built.

## Files

The results files stay on the owner's Mac and are not in the repository. Their SHA-256:

| File | SHA-256 |
|---|---|
| `bc-app-full.jsonl` | `8f6c909b941bc82f11011999de521bebb27d6e1588a646b3bd724bb8f3b1728c` |
| `bc-app-full.holdout.jsonl` | `1197aad6957c59761fd092d1e666e4d3523bf8250febdebc2c76ee58aad8dcc7` |
