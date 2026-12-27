# Development guide

How to set up QuestVector for development, run the checks, and submit a
change. For using QuestVector, see the [README](../README.md); for
contributing a mission template only, see
[CONTRIBUTING_TEMPLATES.md](../CONTRIBUTING_TEMPLATES.md).

## Setup

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/) 0.13.1 or later
([ADR-0013](decisions/0013-python-3-14-uv-lock.md)). On macOS with
Homebrew: `brew install python@3.14 uv`. uv can also download Python 3.14
itself.

```bash
git clone https://github.com/BearingQuest/questvector.git
cd questvector
uv sync --all-extras               # creates .venv from uv.lock
```

`uv sync` installs the exact versions in `uv.lock`, plus the `dev`
dependency group: pytest, mypy, ruff, and the type stubs mypy needs.
`--all-extras` adds the three cloud AI provider SDKs (`[llm]`). Without it,
the 30 tests that patch those SDKs skip with the reason shown; install it to
run every test that runs by default (the live tests are opt-in; see below).
Run commands with `uv run` (for example `uv run qv --version`), or
`source .venv/bin/activate` first. Running the desktop app
(`uv run python -m questvector.desktop.app`) also needs pywebview's platform
dependencies and a display.

### Dependencies and the lock file

`pyproject.toml` holds the version ranges; `uv.lock` pins the exact versions
for every platform. Commit both together. CI runs `uv sync --locked`, which
fails if the lock doesn't match `pyproject.toml`.

```bash
uv add <package>                      # runtime dependency
uv add --optional llm-openai <pkg>    # into an extra
uv add --group dev <package>          # contributor tool
uv lock --upgrade-package <package>   # move one package to its newest allowed version
uv lock --check                       # is the lock current?
```

The lock only takes releases at least 7 days old (`exclude-newer` in
`pyproject.toml`), the same cooldown Dependabot uses. Dependabot opens
weekly pull requests that update `uv.lock`.

The build backend is outside the lock: `[build-system] requires` pins an
exact setuptools version, so release builds are reproducible
([ADR-0014](decisions/0014-github-releases.md)). Dependabot's uv ecosystem
reads `build-system.requires`, so it is expected to propose setuptools bumps
with the same 7-day cooldown; confirm that on its first cycle after
1.1.0. To bump by hand, pick a release at least 7 days old from
[PyPI's release history](https://pypi.org/project/setuptools/#history),
change the pin, and check `uv build` still succeeds with no warnings.

## Checks

Run all of these before opening a pull request:

```bash
uv run pytest                                     # the whole suite; 4 live tests skip unless turned on (30 more skip without [llm])
uv run pytest --cov=questvector                   # fails below 90% line coverage
uv run mypy                                       # strict type check of questvector; expect "no issues found"
uv run ruff check .                               # lint; expect "All checks passed!"
uv run ruff format --check .                      # formatting; `uv run ruff format .` fixes it
uv run qv template validate templates/boilerplate.qv-mission.yaml
```

`make check` runs ruff check, ruff format --check, mypy, pytest with coverage
(`--cov=questvector`, the 90% floor above) and `qv template validate` on every
template under `templates/`, in one go. The floor assumes the full install
(`uv sync --all-extras`): on a minimal install the AI SDK tests skip and
coverage can fall under 90%, as `tests.yml` explains. There is no end-to-end
test target yet.

Every requirement marked Built or Partly built in `docs/PRD.md` is named
(`R12`, for example) in the docstring of at least one test, and
`tests/test_requirements_coverage.py` fails if one isn't. Add the ID to a test
that covers the built part when you mark a requirement built.
The other make targets (`make help` lists them):
- `make audit`: the same pip-audit run as the `pip-audit` job in
  `security.yml` (a test fails if the two drift apart). It writes
  `audit-requirements.txt`, which is ignored by git.
- `make sbom`: a CycloneDX 1.5 SBOM of the locked runtime dependencies and the
  AI extras (never the dev or audit groups) in `dist/sbom.cdx.json`. The
  release workflow runs it too ([ADR-0023](decisions/0023-ruff-strict-mypy-make-hooks-sbom.md)).
- `make hooks`: run **once per clone**. It points git at `.githooks`, whose
  `pre-push` hook scans the commits you are pushing with gitleaks
  (`brew install gitleaks`; the push stops if it isn't installed). CI still
  scans the full history.

The formatting commit from pull request #43 is listed in
`.git-blame-ignore-revs`, so blame doesn't point every line at it. GitHub's
blame view reads that file by itself. To use it locally, once per clone:

```bash
git config blame.ignoreRevsFile .git-blame-ignore-revs
```

Ruff covers everything except `spikes/`, a finished spike kept for the
record. A lint finding is fixed in the code; where a rule is right but the
code is intended, a `# noqa: <rule>` states the reason next to it. Printing
from `questvector/cli.py` and `tests/live_narrative.py` is allowed by
per-file ignores in `pyproject.toml`. Tests start processes only through
`tests/_proc.py`.

What CI runs (`.github/workflows/`). Every job installs with uv from
`uv.lock` on Python 3.14, on `ubuntu-24.04`:
- **Tests** (`tests.yml`), on every pull request and push to `main`:
  pytest with coverage with all extras (90% floor enforced), pytest without
  the AI extras (proves the skip path), and a `ruff and mypy` job: ruff check,
  ruff format --check and mypy.
- **Template validation** (`template-validation.yml`), on every pull
  request and push to `main`.
- **Security** (`security.yml`), on every pull request and push to `main`:
  gitleaks over the git history, Semgrep (run with `uvx`) with the
  `p/default` rules, pip-audit over every package in `uv.lock`, and zizmor
  over the workflows in `.github`. gitleaks and Semgrep findings
  also appear on the repository's Security tab.
- **CodeQL**, through GitHub's default setup (repository settings, not a
  workflow file).
- **Release** (`release.yml`), only when a `v*` tag is pushed; never on a
  pull request. See [Releasing](#releasing).
- **pip-audit (daily)** (`pip-audit-daily.yml`), every day and on demand: the
  same audit as the `pip-audit` job, so a new advisory fails a scheduled run.
- **Scorecard** (`scorecard.yml`), weekly and on push to `main`: OpenSSF
  Scorecard results, published and sent to code scanning.
- **Claude review** (`claude-review.yml`), on pull requests that aren't
  drafts, forks or Dependabot's: inline review comments only. It can't run
  on a pull request that changes its own file
  ([ADR-0022](decisions/0022-scheduled-audit-scorecard-and-claude-review.md)).
- **Model check (weekly)** (`model-check-weekly.yml`), Mondays and on demand:
  reads each remote provider's deprecation page and opens or updates one
  GitHub issue when a default model in `questvector/core/llm.py` is
  deprecated or shut down, or when a page can't be read; the run then fails.
  `scripts/check_default_models.py` does the work and
  `--dry-run` shows what it would do without a token
  ([ADR-0031](decisions/0031-weekly-default-model-check.md)).

Results appear in each run's summary on the pull request's Checks tab. All
of these except Release and the last four are required checks on `main`
([ADR-0011](decisions/0011-github-security-baseline.md)): a pull request
can't merge until they pass, and it merges by squash only.

`tests/test_workflows.py` checks every workflow pins its actions to a
commit SHA with a version comment and checks out with
`persist-credentials: false`, and that `release.yml` keeps its tag-only
trigger, permissions and no cache, and that it creates a draft and never
publishes it; that every permission grant has a comment; that no workflow
expands `${{ }}` inside a `run` script; that `main.json` requires the
agreed checks, zizmor among them, and none of the three workflows above;
that `id-token: write` appears only on the Scorecard, review and release
jobs; and that the review keeps its sandbox override and its one tool.

The ruleset lives in `.github/rulesets/main.json`. Adding or renaming a
required check means editing that file in the same pull request, then
applying it to the live ruleset (the owner runs this; it needs admin
rights):

```bash
gh api repos/BearingQuest/questvector/rulesets --jq '.[] | select(.name=="main") | .id'
gh api -X PUT repos/BearingQuest/questvector/rulesets/<id> --input .github/rulesets/main.json
```

When a pull request renames a required check, the old name never reports,
so that pull request can't merge under the old ruleset. The order is:
1. Wait for the pull request's new checks to pass.
2. Apply the pull request's `main.json` to the live ruleset (from the
   branch, for example `git show origin/<branch>:.github/rulesets/main.json
   | gh api -X PUT repos/BearingQuest/questvector/rulesets/<id> --input -`).
3. Merge the pull request.

Other open pull requests then wait on the new names until rebased.

To run the security scans locally (optional): `semgrep scan --config
p/default --metrics=off`, and the same pip-audit run CI uses:

```bash
uv export --locked --all-extras --all-groups --no-emit-project --no-hashes \
  --format requirements-txt | sed 's/ *;.*//' > audit-requirements.txt
uv run --only-group audit pip-audit --strict --disable-pip --no-deps -r audit-requirements.txt \
  --ignore-vuln CVE-2026-137940
```
The `--ignore-vuln` skips one Pillow advisory that has no fix yet
([ADR-0035](decisions/0035-pip-audit-ignore-pillow-imagemath.md)); it comes out when a fixed
Pillow is locked.
A false positive can be suppressed with an inline
`# nosemgrep: <rule-id>` comment that states the reason.

No test needs a network connection, an API key, or a display. Narrative
generation is tested against simulated providers by default. The live
tests, against a local Ollama server and against remote providers, are
opt-in and skipped otherwise (next sections).

The vault's key derivation takes about 150 ms at its shipped 1,000,000
iterations, so an autouse fixture in `tests/conftest.py` (`fast_kdf`)
lowers the iteration count and the read minimum to 1,000 for every test.
The shipped values in `questvector/core/vault.py` don't change; mark a
test `@pytest.mark.real_kdf` to run it against them (the settings checks,
one real round trip, the range checks, and the format 1 fixtures in
`tests/fixtures/vault/` do). `tests/test_secrets_never_leak.py` checks that
API keys and the passphrase never reach output, errors, logs, bundles, or
the vault file; its markers are plain words, so secret scanners don't flag
them. Keep any new synthetic secrets in that style, with no real provider
prefix.

### Live test against a local Ollama

`tests/test_ollama_live.py` runs narrative generation end to end through
QuestVector's Ollama provider, on the synthetic dossier and job description
in `tests/fixtures/live_narrative/` (shared with the remote live test).
Nothing leaves the machine. It checks that a non-empty narrative comes back
without an error; it doesn't check accuracy (backlog item 5). It prints the
narrative, shown when pytest runs with `-s`. `answer_key.json` in the same
folder lists the allowed facts and the three trap keywords (Datadog,
HashiCorp Vault, SOC 2: in the job description, not the dossier) for scoring
that output by hand.

1. Install Ollama from [ollama.com](https://ollama.com/download) and start
   it (the app, or `ollama serve`).
2. Pull a model, for example the default, `ollama pull gemma4:12b-it-q4_K_M`
   (about an 8 GB download).
3. Run:

   ```bash
   QV_OLLAMA_LIVE=1 QV_OLLAMA_MODEL=gemma4:12b-it-q4_K_M uv run pytest tests/test_ollama_live.py -s
   ```

Settings: `QV_OLLAMA_LIVE=1` turns the test on; `QV_OLLAMA_MODEL` (default
`gemma4:12b-it-q4_K_M`), `QV_OLLAMA_HOST` (default `http://localhost:11434`), and
`QV_OLLAMA_TIMEOUT` in seconds (default 300) are optional. With the test
turned on, an unreachable server or a model that isn't pulled fails the
test rather than skipping it.

Model choice: gemma4:12b-it-q4_K_M had the fewest invented facts in 5 runs
on synthetic data with thinking off, 20 Oct 2026 (none, against 3 of 5 for
both llama3.1:8b and qwen3.5:9b-q4_K_M), on Ollama 0.40.6 on a 24 GB Mac, and is the default since 27 Oct 2026.
QuestVector switches thinking off for every Ollama model
([ADR-0012](decisions/0012-ollama-thinking-off.md)).

### Measuring combined claims

`scripts/measure_combined_claims.py` measures how often a local model joins true
dossier facts into a false claim (backlog item 22, [ADR-0036](decisions/0036-combined-claim-guard.md)).
It generates summaries from the three synthetic dossiers in
`tests/fixtures/combined_claims/` with Ollama, using the app's own prompt builder
and output check, and saves one JSON line per run: commit, model, tone,
`prompt_version` and `check_version` (short hashes, so a result says which prompt
and which check produced it even when nothing is committed between two runs), the
raw output, the cleaned summary, the flags and the seconds. It doesn't score
anything: the runs are scored separately against each fixture's `answer_key.json` (so far by Claude with the owner's rules, not independently checked).
It talks to Ollama on this machine only (it refuses any other host), reads no
workspace and no vault, and needs no key. Run it in a plain Terminal with Ollama
running; the sandbox can't reach it.

```bash
# one run, to time it (about 20 seconds per run on a 24 GB Mac)
uv run python scripts/measure_combined_claims.py --fixtures platform_engineer --runs 1 --out ~/Downloads/cc-trial.jsonl
# the full measurement: 10 runs of each of the three fixtures
uv run python scripts/measure_combined_claims.py --runs 10 --out ~/Downloads/cc-after.jsonl
```

Options: `--fixtures NAME ...` (default all three), `--runs N` (default 10), `--out`
(default a timestamped file in the current folder), `--model`, `--host` (loopback
only), `--timeout` and `--tone-style` (default `executive-tactical`, the tone every
starter template sends). It prints progress per run and saves after every run, so an
interrupted session keeps what finished; it never appends to an existing file.
Results files are ignored by git (`combined-claims-*.jsonl`); keep them outside
the repo.

**The holdout.** `events_marketing` is the holdout fixture: its runs go to a second
file, `<out stem>.holdout.jsonl` next to `--out`, so the main file can be shared
without them. Don't use the holdout's results to tune the prompt or the check.

**Re-checking saved results.** `--recheck FILE` runs the current output check over a
results file you already have, with no model call and no Ollama, and writes a new
file next to it (`<stem>.recheck-<check_version>.jsonl`, or `--out`) with the new
flags and `check_version`. It never overwrites its input, and it prints counts
only (no summary text, no fixture claims), so it can run on the holdout file:

```bash
uv run python scripts/measure_combined_claims.py --recheck ~/Downloads/cc-baseline.jsonl
uv run python scripts/measure_combined_claims.py --recheck ~/Downloads/cc-baseline.holdout.jsonl
```

If `questvector/core/guardrails.py` changes after the holdout's tests were written,
the holdout is no longer a fair test of the check (ADR-0036).

### Measuring bullet choice

`scripts/measure_bullet_choice.py` compares three ways of choosing the 20 capability
bullets sent for a summary (backlog item 25, PRD R31, stage 1): the first 20 in file
order (today), a word match, and a first model request that sends every numbered bullet
and asks only for the numbers of the best 20. It uses the three made-up dossiers in
`tests/fixtures/bullet_choice/`, each with 120 capability bullets and two postings
(the holdout, `learning_programs`, has four). Each fixture's `answer_key.json` lists the
bullets that must be chosen for each posting, picked by meaning alone and written
before any selection code; its SHA-256 is saved with every result, and a test pins it.
Its selection code and C's prompts are now the app's own, in `questvector/core/bullet_choice.py` (stage 2, ADR-0038), and the script imports them. Like the other script, it talks to
loopback Ollama only, reads no workspace and no vault, saves after every run and never
appends to an existing file. Run it in a plain Terminal with Ollama running.

```bash
# a trial: one posting, baseline, B and one run of C
uv run python scripts/measure_bullet_choice.py --fixtures field_service_ops --posting a --runs 1 --out ~/Downloads/bc-trial.jsonl
# the full measurement: every posting, 5 runs of C each
uv run python scripts/measure_bullet_choice.py --runs 5 --out ~/Downloads/bc-full.jsonl
# read a saved file again, with no model call
uv run python scripts/measure_bullet_choice.py --summarize ~/Downloads/bc-full.jsonl
```

Options: `--fixtures NAME ...`, `--posting ID ...` (a to d), `--runs N` (default 5, for C
only: the baseline and the word match run once per posting), `--out`, `--model`, `--host`
(loopback only), `--timeout`, `--num-ctx` (default 16384) and `--summarize FILE`.
Results files are ignored by git (`bullet-choice-*.jsonl`); keep them outside the repo.

**Through the app (`--app-path`).** Stage 2 adds a mode that runs the full path the app
takes, with the app's own functions (`choose_bullets`, `prepare_narrative`,
`send_narrative`, `check_narrative`): choose the bullets, then write and check a summary.
It runs on the same 120-bullet dossiers, because the `combined_claims` dossiers have exactly
20 bullets and their prompts do not change. It saves every summary and scores none. Each
saved line holds the commit and the versions, the chosen bullet numbers, the rule that chose
them (`ai`, or `word_match` with a `reason`), the share of the answer key's must-have bullets
inside them, the text sent and both prompts, the raw reply, the cleaned summary and the
flags. The default is 4 runs of each of the 8 postings: 32 summaries, about half an hour (the 27 Dec 2026 run took about 26 minutes, median 49 seconds per summary, on synthetic fixtures: a real dossier of 122 bullets took several minutes per summary in the window), with the
holdout's 16 in their own file and only counts on the terminal. The pass bar is in backlog
item 25.

```bash
# a trial: one posting, one summary (the choice, then the summary)
uv run python scripts/measure_bullet_choice.py --app-path --fixtures field_service_ops --posting a --runs 1 --out ~/Downloads/bc-app-trial.jsonl
# the full measurement: 4 runs of every posting, 32 summaries
uv run python scripts/measure_bullet_choice.py --app-path --out ~/Downloads/bc-app-full.jsonl
```

`--app-path` also takes `--model`, `--host` (loopback only), `--timeout` and `--tone-style`
(default `executive-tactical`, as `qv export` sends). It always uses the app's window
(`OLLAMA_NUM_CTX`), so `--num-ctx` does not apply. A request to a loopback host never goes
through a proxy (ADR-0038).

**Context size.** Ollama may default to a 4,096-token window. The prompts for C on the
test fixtures (120 bullets and a posting) measured 2,343 to 2,804 tokens, so a larger
dossier or a longer posting could pass 4,096. On Ollama 0.40.25 a prompt longer than the
window is refused with an error, not cut (tested on 26 Dec 2026); other versions were not
tested and are reported to cut it silently. So the script sets `num_ctx` on every request,
refuses a prompt that could fill the window, records `prompt_eval_count` (which already
includes the tokens read from the server's cache) and stops if it leaves no room, or if
`/api/ps` shows the model running with another window. If the server doesn't report its
window, the script says so and records `context_confirmed: false`. The app sets the same
window (16,384) on every Ollama request and refuses a too-long prompt before sending it
([ADR-0037](decisions/0037-ollama-context-window.md)).

**Scoring.** A result's score is the share of the posting's must-have bullets inside the
20 chosen. The table also reports results by how many words each must-have shares with
its posting (0-1, 2-3, 4+), the wrong look-alike bullets chosen, and how many bullets
named in a line of a posting were chosen. C wins if its average beats B's by at least 10
points on the holdout and its worst run on each holdout posting is no worse than B's on
that posting; whichever wins must beat the baseline on every posting.

**The holdout.** Its results go to `<out stem>.holdout.jsonl`, and the terminal shows
counts only. Read them with `--summarize` when you choose to, once the selection code and
prompts are settled; don't tune on them.

### Default models for remote providers

Each remote default in `questvector/core/llm.py` is the replacement that the
provider's deprecation page recommended when checked on 4 Nov 2026:

| Provider | Default | Replaced | Source |
|---|---|---|---|
| Anthropic | `claude-sonnet-5-5` | `claude-sonnet-4-5`, retiring 30 Nov 2026 | [Model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) |
| OpenAI | `gpt-6-luna` | `gpt-4o-mini`, shutting down 14 Jan 2027 | [Deprecations](https://developers.openai.com/api/docs/deprecations) |
| Gemini | `gemini-3.6-flash` | `gemini-2.0-flash`, shut down 1 Jun 2026 | [Deprecations](https://aistudio.google.com/docs/deprecations) |

OpenAI and Gemini are tested only with mocks. Both new defaults are
reasoning models. Whether `gpt-6-luna` accepts `max_tokens` on Chat
Completions, and whether either model's reasoning uses up the 600-token
limit before it answers, hasn't been checked against a live API.

A vault keeps the model it was set up with. A vault set up with an old
default keeps sending that ID, and once the model is retired, generation
fails with an error naming the model and the fix. Run
`qv vault set-key --provider <name>` again to store the new default, or
pass `--model`.

### Live test against a remote provider

`tests/test_remote_live.py` runs narrative generation end to end through a
remote provider, on the same synthetic dossier and job description as the
Ollama test. Only that synthetic data is sent, never a real dossier. It
makes one generation call per provider you opt in, at the usual 600-token
limit, checks that a non-empty narrative comes back without an error, and
prints it for scoring by hand against `answer_key.json`. Anthropic is the
first provider planned for a live run (backlog item 8); OpenAI and Gemini
are supported by the test but haven't been run.

**Cost (Anthropic):** the run uses your included Anthropic API credits.
With auto-reload off, it can't charge a card; if the credits run out, the
call fails. One run sends under 1,000 input tokens (the prompt is about
2,300 characters) and gets at most 600 output tokens. At Claude Sonnet 5.5's $2 input and $10 output per
million tokens ([pricing](https://platform.claude.com/docs/en/about-claude/pricing),
checked 4 Nov 2026), that is under a cent. The SDK retries a rate-limit or
server error up to 2 times, so a failing call can mean up to 3 requests;
a successful run makes one.

Run it in your own Terminal (zsh), so the key never lands in a file or in
shell history:

1. Create a key in the [Anthropic Console](https://console.anthropic.com/settings/keys).
   A key made just for testing, deleted afterwards, limits what a leak
   could cost.
2. Read the key into the shell without echoing it. `read -s` doesn't show
   what you type or paste, and its input isn't saved in shell history:

   ```zsh
   read -rs "ANTHROPIC_API_KEY?Anthropic API key: "; echo
   export ANTHROPIC_API_KEY
   ```
3. Run the test (`-s` shows the narrative):

   ```zsh
   QV_LIVE_PROVIDERS=anthropic uv run pytest tests/test_remote_live.py -s
   ```
4. Remove the key from the shell:

   ```zsh
   unset ANTHROPIC_API_KEY
   ```

Settings: `QV_LIVE_PROVIDERS` lists the providers to test, comma-separated
(`anthropic`, `openai`, `gemini`); a provider not listed is skipped, and an
unknown name fails. Each provider's key comes from its usual variable,
`ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY`; a listed provider
with no key fails rather than skips. The model is the provider's default
unless `QV_ANTHROPIC_MODEL`, `QV_OPENAI_MODEL` or `QV_GEMINI_MODEL` is set.
The key is passed only to the provider: the test never prints it, and its
failure messages are redacted and shown without a traceback.

## Project layout

```
questvector/
  cli.py                 qv command-line interface (argparse)
  config.py              constants: file names, thresholds, stopwords
  exceptions.py          QuestVectorError hierarchy
  core/
    markdown_parser.py   dossier parsing and tokenizing
    matcher.py           G-Force scoring (the only place scoring logic lives)
    templates.py         mission template loading, validation, --fix
    exporter.py          PDF and DOCX bundles (report and resume styles)
    resume.py            what the resume style includes, and the cutoff
    contact.py           Contact.md parsing and validation (never sent to a provider)
    guardrails.py        strip and flag generated summaries (incl. combined claims)
    vault.py             encrypted local vault
    workspace.py         workspace setup and file locking
    llm.py               AI provider registry and narrative generation
  data/starter_templates/  the seven bundled mission templates
  desktop/               pywebview app: app.py (Python bridge), web/ (HTML/JS/CSS)
scripts/                 CI and measuring scripts (check_default_models.py, measure_bullet_choice.py, measure_combined_claims.py)
templates/               contributor boilerplate and community/ templates
tests/                   pytest suite, roughly one file per module
docs/                    PRD, spec, decisions log, backlog, this guide
AGENTS.md                the rules every coding agent follows; CLAUDE.md imports it
.claude/settings.json    shared agent permissions and sandbox (agents never edit it)
```

Design reasoning for these choices is in [`decisions/`](decisions/).

Agent rules live in [`AGENTS.md`](../AGENTS.md) (`CLAUDE.md` imports it), the
permissions and sandbox in `.claude/settings.json`, and
`tests/test_claude_settings.py` keeps the two in line
([ADR-0024](decisions/0024-agents-md-and-sandboxed-settings.md)). Only the
owner edits the settings file; to run zizmor inside the sandbox, use the command
in `AGENTS.md`.

## Conventions

- **Code:** full type hints with `from __future__ import annotations`;
  Google-style docstrings on public modules, classes, and functions; raise
  a `QuestVectorError` subclass, never a bare `except:`; standard library
  first, third-party only where it has no equivalent.
- **Desktop bridge:** every `Api` method returns `{"ok": true, "data": ...}`
  or `{"ok": false, "error": "..."}` and never raises to the interface.
- **AI providers:** add one through the registry in `questvector/core/llm.py`
  (a generator class, a factory function, and a registry entry); see that
  module's docstring.

## Submitting a change

1. Create a branch from `main`.
2. Make the change and run the checks above.
3. Add a line under `[Unreleased]` in [`CHANGELOG.md`](../CHANGELOG.md) if the
   change affects behavior, packaging, CI, or documentation.
4. For a significant design choice, add a record in
   [`decisions/`](decisions/) from `0000-template.md`, and list it in that
   folder's README.
5. If the change adds or alters a requirement, update [`PRD.md`](PRD.md).
6. Open a pull request to `main`.

## Releasing

Pushing a `v*` tag runs `.github/workflows/release.yml`, which tests the
tagged commit, builds the wheel, the sdist and an SBOM, attests them, and creates a
**draft** pre-release on GitHub Releases
([ADR-0014](decisions/0014-github-releases.md),
[ADR-0020](decisions/0020-owner-publishes-releases.md)). The workflow never
publishes; the owner does. Only the owner tags (agents are denied in
`.claude/settings.json`); the tag ruleset stops `v*` tags being moved or
deleted.

**Once, before the first release** (owner, admin rights):
- Turn on immutable releases: Settings → General → Releases.
- Apply the tag ruleset. The first time, create it; afterwards, update it
  by id (the file is `release-tags.json`):

  ```bash
  gh api -X POST repos/BearingQuest/questvector/rulesets --input .github/rulesets/release-tags.json
  gh api repos/BearingQuest/questvector/rulesets --jq '.[] | select(.name=="release-tags") | .id'
  gh api -X PUT repos/BearingQuest/questvector/rulesets/<id> --input .github/rulesets/release-tags.json
  ```

**Each release:**
1. On a branch: in `CHANGELOG.md`, rename `[Unreleased]` to
   `## [X.Y.Z] - YYYY-MM-DD`, start a new empty `[Unreleased]` above it, and
   update the compare links at the bottom. Bump `__version__` in
   `questvector/__init__.py` to `X.Y.Z` (`pyproject.toml` reads it). Then run
   `uv sync --all-extras --reinstall-package questvector`; a plain `uv sync`
   keeps the old installed version, and `tests/test_cli.py` checks they
   match. Open a
   pull request and merge it.
2. Tag the merged commit on `main` and push the tag:

   ```bash
   git switch main && git pull
   git tag -a vX.Y.Z -m "QuestVector X.Y.Z"
   git push origin vX.Y.Z
   ```
3. Watch the run: `gh run list --workflow release.yml`, then
   `gh run watch <run-id>`. It fails if the commit isn't on `main`, a check
   fails, the tag doesn't equal `__version__`, or `CHANGELOG.md` has no
   section for the version.
4. Check the draft: `gh release view vX.Y.Z` should show a draft
   pre-release with four files: the wheel, the sdist, `sbom.cdx.json` and
   `SHA256SUMS`. Download them and verify:

   ```bash
   gh release download vX.Y.Z --dir /tmp/qv-X.Y.Z && cd /tmp/qv-X.Y.Z
   shasum -a 256 -c SHA256SUMS
   gh attestation verify questvector-X.Y.Z-py3-none-any.whl --repo BearingQuest/questvector
   gh attestation verify questvector-X.Y.Z.tar.gz --repo BearingQuest/questvector
   gh attestation verify sbom.cdx.json --repo BearingQuest/questvector
   ```

   These are for releases built after the move to BearingQuest. They were
   verified on the v1.2.0 wheel, sdist and SBOM on 26 Nov 2026. v1.1.0
   verifies differently; see "Install from a release" in the README.
5. Publish the draft (owner only; the release is immutable once published):
   `gh release edit vX.Y.Z --draft=false`, or Publish in the GitHub web UI.

**If the run fails:**
- Before you publish, nothing is public. Delete the draft if one was
  created (`gh release delete vX.Y.Z --yes`) and the tag
  (`git push --delete origin vX.Y.Z`, then `git tag -d vX.Y.Z`), fix the
  problem on a branch, merge, and tag again.
- After you publish, the release can't be changed. Fix forward with a new
  patch version.
