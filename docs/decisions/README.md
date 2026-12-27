# Decisions log

Architecture decision records (ADRs) for QuestVector. Each records one
significant choice: the context, what was decided, and the consequences. Start
a new record from [`0000-template.md`](0000-template.md) with the next number.
Records are never deleted; a reversed decision gets a new record that marks
the old one **Superseded**.

Records 0001–0006 and 0010 were written on 15 Oct 2026 to capture decisions
already made during the September 2026 build, from the code, commit history,
and README. Their dates are the date each decision first appears in the repo.

| # | Decision | Status | Date |
|---|---|---|---|
| [0001](0001-local-only-distribution.md) | Local-only distribution; nothing published externally | Accepted; narrowed by 0014 and 0016 | 2026-09-15 |
| [0002](0002-aes-256-gcm-local-vault.md) | AES-256-GCM encrypted local vault file | Accepted; KDF settings superseded by 0015 | 2026-09-09 |
| [0003](0003-reconciled-template-schema.md) | One reconciled mission-template schema | Accepted | 2026-09-09 |
| [0004](0004-data-driven-llm-provider-registry.md) | Data-driven LLM provider registry | Accepted | 2026-09-15 |
| [0005](0005-ollama-over-plain-http.md) | Ollama called over plain HTTP, no SDK | Accepted | 2026-09-15 |
| [0006](0006-independent-g-force-formula.md) | G-Force formula defined independently of the spec | Accepted; keyword inputs normalized by 0027; not-asked-category rule partly superseded by 0033 | 2026-09-09 |
| [0007](0007-ci-validates-all-templates.md) | CI validates every template, not only changed ones | Accepted | 2026-10-15 |
| [0008](0008-ci-results-in-run-summary.md) | CI reports results in the run summary, not a PR comment | Accepted | 2026-10-15 |
| [0009](0009-bundled-starter-templates-only.md) | Bundled package templates are the only starter source | Accepted | 2026-10-15 |
| [0010](0010-single-source-version.md) | `__version__` is the single source of the version | Accepted | 2026-09-15 |
| [0011](0011-github-security-baseline.md) | GitHub security baseline modeled on risk-trainer | Accepted; partly superseded by 0013 and 0022, amended by 0021 and 0023 | 2026-10-18 |
| [0012](0012-ollama-thinking-off.md) | Ollama requests switch thinking off | Accepted | 2026-10-20 |
| [0013](0013-python-3-14-uv-lock.md) | Python 3.14 only, managed with uv and a committed lock file | Accepted; cooldown placement amended by 0026 | 2026-10-27 |
| [0014](0014-github-releases.md) | Release files published to GitHub Releases | Accepted; auto-publish and tag ruleset superseded by 0020, amended by 0023 | 2026-10-28 |
| [0015](0015-pbkdf2-1m-iterations-vault-v2.md) | Vault key derivation: PBKDF2 at 1,000,000 iterations, settings stored in the file | Accepted | 2026-10-28 |
| [0016](0016-browser-app-static-pages.md) | Browser app served as static files from GitHub Pages | Accepted | 2026-10-28 |
| [0017](0017-bearing-quest-design-base.md) | Adopt the Bearing Quest design base | Accepted | 2026-10-29 |
| [0018](0018-anthropic-thinking-off.md) | Anthropic requests switch thinking off for models that think by default | Accepted | 2026-11-04 |
| [0019](0019-agent-permission-guardrails.md) | Shared Claude Code settings lock agent modes and deny the human gates | Accepted | 2026-11-05 |
| [0020](0020-owner-publishes-releases.md) | The owner publishes releases; the workflow only creates a draft | Accepted | 2026-11-15 |
| [0021](0021-ci-baseline-zizmor-and-hardening.md) | CI baseline: zizmor, uvx Semgrep, commented permissions, no release cache | Accepted | 2026-11-15 |
| [0022](0022-scheduled-audit-scorecard-and-claude-review.md) | Daily pip-audit, OpenSSF Scorecard and Claude review workflows; none a required check | Accepted | 2026-11-15 |
| [0023](0023-ruff-strict-mypy-make-hooks-sbom.md) | Ruff, strict mypy, make targets, a pre-push hook and a release SBOM | Accepted | 2026-11-15 |
| [0024](0024-agents-md-and-sandboxed-settings.md) | AGENTS.md holds the agent rules, and the shared settings add a sandbox | Accepted | 2026-11-15 |
| [0025](0025-meets-engineering-baseline-2-0.md) | Meets engineering baseline 2.0, with the recorded departures | Accepted | 2026-11-15 |
| [0026](0026-readme-presentation-and-november-carry-overs.md) | README presentation and the November carry-overs | Accepted | 2026-11-22 |
| [0027](0027-keyword-normalization.md) | One keyword normalization for postings, dossiers, and templates | Accepted | 2026-11-22 |
| [0028](0028-review-comment-version-and-qc-post-env.md) | The review comment stops naming a version, and the key file is `~/.qc_post_env` | Accepted | 2026-11-25 |
| [0029](0029-desktop-text-only-csp-bundle-names.md) | The desktop window renders data as text, sets a strict CSP, and checks bundle names | Accepted | 2026-11-25 |
| [0030](0030-negation-warnings-and-asked-keyword-counts.md) | Negation warnings and asked-keyword counts; scores and the formula unchanged | Accepted | 2026-11-26 |
| [0031](0031-weekly-default-model-check.md) | Weekly check for retired default models, in CI only | Accepted | 2026-11-26 |
| [0032](0032-summary-guardrails-resume-export-file-check.md) | Summary guardrails, resume-style export and a check of the exported file | Accepted | 2026-11-27 |
| [0033](0033-score-coverage-and-relevance.md) | Score as coverage plus relevance, and a low-relevance alert level | Accepted; partly supersedes 0006 | 2026-11-28 |
| [0034](0034-show-and-confirm-what-is-sent.md) | Show and confirm what is sent to a remote provider | Accepted | 2026-12-01 |
| [0035](0035-pip-audit-ignore-pillow-imagemath.md) | Skip one Pillow advisory in pip-audit until a fix exists | Accepted | 2026-12-21 |
| [0036](0036-combined-claim-guard.md) | Combined-claim guard: single-source prompt rules and a `combined_claim` flag | Accepted; adds to 0032 | 2026-12-23 |
| [0037](0037-ollama-context-window.md) | Ollama gets an explicit context window, and a prompt that won't fit is refused before it is sent | Accepted; extends 0012 | 2026-12-26 |
| [0038](0038-choose-the-bullets-sent.md) | Choose the bullets sent for a summary: the local model on this machine, word match for any remote provider; Ollama on this machine ignores proxies | Accepted; builds on 0034, 0036 and 0037 | 2026-12-27 |
