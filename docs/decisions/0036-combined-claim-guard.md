# 0036. Combined-claim guard: single-source prompt rules and a `combined_claim` flag

- **Status:** Accepted; adds to [ADR-0032](0032-summary-guardrails-resume-export-file-check.md) (which is not edited)
- **Date:** 2026-12-23

## Context
The 4 Dec 2026 comparison test ([results](../validation/2026-12-comparison.md)) failed C3: in 2 of 5 summaries the model took an attribute (a scale, region, tool or number) from one dossier bullet and attached it to work described in another. Every word was in the dossier, so the checks of ADR-0032, which compare single terms with the text sent, flagged nothing (backlog item 22, parts 1 and 3).

Owner decision, 23 Dec 2026: do both, a stricter prompt and a check that flags what gets through. Flags still never block and never change the text (ADR-0032). The comparison test scores the final text, so the prompt has to do most of the work and the check is the backup.

Baseline, 23 Dec 2026 (`scripts/measure_combined_claims.py`, `gemma4:12b-it-q4_K_M`, tone `executive-tactical`, commit e5e6e31, check `f7452e2bd403`, synthetic fixtures in `tests/fixtures/combined_claims`): the 20 tuning summaries were scored by Claude, in a separate chat, against each fixture's `answer_key.json`, using the owner's rules (below) and the owner's decisions on the unclear cases. The owner ran the script; no one else checked the scores. An error is a claim that moves a fact from one bullet onto the work in another, or states a cause the dossier doesn't state; saying one piece of work was "part of" another is an error when the dossier doesn't say so and the wording carries a scale or scope across; a sentence with at least one true reading is a wording note, not an error. Most errors were invented causes between two bullets ("pipelines that moved the company to daily releases"), not a moved scale or region, and the words that differed were ordinary lowercase work words ("renegotiations", "consolidated", "daily releases").

## Decision

### Prompt (`questvector/core/llm.py`)
- **Single source.** Every claim must come from a single excerpt; never move a scale, region, tool, number, team size or result from one excerpt to the work described in another; keep work from different excerpts in separate claims.
- **No invented cause.** Never state that one fact caused, led to or achieved another unless a single excerpt says so.
- **No invented "part of".** Never say that one piece of work was part of another (for example with "including", "where" or "resulting in") unless a single excerpt says so.
- **One event stays one event** (part 3): don't make it plural or a pattern ("several", "regularly", "each", "ongoing") unless an excerpt says so.
- **Length (added after the first after-run, 23 Dec 2026).** With the single-source rules and labels alone the first after-run had 0 joined-fact errors and 0 flags in 30 summaries, but 12 of the 30 ran past 4 sentences (the longest 11); none did in the baseline. The system prompt now says the paragraph is 3 or 4 sentences, never more, and that the model should pick the facts most relevant to the job and leave the rest out; the closing line says the same. No single-excerpt rule is loosened, and nothing tells the model to combine facts to save space. A test pins both turns. With it, 2 of 30 ran past 4 sentences, both 5.
- **Labels.** `build_narrative_prompt` sends the excerpts as `[E1]`, `[E2]` ... (`label_excerpts`), one per line, and the system prompt says they only keep facts apart and must never be written in the summary. The user-turn closing line repeats the rules in short.
- **A label is never source text.** `dossier_context_for_prompt` stays unlabelled, and the CLI and the desktop give `check_narrative` that unlabelled text, so a number that appears only as a label (the "3" of `[E3]`) is still unsupported. A label that leaks into a summary is an unsupported capitalized term, found by the existing check. Tests pin all three facts. The preview and the confirmation token of ADR-0034 cover the labelled prompt, because that is what is sent.

### Check (`questvector/core/guardrails.py`): the `combined_claim` flag
Standard library only, no second AI call, no new dependency. It shows where the other flags show (the CLI's `Review:` lines, `qv export --json`, the desktop result) and never reaches the exported file. `NarrativeFlag` gains `parts`, the flag's terms grouped by the dossier line each comes from; `to_dict` includes it for this kind only, so the other kinds keep their JSON.

- **Excerpt.** One line of `sent_text` (one capability bullet). `check_narrative`'s signature is unchanged.
- **Unit: a claim, not a sentence.** A sentence is cut into claims at semicolons, dashes, commas, "and" and "while", **except** where the next word is a linking word (`resulting`, `including`, `using`, `through`, `by`, `to`, `that`, `which`, `where`, `with`, `for`, `from`, `into`, `across` and the like). Cutting there would hide a cause or a "part of" claim ("..., resulting in a $2.3M saving by consolidating ..."). After `resulting`, `including`, `enabling`, `ensuring`, `thereby`, `allowing` or `which`, an "and" or comma that starts a noun phrase stays in the claim ("resulting in $2.3M in savings **and** a 12% reduction in freight spend"); one that starts a verb phrase ("and managing ...") cuts. A word starts a verb phrase if it ends in -ed or -ing, is one of a few irregular verbs, or is the first word of some dossier line. A sentence that lists facts from two bullets correctly ("I ran a multi-region Kubernetes platform and moved 12 databases to AWS") becomes two claims and each fits its own line.
- **Words that count.** The content words and numbers of a claim, compared the ADR-0027 way (`normalize_text`, so "K8s" meets "Kubernetes"), with a crude fold for plurals, -ed, -ing and -ation (ADR-0027 has no stemming; this is only for this check), and spelled-out numbers (one to twelve, twenty, thirty) read as digits. Left out: stop words and linking words; words under 3 letters; the words in `LIGHT_WORDS`; words found in no dossier line; and words found in more than `COMMON_WORD_EXCERPTS` lines.
- **`LIGHT_WORDS`** (pinned by a test, owner-approved 23 Dec 2026): a list of résumé verbs and filler a summary swaps freely or that say nothing about the work (managed, led, ran, built, wrote, reduced, cut, improved, raised, used, experience, professional, proven, record, participated, maintained, expertise, leadership, strong and their other forms; the full list is in `guardrails.py`).
- **`COMMON_WORD_EXCERPTS = 3`** (pinned by a test, owner-approved): a word in more than 3 of the 20 lines ("AWS" named in six bullets, "supply" in a dozen) can't show that two facts belong together, so a tool named in many bullets never anchors a claim.
- **Rule.** If a claim keeps 2 or more words and **no single dossier line contains all of them**, it is flagged `combined_claim`. The terms are the claim's words as written; `parts` groups them by the line that holds the most of the ones left, in claim order. The message names the groups: `multi-region | AWS, database: these parts come from different dossier lines but are joined in one claim; check the work really went together -- "..."`.
- **No second report of the same words.** A word absent from every line is dropped, so an unsupported capitalized term or number is left to the ADR-0032 flags and never appears in a combined claim (a test pins it). A lowercase word absent from every line is covered by nothing; see the accepted misses.

### Measuring and rechecking (`scripts/measure_combined_claims.py`)
The script (opt-in, local Ollama, loopback only, never a workspace or vault) writes one record per run. `--recheck FILE` runs the current check over a saved results file without a model: it reads each saved `raw` output, checks it against that fixture's bullets and writes a new file with the new `flags` and `check_version`. It never overwrites its input, and it prints counts only (no summary text, no fixture claims), so it can run on the holdout file. A result's `check_version` is a short hash of `guardrails.py`, so a result says which check produced it even when nothing is committed between two runs.

### Holdout
`events_marketing` is the holdout: its model results were never used to tune the prompt or the check. The check was **frozen at `check_version` e68a2c097705** (23 Dec 2026) before the holdout's answer-key sentences were written into tests. If `guardrails.py` changes after that, the holdout is no longer a fair test of the check, and the pull request must say so. If the frozen check got a holdout sentence wrong, the test would pin what it does as a known miss or wrong flag, not change the check.

## How the check was designed, and what that says about its accuracy
The check was designed on the same 20 tuning summaries it was then scored on, **so its 15 of 15 on them is not its accuracy.** On those summaries it flags all 15 that were scored as having an error (16 of 17 error claims; the one miss is below), and it raises 14 wrong flags, **0.70 per summary**, at most 2 in any one summary; the other options tried caught 0 (names, numbers and scope words only), 12 (work words, cut at every comma) and 11 (proximity) of the 15. Its settings (the light words and the limit of 3) were chosen with those scores in view. The only fair tests are the holdout fixture and the after-run. On the holdout's baseline summaries, which the check never saw during design, it did much worse (below): 4 of 5 flagged and 1.4 wrong flags per summary.

## Wrong-flag limit and the bar for the comparison test
A wrong flag is a `combined_claim` flag on a claim that is true to the dossier or that the scoring does not count as an error. **Limit:** on average at most 1 wrong combined-claim flag per summary, and no summary with more than 2, measured on the tuning summaries and reported for the holdout separately. Above that the warning is noise: stop and look, don't keep loosening.

**Bar for moving on to the real comparison test:** across the 30 after-runs, at most 1 summary with a joined-fact error, and the check flags it. If the bar is missed, stop and show the results; don't keep adjusting.

**Outcome (December 2026).**
- **The bar is met, by the prompt.** The final prompt had 0 joined-fact errors in 30 summaries. The check raised 0 flags on them, so it had nothing to catch, and the part of the bar that says "and the check flags it" was not exercised.
- **The limit is not met on the holdout.** Run alone over the holdout's 10 baseline summaries (5 of them with an error), the check flagged 4 of those 5 and raised **1.4 wrong flags per summary, worst 4**, over the limit of 1 and 2. On the tuning summaries it raised 0.70 per summary, worst 2, but it was designed on those. **Plainly: the check is noisy on looser writing, and it is a backup, not the main defense. The prompt does most of the work.** The check has not been changed since it was frozen at `e68a2c097705`, and was not changed to fit the holdout result.

## Measured results
All scored by Claude (in a separate chat, reading each summary against its fixture's `answer_key.json`) with the owner's rules, on synthetic data, the runs made by the owner, with `gemma4:12b-it-q4_K_M` (tone `executive-tactical`), through `scripts/measure_combined_claims.py`, 30 summaries per prompt (20 tuning, 10 holdout). Scoring rules (owner, 23 Dec 2026): an invented cause counts as an error; so does calling one piece of work part of another when that carries over a scale or scope; a sentence with one true reading does not. The owner decided the unclear cases (an invented cause, a sentence with two readings, "part of" wording); Claude applied the rules to each summary.

**The prompt, as it ran** (the check was e68a2c097705 from the first new prompt on)

| Prompt | Joined-fact error, of 30 | Flags raised | Over 4 sentences | Label leaks |
|---|---|---|---|---|
| Baseline (old prompt, old check `f7452e2bd403`) | **20** (tuning 15 of 20, holdout 5 of 10) | 0 (tuning and holdout) | 0 | none (no labels) |
| First new prompt (single-source rules and labels, no length rule) | **0** | 0 | 12 (the longest 11) | 0 |
| **Final prompt** (with the length rule) | **0** (tuning 0 of 20, holdout 0 of 10) | **0** | 2 (both 5) | **0** |

**The check alone**, run with `--recheck` over the baseline (old-prompt) summaries

| Summaries | Summaries with an error that it flags | Wrong flags per summary | Worst summary | Within the limit (1 and 2)? |
|---|---|---|---|---|
| Tuning (20) | 15 of 15 | 0.70 | 2 | yes, but it was designed on these: not its accuracy |
| Holdout (10) | 4 of 5 | **1.4** | **4** | **no** |

**What these numbers don't say.** 0 of 30 is not proof of zero: the true rate could still be about 10% (95% confidence). It was measured on one local model, on synthetic dossiers. **An AI did the scoring (Claude, with the owner's rules), and the scores were not independently checked**, so a scoring mistake in either direction would not have been caught. The check's 15 of 15 on the tuning summaries is not an accuracy figure.

## Consequences
- **Accepted wrong flags** (each pinned by a test in `tests/test_combined_claim_check.py`):
  - **"Part of" wording the scoring didn't count.** Ten of the 14 wrong flags on the tuning set are `where` or `including` constructions that join two dossier lines ("a multi-hospital Epic inventory system ..., **where** I led supplier contract renegotiations"; "a team of 18 ..., **including** hiring"; "a team of 8 ..., **where** I hired 5 engineers"; "a multi-region AWS platform ..., **including** Kubernetes clusters"). The check can say that two lines are joined, not whether the joined claim is false, so it flags these too, along with the scored errors of the same shape. Owner decision, 23 Dec 2026: keep flagging them and keep counting them as wrong flags.
  - A self-description as a "platform engineer" built from a bullet about a team of them (2).
  - Paraphrase noise: "renegotiated" for the dossier's "negotiated"; "maintained platform availability, which I raised ..." (2).
- **Accepted misses** (each pinned by a test):
  - **A lowercase word in no dossier line.** "I led the *renovation* of supplier contracts to consolidate 14 contracts into 5" (tuning run 7): "renovation" is in no line, and the unsupported-term and unsupported-number flags look only at capitalized terms and numbers, so **nothing** covers it. The rest of the claim is inside one line. No new check is added for it (owner decision, 23 Dec 2026); the prompt is the only guard.
  - Swapping one of the `LIGHT_WORDS` for another ("raised" for "cut").
  - A join of two words that each occur in more than 3 lines (two tools named in many bullets).
  - A claim with only one distinctive word ("led database migrations at scale").
  - A claim whose words are all in one line but attached to the wrong thing inside it.
  - Spelled-out numbers above twelve other than twenty and thirty ("fifteen" is not read as 15).
  - One event made plural ("Joint Commission surveys" for one survey): the prompt rule only; no check (part 3).
  - Whether a flagged join is actually false.
- **Cost of the prompt.** With the single-source rules, summaries stay close to the dossier's own wording and read more plainly: they join fewer facts into one punchy claim, and are less polished than the baseline's. That is the trade.
- The flag is a review aid, not proof that a summary is accurate, and nothing here says a joined fact can't get through. Nothing in the README banner, status table or "proof of concept" wording changes.
- PRD R14 stays **Partly built** until the comparison test rerun passes (backlog item 22).
- The prompt is longer, and the desktop still doesn't send the template's tone (backlog item 9), so the desktop's prompt differs from the CLI's; the measurements here use the CLI's (`executive-tactical`).
