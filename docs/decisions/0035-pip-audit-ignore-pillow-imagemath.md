# 0035. Skip one Pillow advisory in pip-audit until a fix exists

- **Status:** Accepted
- **Date:** 2026-12-21

## Context
Since 21 Dec 2026 the required `pip-audit` check ([ADR-0011](0011-github-security-baseline.md)) fails on every pull request: `pillow 13.0.0  CVE-2026-137940 (no fix versions)`. The check audits every package in `uv.lock` ([ADR-0013](0013-python-3-14-uv-lock.md)), so a new advisory against a locked version can fail a run with no code change.

- **The advisory** (GHSA-rr9w-vmjp-9cg9): an integer overflow in Pillow's `ImageMath`, in Pillow through 13.1.0. CVSS 3.1 score 4.7 and CVSS 4.0 score 5.7, both medium. The attack is local, needs high complexity and user interaction, and affects availability only. No fixed release exists yet.
- **Exposure here:** Pillow is only a transitive dependency of `reportlab`, which writes the PDF exports. QuestVector never imports `PIL` or `ImageMath` (`git grep` finds neither in the code), and no installed package other than Pillow itself mentions `ImageMath`, `reportlab` included. The affected code is not reachable from QuestVector.

## Decision
Skip this one advisory, by ID, until a Pillow with the fix is locked. Owner decision, 21 Dec 2026, on Claude's recommendation.

- `--ignore-vuln CVE-2026-137940` is added to the `pip-audit` command in `.github/workflows/security.yml` (the required check), `.github/workflows/pip-audit-daily.yml` and the Makefile's `audit` target. The three commands stay identical (`tests/test_workflows.py`, `tests/test_hooks.py`).
- Nothing else is skipped. Every other advisory still fails the run, and `--strict` is unchanged.
- **Exit rule:** remove the flag, and this record's reason for it, in the same pull request that moves the locked Pillow to a version with the fix. `tests/test_workflows.py` enforces it: while the flag is present, the Pillow locked in `uv.lock` must be 13.1.0 or lower, so a bump past it fails until the flag is gone. The same test file requires every ignored ID to be named in a record under `docs/decisions/`.

## Consequences
- **Risk accepted:** a crash (availability only), needing a crafted local input that someone has to open. QuestVector does not call the affected module, so the risk is a dependency's, not an application path.
- The check no longer fails for this advisory; a different Pillow advisory, or any other package's, still does.
- The skip hides the finding from the check until it is removed. The exit rule and its test are what stop it from outliving its reason. If a fix ships in a 13.1.x release, the skip stays until the lock is moved past 13.1.0 (a dependency PR does that), at which point the test forces the removal.
- This is a dependency decision, not a change to the check's design or to the CI job names, so the `main` ruleset needs no re-apply.
