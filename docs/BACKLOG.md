# QuestVector Backlog

Captured 15 Oct 2026. Work items to plan and discuss before implementation.
Each item notes what is already known from the 15 Oct review.

## 1. Review critical setup from the Gemini → Claude build
Audit the core decisions made across the two AI-directed stages for mistakes
or drift. Known starting points:
- **Two template schemas existed side by side.** The repo's `templates/` held
  the pre-reconciliation schema and failed validation; fixed on
  `fix/ci-and-repo-hygiene`. Check for other leftovers of the old schema
  (`narrative_weighting`, `jd_analysis_rules`) and decide whether the
  backward-compatibility path in `questvector/core/templates.py` is still needed.
  **Done 1 Dec 2026 (owner decision):** `narrative_weighting` and
  `jd_analysis_rules` are in no code path (a `models.py` docstring and docs
  only). The two legacy forms, a flat `id`/`title` without `metadata` and a plain
  `.yaml`/`.yml` file name, are **kept**: no bundled template, doc or fixture
  file uses the flat form, but `tests/`, the desktop placeholder, the template CI
  job and ADR-0007 use plain `.yaml`, and removing either would break a user's
  own template. The `templates.py` docstring now describes them accurately, and
  tests cover the plain `.yml` name, the `.yaml` lookup fallback and a flat
  `title` next to `metadata.title`. **Left open:** a non-failing warning from
  `qv template validate` and the desktop validator for each legacy form ("move
  `title` under `metadata:`", "rename to `.qv-mission.yaml`"); it needs a notes
  channel on `TemplateValidationResult`. Also found: `Makefile:16` and
  `tests/test_hooks.py:245` match `*.yaml` only, while CI validates `.yaml` and
  `.yml`.
- **README wording on testing.** The banner says the project "has never been
  tested"; the status table says "Implemented, tested, runs today." Both are
  partly true: the code is unit-tested with mocked AI providers, but narrative
  generation has never run against a live provider, because paid API access
  wasn't an option. Reword both to say exactly that. Items 8 and 9 close the gap.
  **Done for the README (5 Nov 2026):** the banner and status table name the
  providers tested live (Ollama with gemma4:12b-it-q4_K_M; Anthropic with
  claude-sonnet-5-5 on synthetic data), keep OpenAI and Gemini labeled as
  tested with mocks only, and keep "proof of concept". The exit condition
  below is met for the README; `docs/QuestVector_Spec.pdf` waits for item 3.
- **Exit condition (agreed 15 Oct):** once items 8 and 9 pass, remove "never
  been tested" everywhere: the README banner, status table, and
  `docs/QuestVector_Spec.pdf`. Replace it with what was actually verified,
  naming the providers tested live (for example Gemini and a local Ollama
  model). Providers still tested only with mocks stay labeled that way.
  Resume and dossier wording should change in step: update the "published as a
  proof of concept" project line only after reviewing it in the Applying for
  Jobs project.
  Exit condition (revised 13 Nov 2026, owner decision; replaces the 15 Oct
  'real job search' condition): when the remaining item 1 work and item 5 are
  done, the owner runs QuestVector on a set of his past applications and
  compares its gap lists and narratives with the materials Claude produced for
  them, against pass criteria written before the run. Postings and materials
  stay in `~/career-workspace`; the repo records only the method and a summary
  (number of postings, pass or fail per criterion, no employer names). If it
  passes, the README drops "proof of concept" and says what was verified,
  without claiming production or real-world use. Providers tested only with
  simulated responses stay labeled that way.
  **Met 26 Dec 2026:** the rerun passed all four criteria
  ([results](validation/2026-12-comparison-rerun.md)); the README now says
  "beta".
- **Vault.** ✅ Done under item 13 (28 Oct 2026,
  [ADR-0015](decisions/0015-pbkdf2-1m-iterations-vault-v2.md)). Review key
  derivation, file permissions, and how the passphrase or key is supplied
  (`questvector/core/vault.py`). Known: PBKDF2-HMAC-SHA256 ran 390,000
  iterations; OWASP's current guidance is 600,000. Raising it needs a
  migration for existing vaults (see ADR-0002).
- **LLM data flow.** Confirm exactly what dossier content is sent to remote
  providers and that the user sees it before it leaves the machine.
  **Done 1 Dec 2026** ([ADR-0034](decisions/0034-show-and-confirm-what-is-sent.md),
  PRD R13): what is sent is the system prompt plus the first 20 capability
  bullets and the posting (Chronology, Impact and Contact.md are never sent).
  `qv export --narrative` and the window now show that exact text, the provider,
  model and destination before any remote send, and send nothing without a yes
  (CLI) or a matching token (window). Ollama counts as remote unless its host is
  loopback. No `--confirm-send` flag (owner decision).
- **Keyword normalization in matching.** ✅ Done 22 Nov 2026
  ([ADR-0027](decisions/0027-keyword-normalization.md)). Found 15 Oct: the
  tokenizer turned "CI/CD" in a job description into `ci/cd`, but the DevOps
  starter template's keyword is `cicd`, so they never matched. Same for "SOC 2"
  (only `soc`) vs `soc2`, "ISO 27001" vs `iso27001`, "K8s" vs `kubernetes`,
  "on call" vs `oncall`. Also found 22 Nov: a keyword at the end of a sentence
  or bullet kept its full stop (`kubernetes.`), so it never matched. One
  normalization now applies to posting text, dossier text and template
  keywords; tests cover the variants and near misses. Known limit: singular
  and plural forms ("pipeline", "pipelines") don't match each other.
- **Negative statements match as keywords.** Found 18 Oct while converting
  a real dossier: matching is by keyword, so a bullet such as "no hands-on
  Kubernetes" or "never used HashiCorp Vault" counts as a Kubernetes or
  Vault match, and narrative generation may present it as a skill. Today
  the only protection is leaving such statements out of the dossier, which
  the README doesn't mention. Options to weigh: document the rule in the
  README's dossier section; have `qv` warn when a bullet contains a negation
  ("no", "not", "never", "training only") next to a keyword; or support an
  explicit exclusions section that matching ignores. Add a test with a
  negated skill either way.
  **Done 26 Nov 2026 as a warning plus docs (owner decision 25 Nov)**
  ([ADR-0030](decisions/0030-negation-warnings-and-asked-keyword-counts.md)):
  `qv sync-ast` and the desktop window list dossier lines where a negation
  (no, not, never, without, none, "training only") sits next to a keyword that
  matched, and the README says to leave such statements out. The score is
  unchanged and the line still reaches the narrative prompt. The exclusions
  section was not built; it is the only option that also keeps the text out of
  the narrative, and stays open if that matters. Contractions ("don't") are not
  handled (see the ADR).
- **Role titles in headings may not count toward matching.** ✅ Done 22 Nov
  2026. Found 18 Oct with a synthetic dossier: the match reported `manager` as a
  gap although the role headings say "Engineering Manager". Confirmed: the
  parser tokenized bullets only. Chronology headings now count (the role title
  is the evidence of the role); Capabilities and Impact headings don't, since
  they are labels the user chose, not claims.
- **Score saturation.** Found 27 Oct 2026 on a real 122-bullet dossier, which
  scored 100.0% on a real posting with `devops-senior-mgr`; reproduced 22 Nov
  on synthetic data. A keyword matches if it appears anywhere in the dossier and
  the denominator is only the posting's keywords that the template also lists,
  so a large dossier covers everything and the score stops telling postings
  apart (a synthetic 120-bullet dossier scores 100.0 on both an on-target and
  an off-target posting). **Done 28 Nov 2026**
  ([ADR-0033](decisions/0033-score-coverage-and-relevance.md)): the score is now
  coverage over the categories the posting asks about, plus a relevance number
  and a LOW_RELEVANCE alert level (details after the options). The saturation test
  in `tests/test_matcher.py` was replaced by tests of the new behavior. Options
  considered: show "N of M keywords asked" next
  to the score (display only, no ADR); weight by recency (needs dates in
  headings); count posting keywords outside the template's categories; require
  more than one mention; count a keyword fully only when a Chronology or Impact
  bullet shows it, not only the Capabilities list. Any formula change
  supersedes ADR-0006 with a new ADR. Recommended: the display change first.
  **Display step done 26 Nov 2026**
  ([ADR-0030](decisions/0030-negation-warnings-and-asked-keyword-counts.md)):
  the score now has "N of M template keywords in this posting are in your
  dossier" beside it, and each category shows "N of M asked" or "not asked", in
  the CLI, `--json`, the desktop window and the exports. The formula is still
  open until the owner has run it on real postings. Finding: a category the
  posting never asks about counts as 100% at its full weight (PRD R4), which is
  one cause of the saturation; measured on synthetic data, the on-target posting
  is asked 12 keywords and the off-target one 7, both score 100.0, and
  `cicd_automation` (weight 0.2) is asked 0 off-target and still counts as full.
  Add it to the options above: count a category the posting doesn't ask about
  as no evidence rather than full coverage.
  **Built 28 Nov 2026 ([ADR-0033](decisions/0033-score-coverage-and-relevance.md)):**
  that option, as coverage over asked categories only, plus relevance (asked
  template keywords over all template keywords) and LOW_RELEVANCE below 5 asked
  keywords or 2 asked categories. The other options (recency, more than one
  mention, Chronology or Impact evidence only, keywords outside the template)
  are not built.

- **Spec traceability.** Code cites `MASTER_DEVELOPER_SPEC.pdf` section numbers;
  that file isn't in the repo. Decide whether to add it, or re-point citations
  to `docs/QuestVector_Spec.pdf`.
  **Done 1 Dec 2026:** the file is not added. The 13 code files that cited it
  now cite the PRD requirement or ADR that governs them (for example R3, R4,
  ADR-0006 and ADR-0033 in `matcher.py`), with a short note of what the original
  spec asked for. CHANGELOG history is unchanged. Not changed, noted for later:
  "spec Section N" citations in `docs/PRD.md` and this file that name no file
  (see item 3), "Stage 1 blueprint" (cited in about eight docstrings, also not in
  the repo), and the hard-coded hex colours in `config.py` and `style.css`
  (see item 15).

**Item 1 status (1 Dec 2026):** every bullet above is done. What remains is the
exit condition revised 13 Nov 2026: item 5 is built, so the next step is the
owner's comparison test on past applications, against pass criteria written
before the run. The README banner and status table are unchanged until then.

**Comparison test run 4 Dec 2026** (commit f11dd64): failed C3 (2 summary
errors); passed C1, C2 and C4. Results are in
[`docs/validation/2026-12-comparison.md`](validation/2026-12-comparison.md). The
README banner and status table are unchanged, and "proof of concept" stays. The
exit condition stays open until a rerun passes after item 22.

**Rerun 26 Dec 2026** (commit 0fa96cb): passed C1 to C4, 0 guardrail flags
([results](validation/2026-12-comparison-rerun.md)). The exit condition is
met, and the README now says "beta" in place of "proof of concept". Releases
stay pre-release until PRD section 7 is met, which now includes item 25.

**Run again 27 Dec 2026** (commit 63b4a22), after item 25: failed C3
([results](validation/2026-12-comparison-final.md)). The exit condition was met
on 26 Dec and the label stays "beta"; the first full release waits for item 29
and another passing run.

## 2. GitHub configuration, modeled on risk-trainer
✅ Done 18 Oct 2026 ([ADR-0011](decisions/0011-github-security-baseline.md)):
actions pinned to SHAs; gitleaks, Semgrep, and pip-audit in CI; Dependabot
version updates; `SECURITY.md`. Repository settings (the `main` ruleset with
no bypass, squash-only merges, private vulnerability reporting) are applied
once the pull request merges. The Claude review workflow was left out and
added later ([ADR-0022](decisions/0022-scheduled-audit-scorecard-and-claude-review.md));
the lock file for pip-audit moves to item 11.
Compare against risk-trainer's scanning and repository settings and adopt
what fits a local-only Python app. Candidates: branch protection on `main`,
required status checks, Dependabot (pip and GitHub Actions), CodeQL or
Semgrep, secret scanning with push protection, and pinning actions to commit
SHAs.

## 3. Fix spec Section 10.2
Correction (15 Oct): Section 10.2 never listed the old `templates/` files.
Its real gaps are omissions. The repository layout it shows leaves out
`templates/` (boilerplate and `community/`), `.github/` (issue templates and
the workflow), and now `CHANGELOG.md`, `docs/PRD.md`, `docs/BACKLOG.md`, and
`docs/decisions/`. Regenerate the PDF from its source with the current
layout, and check Section 11's quality claims (mypy and pyflakes clean) at
the same time, since CI doesn't verify them yet.
- **Vault settings (found 28 Oct, item 13).** §3.1's table (page 5) still
  says "PBKDF2-HMAC-SHA256, 390,000 iterations" and describes only a salt
  and nonce per save. Update it per
  [ADR-0015](decisions/0015-pbkdf2-1m-iterations-vault-v2.md): 1,000,000
  iterations (600,000 minimum, 5,000,000 cap on read), format 2 with the KDF
  name, iterations, and salt stored in the file and authenticated, format 1
  files upgraded on next save, atomic saves, and Windows file access coming
  from the folder's permissions. Pages 4 and 12 only say "AES-256-GCM",
  which is still true.
- **Unqualified citations (found 1 Dec 2026, item 1).** `docs/PRD.md` (around line
  158) and about ten lines of this file say "spec Section N" without naming a
  file, so they can't be told apart from the missing `MASTER_DEVELOPER_SPEC.pdf`.
  When the PDF is regenerated, name `docs/QuestVector_Spec.pdf` in each, and
  check the section numbers (they were not checked against the PDF).
- **README and PRD now say the spec is out of date (23 Dec 2026).** The README's
  Documentation table calls `docs/QuestVector_Spec.pdf` the 1.0.0 specification
  (September 2026), out of date in places, and points readers to `docs/decisions/`
  and the PRD for current behavior; the PRD says the same. Regenerating the PDF
  is still open. The review that prompted this also named the test count and the
  Web Cockpit; the PDF wasn't read for this change, so check both when it is
  regenerated.

## 4. Unit tests: CI and optional-extras failures
✅ Done 18 Oct 2026, except desktop interface testing, which moves to
items 6 and 15 (Playwright). `tests.yml` runs pytest (Python 3.12 and 3.13,
90% coverage floor), a run without AI extras, and mypy plus pyflakes. The
13 SDK tests skip cleanly without their packages.
- The 142 tests never run in CI; only template validation does. Add a
  `pytest` job (with coverage) on pull requests and pushes to `main`.
- 13 tests in `tests/test_llm.py` fail with `ModuleNotFoundError` unless the
  `[llm]` extra is installed. They should skip cleanly (for example
  `pytest.importorskip`) or CI should install `.[dev,llm]` explicitly.
- Decide how to test the desktop app (`tests/test_desktop_api.py` covers the
  Python bridge only, not the web UI).

## 5. Bring resume lessons from the Applying for Jobs project into export
✅ **Done 27 Nov 2026** ([ADR-0032](decisions/0032-summary-guardrails-resume-export-file-check.md);
PRD R9, R10 and R14), in one pull request of three commits: the summary
guardrails (strip a trailing note, flag unsupported numbers, names and depth
words and third-person pronouns, never block), a resume-style export
(`qv export --style resume`, `Contact.md`, role headings with months, opt-in
`--cutoff-years`), and `qv check-export` (two independent text extractions,
also run after a resume DOCX export). Not built here: three-parser extraction
and "overused words" (the check reads two ways and lists 15 filler phrases), a
DOCX page count (a DOCX isn't rendered; the PDF page count is printed), and the
summary in the desktop resume (item 15). Cover-letter output and job-fit reads
stay open as item 21.
The list below is the original brief.

The job-search project has hard-won rules for ATS-safe resumes that
QuestVector's PDF/DOCX export (`questvector/core/exporter.py`) likely doesn't
follow yet. Evaluate adopting:
- Single column, no tables, text boxes, columns, tab stops, or header/footer
  content.
- Two-line role headers with the employer repeated on every role;
  `Mon YYYY – Mon YYYY` dates.
- Real hyperlinks for email and profile URLs.
- A 20-year date cutoff with a dateless "Earlier Career" line.
- An automated ATS check (an adaptation of `ats_check.py`): extraction across
  three parsers, page count, third-person pronouns, AI-tell phrases, and
  overused words.
- Narrative prompt guardrails: no invented metrics, titles, or technology
  claims, and no pronoun leaks.
- **The narrative must contain only the summary.** Found 5 Nov 2026 in the
  Anthropic live run (item 8): after an accurate summary, claude-sonnet-5-5
  appended an italic note saying it didn't claim Datadog, HashiCorp Vault or
  SOC 2. It's honest, but it isn't summary text, and in a real export it
  would land in the resume with the trap keywords in it. Notes or
  explanations after the summary must be stripped or flagged for the user
  (prompt instruction, output check, or both), with a test.
Also look for gaps beyond ATS, such as cover-letter output and job-fit reads.

## 6. MCP servers and tooling for code quality and coverage
Add development-time MCP servers as in risk-trainer, for example Playwright
(desktop web UI testing) and Semgrep (static analysis). Also consider:
coverage thresholds, `ruff` linting and formatting, `mypy` type checking,
pre-commit hooks, and `pip-audit` for dependency vulnerabilities. The app
runs locally, but these improve quality without changing that.

## 7. Moved
Originally "Further topics to discuss"; now item 11. Numbers are kept
stable so references elsewhere stay valid.

## 8. Live-test narrative generation through an API at no cost
✅ Done for Anthropic, 5 Nov 2026: the owner ran `tests/test_remote_live.py`
with `QV_LIVE_PROVIDERS=anthropic` and `claude-sonnet-5-5` on the synthetic
fixtures, using included API credits with auto-reload off. It passed (5
passed, 2 skipped, 4.32 s): an answer came back within 600 tokens with
thinking off ([ADR-0018](decisions/0018-anthropic-thinking-off.md)), in the
first person, with no preamble and no invented facts. The model appended a
note after the summary; see item 5. How-to: `docs/DEVELOPMENT.md`, "Live test
against a remote provider". Still open: Gemini on Google AI Studio's free
tier (the test already supports `QV_LIVE_PROVIDERS=gemini`), as its own
pull request.

Original scope:
The 13 provider tests use mocked clients; no real API call has ever been
made. Find a no-cost way to run end-to-end tests against a real remote
provider. Options to research (verify current terms before relying on any):
- A free tier from one of the three supported providers, such as Google
  AI Studio's Gemini API, which has offered free-tier access.
- Free tiers or free models on services with OpenAI-compatible APIs, which
  might work through the existing `openai` provider with a custom base URL.
  Check whether `questvector/core/llm.py` supports a base-URL override.
Constraints: no payment method on file if it can be avoided, stay within
free-tier rate limits, and send only synthetic test data, never the real
dossier, since free tiers may use inputs for training. Deliverable: an opt-in
live test (skipped by default, for example behind an environment variable)
and a short how-to.

Follow-up found 4 Nov 2026, not yet built: a vault keeps the model it was
set up with, so a vault set up with a retired default (such as
`gemini-2.0-flash`, shut down 1 Jun 2026) keeps sending it. Consider a
one-line `qv` warning when the stored model is a known-retired ID. For now
it is documented in `docs/DEVELOPMENT.md` and the CHANGELOG. Item 18's
weekly check is the owner-facing counterpart: it flags a retired default
before users hit it.

## 9. Install and configure a local LLM (Ollama) for learning and testing
Partly done 20 Oct 2026 ([ADR-0012](decisions/0012-ollama-thinking-off.md)):
Ollama 0.40.6 installed with llama3.1:8b, qwen3.5:9b-q4_K_M, and
gemma4:12b-it-q4_K_M, compared on synthetic data. gemma4 had no invented
facts in 5 runs; the other two invented facts in 3 of 5. The opt-in live
test and its synthetic fixtures are in `tests/`, with a how-to in
`docs/DEVELOPMENT.md`. The live runs found three bugs, now fixed:
- A slow response raised a raw `TimeoutError`.
- A missing model was reported as an unreachable server.
- Thinking models spent the whole token limit reasoning and returned
  nothing. Thinking is now switched off.

Done 27 Oct 2026: the owner ran narrative generation on the real dossier,
and `DEFAULT_OLLAMA_MODEL` changed from llama3.1 to gemma4:12b-it-q4_K_M,
on ADR-0012's comparison and that run.

Follow-ups found in the PR #7 review (20 Oct 2026), not yet fixed:
- **Connection reset mid-response.** If the Ollama server stops partway
  through a reply, `http.client.RemoteDisconnected` (an `OSError`, not a
  `URLError`) escapes `OllamaNarrativeGenerator.generate` as a raw
  traceback, the same class of bug as the timeout. Wrap it in `LLMError`
  and add a test.
- **`qv vault set-key` resets the timeout.** Running it again without
  `--timeout` sets `llm_timeout` back to the default, as `--host` already
  does for the host. Decide whether unset flags should keep the stored
  values, and document the behavior either way.
- **Desktop prompt omits the template's tone.** `qv export --narrative`
  passes the template's `tone_style` to `build_narrative_prompt`; the
  desktop app's Generate Narrative doesn't. Make the two build the same
  prompt, with a test. **Still open on 23 Dec 2026, not fixed in item 22:** the
  desktop's prompt still omits the tone, so a summary made in the window comes
  from a different prompt than `qv export --narrative`. The item 22
  measurements (`scripts/measure_combined_claims.py`) use the CLI's tone,
  `executive-tactical`, so they describe the CLI's prompt.

Set up Ollama on the Mac and choose a model that suits this project: drafting
a short, accurate resume summary from dossier text. Goals:
- Learn how a local model is installed, pulled, served, and called.
- Pick a model size the machine's memory can run comfortably; compare two or
  three candidates on the same prompt for accuracy and invented facts.
- Configure QuestVector with `qv vault set-key --provider ollama`, then run
  narrative generation end to end with the real dossier, which never leaves
  the machine.
- Add an opt-in live test against the local server and document the setup.
This becomes the zero-cost, fully private path for real testing, and is the
fourth provider's first real-world use.

## 10. Documentation, decisions log, PRD, and changelog
✅ Complete 15 Oct 2026. The owner reviewed the PRD on 23 Dec 2026 (version 0.4), so it no longer awaits owner review.
Bring the project's written record up to the standard used for risk-trainer,
whose PRD and status docs live in the Applying for Jobs project
(`claude/risk-trainer-prd.md`, `claude/risk-trainer-status.md`) and can serve
as models.
- **PRD.** ✅ First draft 15 Oct 2026: `docs/PRD.md` (version 0.1, for owner
  review). Original scope: write a product requirements document: problem, target user,
  goals and non-goals (including the local-only distribution policy), feature
  requirements with acceptance criteria, and open questions. Reconcile it with
  the original design spec and `docs/QuestVector_Spec.pdf` so the three don't
  contradict each other.
- **Decisions log.** ✅ Done 15 Oct 2026: `docs/decisions/` holds ten records.
  Original scope: start `docs/decisions/` with short architecture decision
  records. Backfill the decisions already made: local-only with no hosted
  service; the AES-256-GCM vault; the reconciled template schema; the
  data-driven provider registry; Ollama over plain HTTP with no SDK; the G-Force
  formula defined independently of the spec; templates validated in full
  rather than by diff in CI; results in the run summary rather than a PR comment.
- **Changelog.** ✅ Done 15 Oct 2026. Original scope: add `CHANGELOG.md` in the Keep a Changelog format, tied to
  `questvector.__version__`, with backfilled entries from the git history and
  a convention for keeping it current on every merge.
- **Documentation review.** ✅ Done 15 Oct 2026: README, contributing guide,
  issue templates, and dev extras fixed; `docs/DEVELOPMENT.md` added; every
  Quickstart command run and confirmed working. A separate user guide was not
  needed yet; the README's dossier section covers it. Original scope: check the README, contributing guide, spec, and
  module docstrings against the code; consider a `docs/` index, a user guide
  separate from the README, and a developer setup guide.

## 11. Further topics to discuss
- ✅ Done 28 Oct 2026 ([ADR-0014](decisions/0014-github-releases.md)):
  release and versioning: tagged releases tied to the changelog (item 10),
  and how users get updates without a hosted service. Pushing a `v*` tag
  (owner only) publishes a pre-release on GitHub Releases with the wheel,
  sdist, `SHA256SUMS`, and build provenance; notes come from the changelog.
  First release: 1.1.0.
- ✅ Done 27 Oct 2026 ([ADR-0013](decisions/0013-python-3-14-uv-lock.md)):
  a dependency lock file, so pip-audit (item 2) checks fixed versions
  rather than whatever pip resolves on the day it runs. Adopted with the
  engineering baseline: Python 3.14 only, uv, a committed `uv.lock`
  (7-day cooldown), and CI moved to uv.
- Packaging and install experience across macOS, Windows, and Linux
  (pywebview's platform dependencies; Python 3.14 requirement).
- Privacy documentation: a short threat model for local data and the vault.
- Accuracy of public claims: the README, spec, and resume wording ("142-test
  automated suite," "beta") should stay consistent as this
  changes.
- Remaining issue templates and the contributing guide, now that CI works.
- Whether the Web Cockpit roadmap stays in the README or moves to its own
  document.

## 12. "New things learned" document
QuestVector was the owner's first vibe-coding project, and it introduced
many other practices along the way. Write `docs/LEARNED.md` recording what
was new and what each taught. Walk through it together first: review the
commit history, decisions log, and this backlog to identify what was done
before versus new. Candidate topics: AI-directed development with Gemini and
Claude, Python packaging and optional extras, encrypted storage and key
derivation, GitHub Actions, Dependabot, ADRs, Keep a Changelog, and local LLMs.
Useful as interview material and for the instructor pivot.

## 13. Vault hardening
✅ Done 28 Oct 2026 ([ADR-0015](decisions/0015-pbkdf2-1m-iterations-vault-v2.md)):
PBKDF2-HMAC-SHA256 at 1,000,000 iterations (Argon2id considered, not chosen);
vault format 2 stores the KDF name, iterations, and salt and authenticates
them; format 1 vaults open and upgrade on next save; atomic owner-only
saves; a new vault refuses an empty passphrase and the CLI asks for it
twice; `tests/test_secrets_never_leak.py` covers output, errors, logs,
bundles, and the vault file, and SDK error messages are now redacted.
Passphrase entry was already `getpass` only (no flag or environment
variable). The desktop confirmation field is left for item 15.

Separate from the broader vault review in item 1.
- Raise key derivation to current OWASP guidance: PBKDF2-HMAC-SHA256 at
  600,000 iterations or more (now 390,000), or move to scrypt or Argon2.
  Record the choice as a new ADR.
- Store the KDF parameters in the vault file so future changes don't break
  old vaults, and re-encrypt older vaults on next save without re-entering
  keys (PRD R17).
- Add a test confirming keys never appear in command output, error messages,
  or exported bundles.
- Review how the passphrase is entered (no echo, no shell history) and what
  happens on Windows, where file permissions are best-effort.

## 14. Discuss desktop-style use hosted on AWS
Discussion item, not yet a decision. Explore running QuestVector on AWS so it
can be used from any device rather than only from a local install.

**Decided 28 Oct 2026:** the self-host cloud kit isn't pursued for
less-technical users. The browser app (item 16,
[ADR-0016](decisions/0016-browser-app-static-pages.md)) serves them. A
private deployment for the owner stays open for discussion.

**Conflicts with an accepted decision.** ADR-0001 says nothing is hosted or
published externally, ever, and the README and spec repeat it. Any hosted
option needs a new ADR that supersedes or narrows ADR-0001, and the README,
spec, and PRD non-goals updated to match.

Options to compare:
- **Private, single-user deployment in the owner's own AWS account.** The
  closest fit to the local-first intent: the owner is still the only person
  with the data. Variants:
  - The existing desktop web UI served as a web app (Lambda behind
    CloudFront, as in risk-trainer), with the Python bridge calls becoming
    API calls.
  - The desktop app itself on a cloud desktop (an EC2 instance with remote
    display, or Amazon WorkSpaces). Least code change; likely not free.
- **Self-host kit for other users.** Terraform others deploy into their own
  AWS accounts, so each user keeps their own data. Keeps the spirit of
  ADR-0001 (no shared service holding anyone else's data).
- **Shared multi-user service.** Accounts, tenant isolation, and holding
  other people's career data. The largest change in scope, risk, and cost;
  likely out of scope.

Questions to settle:
- **Data storage.** Where the dossier and bundles live (S3 with encryption),
  and whether a user can still edit plain Markdown files.
- **Secrets.** The vault's replacement: SSM Parameter Store SecureString or
  Secrets Manager, and whether the passphrase model still applies.
- **Authentication.** Even a single-user deployment needs sign-in so the
  dossier isn't public.
- **Local AI.** Ollama needs compute that the always-free tier doesn't
  provide, so the $0 local-model path (item 9) would stay desktop-only.
- **Cost.** Can it stay at $0 within always-free limits, as risk-trainer
  does? Verify current AWS free-tier terms before deciding.
- **Security baseline.** Reuse risk-trainer's controls: least-privilege IAM,
  OIDC deploys with an approval gate, WAF and rate limits, budget alarms.

Related: the browser-only app is item 16
([ADR-0016](decisions/0016-browser-app-static-pages.md); evidence in
[`docs/spikes/2026-10-browser-pyodide.md`](spikes/2026-10-browser-pyodide.md)).

Career relevance: an AWS-hosted variant would show AWS architecture,
Terraform, and security design on a second project, alongside risk-trainer.

## 15. UI/UX consistency with risk-trainer
Review the desktop app's interface so it is consistent with risk-trainer and
offers comparable features, adapted to a desktop app rather than a website.

**Design base (29 Oct 2026, [ADR-0017](decisions/0017-bearing-quest-design-base.md)):**
QuestVector uses the Bearing Quest design system as its shared base (color
tokens, fonts, logo, accent and data-color rules, contrast test) and keeps
the Flight Deck instrument-panel motif. Its accent is Horizon blue
(`qv-accent`), chosen 29 Oct 2026.

The tokens, logos and screens are in [`docs/design.md`](design.md).

Before any UI code:
1. Choose QuestVector's accent and contrast-check it in both themes.
   **Chosen 29 Oct 2026:** Horizon blue, `#1F68A8` light and `#7DB8F0`
   dark, checked by hand against the tokens (all pass AA; ratios in
   ADR-0017). The automated contrast test is pending; it comes with the
   first UI pull request (step 4).
2. Build a screens mockup from the design system, before the item 16
   phase (c) app shell. **Done 29 Oct 2026:** the five screens are in
   `docs/design/mockups/`.
3. The desktop (pywebview) window and the browser app share one
   stylesheet.
4. The first UI pull request adds the token contrast test (WCAG 2.2 AA;
   3:1 for focus rings and control outlines) and the CSS custom properties
   generated from `docs/design/tokens.json`.

**Applies to both apps (28 Oct 2026):** this UI work covers the desktop app
and the browser app (item 16). Build it once where the two can share the
interface.

Starting facts (quick scan, 16 Oct): the interface is about 550 lines of
plain HTML, CSS, and JavaScript in `questvector/desktop/web/`, themed as the
"Tactical Ops Flight Deck" HUD. It already loads no external scripts or
inline scripts. It has one ARIA attribute, no visible focus styles, no
responsive layout rules, and no light/dark handling.

Compare against risk-trainer's PRD requirements and look:
- **Accessibility:** WCAG 2.2 AA target, labels on every input, visible
  focus, keyboard-only use, color never the only signal. The G-Force gauge
  and alert colors need a text equivalent.
- **Layout:** usable at small window sizes (risk-trainer targets 360 px).
  *Note, 23 Dec 2026:* the 360 px figure came from risk-trainer. QuestVector
  doesn't plan mobile (PRD G8), so the UI plan picks the minimum window size
  instead.
- **Help and reference content:** risk-trainer has About, Privacy, and a
  reference page. QuestVector equivalents: a short first-run explanation, a
  page explaining the score (PRD R5), the dossier format, and a privacy page
  stating what stays local and what a remote AI provider receives (PRD R13).
- **Result presentation:** risk-trainer's debrief explains each result.
  Apply the same to a match: why each category scored as it did, which
  keywords matched, and what to add to the dossier.
- **Errors:** plain-language messages; no stack traces shown.
- **Vault passphrase confirmation (added 28 Oct, item 13):** the Vault panel
  has one passphrase field, so creating a vault from the desktop app can't
  catch a typo; `qv vault set-key` asks twice. Add a confirmation field
  shown only when the workspace has no vault yet. An empty passphrase is
  already refused for a new vault, from both the CLI and the desktop.
- **Content Security Policy:** risk-trainer enforces a strict CSP with no
  inline scripts; set the same in `index.html`. **Done 25 Nov 2026 for the
  current window** ([ADR-0029](decisions/0029-desktop-text-only-csp-bundle-names.md)):
  a strict meta-tag CSP, and the page renders data as text. The redesign
  keeps both.
- **Visual identity:** decided 16 Oct: keep the Flight Deck look, and share
  conventions with risk-trainer where they make sense (accessibility,
  layout behavior, help pages, error handling, CSP), not its visual design.
  Updated 29 Oct by [ADR-0017](decisions/0017-bearing-quest-design-base.md):
  the Flight Deck motif now sits on the Bearing Quest base.
- **Terminology:** Decided 29 Oct 2026: themed labels (Sync-AST, G-Force,
  Vault, mission template), chosen after the screens mockup.

Needs risk-trainer's front-end code (templates and CSS), not just its PRD,
for a side-by-side comparison. Pairs with PRD R19 (Playwright tests for each
tab) and backlog item 6.

README: when this work makes the GUI usable, add the screenshots described in item 20.

**Carried over from item 5 (27 Nov 2026):** put the AI summary into the desktop
resume export. Today `Api.export_bundle` takes no narrative and the window's
"Generate Narrative" only shows the result, so a desktop resume has no summary
(the CLI's `--narrative` does). When it is added, the bridge should re-run the
output check ([ADR-0032](decisions/0032-summary-guardrails-resume-export-file-check.md))
on whatever text the page passes in, against the dossier text it would send.

**Found 1 Dec 2026 (item 1):** `questvector/config.py` (`ThemeTokens`) and
`questvector/desktop/web/style.css` hard-code the hex colours, while
[ADR-0017](decisions/0017-bearing-quest-design-base.md) says colours come from
`docs/design/tokens.json` and are never pasted into stylesheets. Decide whether
to generate both from the tokens or amend the ADR.

## 16. Browser-only app
Decided 28 Oct 2026 ([ADR-0016](decisions/0016-browser-app-static-pages.md)):
a browser app for less-technical users who can't install software. It's
static files on this repository's GitHub Pages site, running the existing
Python core in Pyodide, with data kept in the browser. The desktop app and
CLI continue. Requirements: PRD §5.9, R22–R28. Evidence and measurements:
[`docs/spikes/2026-10-browser-pyodide.md`](spikes/2026-10-browser-pyodide.md).

Work in phases, one pull request each:
- **(a) pywebview becomes a desktop extra.** Today it's a hard dependency,
  and its sdist-only dependency `proxy-tools` blocks a normal micropip
  install. Move it to an extra (for example `desktop`), and update the
  install docs and how `qv` starts the desktop app. Needs an ADR.
- **(b) Core API for the browser.**
  - Bytes-in/bytes-out variants of export and the vault functions, next to
    the path-based ones.
  - A pluggable key-derivation function and cipher for the vault, so the
    browser can use WebCrypto (R24) with the vault format unchanged.
- **(c) App shell and storage adapter.**
  - The page, Pyodide in a Web Worker (R22), and export libraries loaded on
    demand (R25).
  - The storage adapter: folder access on Chromium; upload, download and
    browser-private storage elsewhere; persistent storage and backup prompts
    (R23).
  - Pinned, self-hosted, hash-checked assets (R27) and the strict CSP (R26).
  - The look: see item 15 ([ADR-0017](decisions/0017-bearing-quest-design-base.md)).
- **(d) Pyodide CI job.**
  - Run the test suite under Pyodide, on Pyodide's own package versions.
  - It's a new required check under ADR-0011: update
    `.github/rulesets/main.json` in the same pull request, and re-apply the
    ruleset after merging.
- **(e) Deploy to GitHub Pages.**
  - A tag-only workflow, on the same `v*` tags as releases, with the same
    checks as `release.yml`.
  - Check whether Pages compresses `application/wasm`.
  - Add the frame check that refuses to render inside a frame. It's a
    guardrail, not a control (ADR-0016).
  - Update `SECURITY.md` when the site goes live, putting the site in scope
    for reports.
  - README: item 20's screenshots and diagram update.
  - Owner's manual steps:
    1. In the repository settings, set the Pages source to **GitHub
       Actions**.
    2. Limit the `github-pages` deployment environment to `v*` tags.
- **(f) AI in the browser, after item 8.** A browser transport for the
  providers, added through the registry, and the browser vault with
  WebCrypto (R24, R28).

Not measured yet, and worth checking before or during phase (c): first-load
time on slower machines and slow connections, and Edge. Mobile browsers are
not planned (PRD G8).

## 17. Pull request template
Decided 3 Nov 2026 (owner): QuestVector adopts the base pull request
template, `.github/pull_request_template.md`, from the Personal Software
Projects engineering standards.

Done (owner decision, 12 Nov 2026): the base template is in
`.github/pull_request_template.md`, unchanged, and `AGENTS.md` tells agents
to fill in every section of it, in order, in the pull request body, because
`gh pr create --body` skips the template.

Remaining work:
- Tailor `.github/pull_request_template.md` for QuestVector:
  - **Decision records:** which ADRs the change relies on, and which it
    changes or supersedes.
  - **ADR-0001 check:** nothing is published externally beyond what ADR-0014
    (GitHub Releases) and ADR-0016 (the GitHub Pages browser app) allow.
  - **Vault and keys:** any change to the vault, encryption, or key handling.
  - **Live AI testing:** which LLM providers were tested live, and with what
    data. Synthetic data only, unless the owner says otherwise.
  - No deploy section.
- Record the change in `CHANGELOG.md`. Add an ADR only if the tailoring
  makes a design choice worth recording.

## 18. Scheduled checks: weekly retired-model check and daily dependency audit
Two scheduled GitHub Actions checks that tell the owner about a problem
before a pull request trips over it. Each is its own workflow and its own
pull request. Item 8's default-model update merged in PR #26 (5 Nov 2026,
f2e5c6b), so both parts can be built now.

GitHub disables scheduled workflows in a public repository after 60 days
without repository activity. If that happens to either check, re-enable it
from the Actions tab.

### Weekly check for retired default models
✅ Done 26 Nov 2026 as `model-check-weekly.yml` and
`scripts/check_default_models.py`
([ADR-0031](decisions/0031-weekly-default-model-check.md), PRD R29). The
60-day note above still applies.

Decided 4 Nov 2026 (owner). A provider can deprecate or
shut down a default model with little notice: when checked on 4 Nov 2026,
the Gemini default had been shut down since 1 Jun 2026, and the Anthropic
default was due to retire within the month. This check tells the owner
ahead of time; item 8's planned retired-model warning tells a user at run
time. They do different jobs, and both are wanted.

What it runs on:
- A GitHub Actions workflow on a weekly schedule, plus `workflow_dispatch`
  to run it by hand. Never on pull requests, so it isn't a required check
  and `.github/rulesets/main.json` doesn't change (ADR-0011).
- **ADR-0001 check:** ADR-0001 is about what the app does, and the app
  still makes no new network calls. CI already uses the network (setup-uv,
  pip-audit), so a CI-only job that reads public web pages is allowed.

What it checks and does:
- Reads the three providers' official deprecation pages, the ones listed in
  `docs/DEVELOPMENT.md` under "Default models for remote providers", and
  checks each default model ID in `questvector/core/llm.py`.
- If a default is listed as deprecated or shut down, it opens a GitHub
  issue, or updates the open one, with the model, the date, and the source
  link.
- If it can't fetch or read a page, it opens an issue saying so, rather
  than passing quietly.
- No API keys. Permissions: `contents: read` and `issues: write` only.
  Actions pinned to commit SHAs (`tests/test_workflows.py` enforces this),
  `ubuntu-24.04`, and a job timeout.

### Daily dependency audit
✅ Done 15 Nov 2026 as `pip-audit-daily.yml`
([ADR-0022](decisions/0022-scheduled-audit-scorecard-and-claude-review.md)),
with setup-uv's cache off. The weekly deprecation check above is done too.

Decided 5 Nov 2026 (owner). A new advisory against a locked version shows up
as a failed scheduled run, which GitHub emails to the owner, before an
unrelated pull request trips over it in the required `pip-audit` check.

- Its own workflow file: a daily schedule on `main`, plus `workflow_dispatch`
  to run it by hand. Never on pull requests, so it isn't a required check
  and `.github/rulesets/main.json` doesn't change (ADR-0011).
- Runs the same pip-audit command as the `pip-audit` job in
  `.github/workflows/security.yml` (the `uv export` of the locked
  dependencies, then `pip-audit --strict --disable-pip --no-deps`), so the
  two agree. Its job name differs from that required check's.
- Permissions: `contents: read` only. The cron time is off the hour, since
  scheduled runs on the hour are delayed or dropped under load. Actions
  pinned to commit SHAs, `ubuntu-24.04`, and `timeout-minutes`.
- A test in `tests/test_workflows.py` checks the schedule, the permissions,
  and that there is no `pull_request` trigger.
- Patterns to read in the build PR's plan: BearingQuest/risk-trainer PR #52
  and BearingQuest/XGeneratePosts PR #10.

## 19. SBOM on each release
✅ Done (built in #44, [ADR-0023](decisions/0023-ruff-strict-mypy-make-hooks-sbom.md)). Decided 5 Nov 2026 (owner). Each release carries a software bill of
materials for the locked runtime dependencies, so a user or auditor can see
what a release contains without installing it.

- A CycloneDX 1.5 SBOM, generated in `release.yml`'s `build` job (read-only,
  `contents: read`) with `uv export --format cyclonedx1.5 --no-dev --frozen`.
  It is attached to the GitHub Release with the wheel, sdist and `SHA256SUMS`
  before the draft is published, so it is part of the immutable release
  (ADR-0014). `release.yml` attests the wheel, the sdist and the SBOM;
  `SHA256SUMS` lists all three but is not attested itself.
- **Experimental in uv.** uv 0.13.1 warns that the format may change;
  `--preview-features sbom-export` acknowledges that. Fallback if it breaks:
  `cyclonedx-py`. The build PR adds an ADR recording the preview status and
  the fallback.
- A test that the SBOM lists the runtime packages and none of the dev-only
  ones (pytest, pytest-cov, mypy, pyflakes, pip-audit).
- Checked 12 Nov 2026 on `main` at 49b160c with uv 0.13.1: the export gives
  CycloneDX 1.5, root component `questvector`, 23 components, and none of
  those dev tools.
- **Open question for the build plan**: whether the optional AI-provider
  extras belong in the SBOM. Answered by ADR-0023: yes, the SBOM includes the
  AI extras (`--all-extras --no-dev`), because the wheel can install them.
- GitHub's dependency graph "Export SBOM" (SPDX) stays available on demand.

## 20. README visuals for the GUI
Decided 22 Nov 2026 (owner). The README's demo is a terminal GIF of the CLI
(`docs/readme/demo.gif`, PR #51), because the desktop interface is due to be
replaced (item 15). Once the GUI is usable, the README shows it too, alongside
the CLI demo, not instead of it.

When: in the pull request that makes the GUI usable (the owner decides which):
the item 15 UI pull request that ships the redesigned desktop window, or item
16 phase (e) if the browser app goes live first. Repeat for the other one when
it lands.

What:
- A light and dark screenshot pair of the real app, not the mockups in
  `docs/design/mockups/`, shown through `<picture>` with an `<img>` fallback
  and alt text, with the files in `docs/readme/` (engineering standards,
  "README presentation"). The CLI GIF and its tape stay.
- Synthetic data only: the fixture dossier in `tests/fixtures/live_narrative/`;
  no vault, no keys, no network, nothing from `~/career-workspace`.
- A committed screenshot script writes the pair. The owner runs it in a plain
  Terminal after reading it, because the sandbox can't start a browser on macOS
  (AGENTS.md). Any new tool it needs, for example Playwright, is proposed in
  that pull request's plan with its cost and a decision record.
- An AGENTS.md rule, with a test: a pull request that changes a screen the
  README shows re-runs the script in the same pull request.
- `tests/test_readme.py` already checks alt text, image sources, `<picture>`
  fallbacks, unused files and the 5 MB cap; no change expected.
- When the browser app goes live, the README's Mermaid diagram also shows the
  GitHub Pages site and that data stays in the browser.
- The owner checks the README in GitHub's light and dark themes before merging.

## 21. Cover letters and job-fit reads
Split from item 5 (27 Nov 2026, owner decision): item 5 built the summary
guardrails, the resume style and the file check; the rest of its "gaps beyond
ATS" stays open.
- **Cover-letter output.** Same guardrails as the summary ([ADR-0032](decisions/0032-summary-guardrails-resume-export-file-check.md)):
  only facts in the dossier text that was sent, a check before anything is
  shown or exported, flags that never block. Decide what goes to a provider
  (PRD R13).
- **Job-fit reads** beyond the G-Force score (PRD section 9, out of scope until
  decided).

## 22. Findings from the comparison test (4 Dec 2026)
From the item 1 exit-condition test
([results](validation/2026-12-comparison.md)); it failed C3. Three parts, decided
together where noted. **Status, 26 Dec 2026: done. Parts 1 and 3 built
([ADR-0036](decisions/0036-combined-claim-guard.md)), part 2 done, and the rerun
passed ([results](validation/2026-12-comparison-rerun.md)).**
1. **Combined-claim check for summaries.** Built 23 Dec 2026 (ADR-0036), both
   ways: a stricter prompt (each claim from one excerpt, no invented cause,
   no invented "part of", excerpts labelled `[E1]`, `[E2]` ...) and a
   `combined_claim` flag for a claim whose distinctive words are not together
   in any one dossier line. Flags still never block. The measuring script
   `scripts/measure_combined_claims.py` and the synthetic fixtures in
   `tests/fixtures/combined_claims` score it; one fixture is a holdout.
   **After-runs, December 2026** (scored by Claude with the owner's rules, not independently checked; synthetic data, `gemma4:12b-it-q4_K_M`,
   30 summaries per prompt, 20 tuning and 10 holdout): summaries with a joined-fact
   error went from **20 of 30** (baseline: tuning 15 of 20, holdout 5 of 10) to
   **0 of 30** with the final prompt (holdout 0 of 10), with 0 flags and 0 label leaks.
   The first new prompt also had 0 of 30 but 12 of 30 ran past 4 sentences (the longest
   11), so a length rule (3 or 4 sentences, leave the rest out) was added; with it, 2 of
   30 ran past 4, both 5. 0 in 30 is not proof of zero (the true rate could still be
   about 10%), on one local model only. The check alone, over the old-prompt summaries:
   tuning 15 of 15 flagged, 0.70 wrong flags per summary, worst 2 (designed on these, so
   not its accuracy); **holdout 4 of 5 flagged, 1.4 wrong flags per summary, worst 4,
   over the limit of 1 and 2**: the check is noisy on looser writing, and the prompt does
   most of the work. Cost: summaries stay close to the dossier's wording and read more
   plainly. The bar for moving on (at most 1 summary in 30 with a joined-fact error, and
   the check flags it) is met by the prompt; the check had nothing to flag.
   **Rerun 26 Dec 2026: passed** C1 to C4 with the same criteria, 5 of 5 summaries
   with zero errors and 0 flags ([results](validation/2026-12-comparison-rerun.md)).
   The item 1 exit condition is met and PRD R14 is Built.
2. **"stakeholders" reported missing in 3 of 5 jobs.** **Done 23 Dec 2026, no
   code change.** The owner checked: the phrase was missing from the owner's
   dossier, not from the matcher, and the owner has added it.
3. **Plural from one.** Built 23 Dec 2026 as a prompt rule only (ADR-0036):
   one event stays one event. The check doesn't look for it (a plural of one
   event is an accepted miss), so the after-run is where it is measured.

## 23. Windows in CI
Decided 23 Dec 2026. Run the test suite on a Windows runner, so the PRD's
Windows claim (section 6, Portability) rests on a test and not on a promise.
Today CI runs only on `ubuntu-24.04`. The plan must cover:
- **The runner image,** pinned to a named version, as the Linux job is.
- **Dependencies:** whether every locked dependency installs on Windows with
  Python 3.14 (wheels exist, or a build step is needed), with `uv sync --locked`.
- **Tests that assume Unix:** file permissions (the vault's owner-only mode),
  file locks, and shell scripts. Each one is fixed, or skipped on Windows
  with the reason in the skip message.
- **A new required check** in `.github/rulesets/main.json`, which
  `tests/test_workflows.py` checks by name. The owner re-applies the ruleset
  after the merge ([ADR-0011](decisions/0011-github-security-baseline.md)), and
  the pull request says so.
- **The stale comment** "16 SDK tests" in `.github/workflows/tests.yml` is
  fixed in the same pull request (it is 30).

When it is green, the PRD and README may say Windows "has passed automated
testing only, with no real user use", and nothing stronger.

## 24. Resume format rules a mission template can change
Decided 23 Dec 2026; not needed for the first full release (PRD R9, section 7).
The ATS rules for the resume style are fixed today. Before building, settle:
- **Which rules a template may change.**
- **Which rules stay fixed,** so a resume still parses and passes
  `qv check-export` whatever the template says.

## 25. Send the bullets that match the job
Decided 26 Dec 2026; before the first full release (PRD R31, section 7). Found
in the comparison test rerun ([results](validation/2026-12-comparison-rerun.md)):
in 2 of 5 jobs the summary was accurate but missed the job's main subject.
`dossier_context_for_prompt` (`questvector/core/llm.py`) sends the first 20
capability bullets in file order (`NARRATIVE_CAPABILITIES_SENT`), whatever the
posting asks for. Before building, settle:
- **How bullets are ranked.** Standard library only, reusing the matcher's
  normalization (`normalize_text`, ADR-0027).
- **Ties, and postings that match little.** What is sent when few or no
  bullets match.
- **The limit of 20.** Whether it stays, and why.

Constraints:
- What is sent must still be exactly what the preview shows
  ([ADR-0034](decisions/0034-show-and-confirm-what-is-sent.md)) and what the
  output check compares against.
- It changes what the model sees, so the
  [ADR-0036](decisions/0036-combined-claim-guard.md) measurements and the
  comparison test must be run again afterward.
- Chronology, Impact and `Contact.md` are still never sent.

**Stage 1 done (26 Dec 2026): C chosen; stage 2 still to build.** Stage 1 only
measured: `scripts/measure_bullet_choice.py` scored the first 20 bullets (today),
a word match (B) and a first model request that returns the numbers of the best
20 (C) on made-up dossiers, with answer keys written before any selection code
([results](validation/2026-12-bullet-choice.md)). By the rule set in advance, C
wins: on the holdout it beat B by 12.5 points against a bar of 10, with its
worst run no worse than B on every holdout posting, and both beat the baseline
on every posting. The limits are in the results file: synthetic data, postings
that closely echo the bullets, one tidy section per subject, one local model,
and a small lead. Nothing under `questvector/` changed in stage 1. The
questions above are answered for stage 2 as measured: B ranks by shared words,
rarer words counting more, with ties and leftover places in file order; the
limit stays 20, the only size tested.

**Owner decision for stage 2 (26 Dec 2026).** C when the AI provider is local
(`llm.is_remote` is false), with B as the fallback; B only for every remote
provider, including Ollama on another machine, so no more than 20 bullets ever
leave the owner's Mac. Stage 2 records this in an ADR and settles the rest
there: what counts as the fallback (a failed request, an answer with no usable
numbers, a partial answer topped up by B as measured), and how the preview and
the output check show which rule chose the bullets. Not built in the stage 1
pull request. Stage 2 should follow item 26, because C's first request sends
every bullet and needs an explicit context window.

**Stage 2 built (27 Dec 2026, [ADR-0038](decisions/0038-choose-the-bullets-sent.md)).
Retests open.** `questvector/core/bullet_choice.py` holds the stage 1 selection
code and C's two prompts unchanged (`selection_version` `bfda9c224bae`,
`prompt_version` `3d1aea68323c`, pinned by a test). A dossier of 20 bullets or
fewer is sent whole, as before. A longer one has 20 chosen: by the local model
(C, with word match filling any gap and as the fallback) when the host is a
loopback Ollama, by word match only for every remote provider, so no more than 20
bullets leave the Mac. `qv export` and the desktop window call the same function,
and both say which rule chose. The same change stops Ollama requests to a loopback
host from going through a proxy (ADR-0038).

**Pass bar for the stage 2 measurement.** Written on 27 Dec 2026, before any run
of it. Run `scripts/measure_bullet_choice.py --app-path` (the full path: choose,
then summarize, on the 120-bullet dossiers in `tests/fixtures/bullet_choice`) for
4 runs of each of its 8 postings: 32 summaries. The bar is:
- at most 1 of the 32 has a joined-fact error, and
- at least 30 of the 32 cover the posting's main subject as written in that
  posting's answer key (`subject`).

Scoring happens outside the session that builds this, and the bar is not changed
after a result is seen. The ADR-0036 measurement on `tests/fixtures/combined_claims`
is not rerun for this: those dossiers have exactly 20 bullets, so their prompts do
not change.

**The 32-summary measurement passed (27 Dec 2026, commit 75d3e42, run by the owner;
[results](validation/2026-12-bullet-choice-summaries.md)).** 0 of 32 had a
joined-fact error (main 0 of 16, holdout 0 of 16; the bar was at most 1) and 32 of
32 covered the posting's main subject (the bar was at least 30). Scored by Claude
with the owner's rules, not independently checked; 0 of 32 leaves a true rate of up
to about 9% at 95% confidence. The model chose all 20 bullets in every run. The
bar did not cover one defect it found: 2 of 32 summaries have a garbled sentence
(item 27).

**Comparison test run 27 Dec 2026: failed C3**
([results](validation/2026-12-comparison-final.md)). The bullet choice itself did
its job (C5 passed). The failure is item 29. PRD R31 stays Partly built until the
test passes.

## 26. Give Ollama a context window and refuse a prompt that won't fit
✅ Done 26 Dec 2026 ([ADR-0037](decisions/0037-ollama-context-window.md)). Found
while measuring item 25; the bullet choice test
([results](validation/2026-12-bullet-choice.md)) set `num_ctx` on its own
requests, but the app did not: `OllamaNarrativeGenerator`
(`questvector/core/llm.py`) sent `options: {"num_predict": 600}` and nothing
else, so the server's own default window applied.

Evidence:
- The owner's Ollama reports a default window of 4,096 tokens. (Ollama's
  documentation says the default depends on memory: 4k below 24 GiB of VRAM,
  32k from 24 to 48 GiB.)
- The owner's longest real posting plus 20 bullets measured 3,074 tokens before
  the fixed instructions. The system prompt (1,532 characters) and the
  instruction text (about 650 characters) add roughly 500 tokens, and the reply
  keeps up to 600 more, so that posting would need about 4,200 tokens by this
  estimate, over 4,096.
- What Ollama does with a prompt longer than the window differs by version. On
  Ollama 0.40.25 it refuses the prompt with an error and no text (the owner sent
  about 9,000 words with `num_ctx` 2048 on 26 Dec 2026). Other versions were not
  tested and are reported to cut the prompt silently, so the summary would be
  written from partial text.
- `prompt_eval_count` already includes `prompt_eval_cached_count`: a repeated
  prompt in the saved results shows 2556 with 0 cached, then 2556 with 2555
  cached. `check_not_cut` in `scripts/measure_bullet_choice.py` added the cached
  tokens again; it no longer does. The saved results do not change.

Built:
- `num_ctx` 16384 on every Ollama request, from one constant
  (`OLLAMA_NUM_CTX`); no setting.
- Before sending, an upper-bound token estimate of the prompt plus the reply's
  room (600 tokens) is checked against the window, both when the request is
  prepared (before the preview and the confirmation) and in the generator, by one
  function. A prompt that won't fit is refused with an error that gives the rough
  size and the limit and says to shorten the posting or export without the AI
  summary. Nothing is sent. Each ASCII digit counts as one token, other ASCII as
  2.5 characters per token and every other character as its UTF-8 bytes.
- Ollama's own refusal of a prompt longer than the window (for example a model
  with a smaller maximum window) is shown with what to do, in the CLI and the
  desktop window.

Not built, by the owner's decision after the 26 Dec 2026 test: a check of the
server's prompt count after the reply, and a check of the window the model
loaded (`/api/ps`). Both were meant to catch a cut prompt, and this Ollama
version refuses instead. An older version could still cut a prompt if the
estimate is too low or the model's own window is smaller; the ADR says so.

Constraints, kept:
- The prompt's wording does not change, and what is sent is still exactly what
  the preview shows ([ADR-0034](decisions/0034-show-and-confirm-what-is-sent.md)).
- Remote providers are unaffected.
- Item 25's stage 2 depends on it.

## 27. A garbled sentence in about 1 summary in 16
Found 27 Dec 2026 in the 32-summary measurement of item 25
([results](validation/2026-12-bullet-choice-summaries.md)). 2 of 32 summaries
from the local model (`gemma4:12b-it-q4_K_M`) have a garbled sentence: "I and
owned the renewal ...", "I and added a prediction range ...". The facts are
right, and none of the output checks (ADR-0032, ADR-0036) flags it. It is outside
item 25's bar and did not change that result.

Open questions, nothing decided:
- Whether to detect it (for example a sentence in which "I" is followed by "and"),
  and whether to flag it for review, as the other checks do, or to ask the model
  again.
- Whether it comes from the prompt, the model or both, and whether it happens on
  other models. Only one local model was run.
- It appeared in 2 of 32, so it is a small sample: the true rate is not known.

## 28. Ollama status and memory guidance in the desktop window
Planned. The owner decided on 27 Dec 2026 that this comes after the first full
release, with the redesign (item 15).
- A status that reads ready, not running, or model not downloaded, never by color
  alone, each with what to do: install or start Ollama; for a missing model, the
  exact `ollama pull <model>` command with a copy button and a re-check button. It
  never downloads anything by itself.
- It contacts only the configured host and sends no career data.
- Memory: nothing checks it today. Proposed: compare the size Ollama reports for a
  downloaded model with this machine's memory, and after loading use `/api/ps` to
  say whether part of it runs on the CPU. A warning, never a block. No online size
  lookup (ADR-0001). Not possible before loading for Ollama on another machine.
- To settle: the host and model are in the encrypted vault, so before the
  passphrase is entered only the defaults could be checked.

## 29. Credit work to the right employer, and write less stiffly
Decided 27 Dec 2026 by the owner: one change covering both, before the first full
release (PRD section 7), because both need the same tests run again. Not designed
yet. Points for its plan:
- The synthetic test dossiers name no employers, so they can't show this error;
  they need employers added first.
- The pass bar, written before any run, must count a paragraph that gives the wrong
  impression of where work was done, not only a wrong sentence.
- The owner judges the style on sample summaries before the full measurement.
- The accuracy rules of ADR-0036 stay. The stiff style may partly come from them
  (one fact per sentence); that isn't tested.
- Possible later addition: a warning for dossier bullets that state no role or
  employer.
- Afterward: the 32-summary measurement, then the comparison test.
