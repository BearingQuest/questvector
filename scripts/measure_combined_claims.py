"""Measure how often a local model joins true dossier facts into a false claim.

Backlog item 22. The comparison test of 4 Dec 2026 found summaries that moved an
attribute (a scale, region, tool or number) from one dossier bullet onto work described
in another. This script generates summaries from the synthetic dossiers in
``tests/fixtures/combined_claims`` with a local Ollama model and saves each one with the
flags the output check raised, so a person can score them by hand against each fixture's
``answer_key.json``. It does not score anything itself.

It builds the prompt and checks the output with the app's own code
(``prepare_narrative``, ``send_narrative`` and ``check_narrative``), not copies. It talks
to a loopback Ollama host only, reads no workspace and no vault, and needs no key.

Run it in a plain Terminal, with Ollama running::

    uv run python scripts/measure_combined_claims.py --fixtures platform_engineer --runs 1 \\
        --out ~/Downloads/cc-trial.jsonl

One JSON line is written per run, and the file is flushed after each one, so an
interrupted session keeps what it finished. Runs of the holdout fixture go to a second
file next to ``--out`` (``cc-trial.holdout.jsonl``), so the main file can be shared
without them.

To run the current output check over results you already saved, with no model call and
no Ollama, use ``--recheck``::

    uv run python scripts/measure_combined_claims.py --recheck ~/Downloads/cc-baseline.jsonl

It reads each saved ``raw`` output, checks it against that fixture's bullets, and writes a
new file next to the input (``cc-baseline.recheck-<check_version>.jsonl``, or ``--out``)
with the new flags and ``check_version``. It never overwrites the input, and it prints
counts only: no summary text, no fixture claims, so it is safe to run on the holdout file.

Exit codes: 0 finished; 1 a run failed after the first (what was saved is kept); 2 the
command line, the fixtures, the host or Ollama itself is wrong.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from questvector.core import guardrails, llm, matcher
from questvector.core.markdown_parser import parse_dossier
from questvector.exceptions import LLMError, QuestVectorError

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "combined_claims"
PROVIDER = "ollama"
# What every starter template sets and `qv export` sends, so a run matches the
# comparison test.
DEFAULT_TONE_STYLE = "executive-tactical"
DEFAULT_RUNS = 10
HASH_LEN = 12


class ScriptError(Exception):
    """Raised when the script can't start; the message is shown as is (exit code 2)."""


@dataclass(frozen=True, slots=True)
class Fixture:
    """One synthetic dossier and its posting.

    Attributes:
        name: The folder name under ``tests/fixtures/combined_claims``.
        path: That folder.
        holdout: Whether its results are kept apart from the tuning results.
    """

    name: str
    path: Path
    holdout: bool


def load_fixtures(root: Path = FIXTURES_DIR) -> list[Fixture]:
    """Return every fixture folder, tuning fixtures first, each group sorted by name.

    Args:
        root: The folder holding one subfolder per fixture.

    Returns:
        The fixtures, read from each ``answer_key.json``.

    Raises:
        ScriptError: If there is no fixture or an answer key can't be read.
    """
    fixtures: list[Fixture] = []
    for key_path in sorted(root.glob("*/answer_key.json")):
        try:
            key = json.loads(key_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ScriptError(f"Can't read {key_path}: {exc}") from exc
        fixtures.append(Fixture(key_path.parent.name, key_path.parent, bool(key.get("holdout"))))
    if not fixtures:
        raise ScriptError(f"No fixtures found under {root}")
    return sorted(fixtures, key=lambda f: (f.holdout, f.name))


def holdout_path(out: Path) -> Path:
    """Return the holdout fixture's file: ``out`` with ``.holdout`` before its suffix."""
    return out.with_name(f"{out.stem}.holdout{out.suffix}")


def short_hash(*parts: bytes) -> str:
    """Return the first :data:`HASH_LEN` hex characters of the SHA-256 of ``parts``."""
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part)
        digest.update(b"\0")
    return digest.hexdigest()[:HASH_LEN]


def check_version() -> str:
    """Return a short hash of ``questvector/core/guardrails.py``: which check produced a result."""
    return short_hash(Path(guardrails.__file__).read_bytes())


def read_commit(root: Path = ROOT) -> str:
    """Return the short commit SHA of the checkout, or ``"unknown"``.

    Read from ``.git`` files, since starting ``git`` is not needed for one value. It does
    not say whether the working tree has uncommitted changes; use :func:`check_version`
    and the prompt version for that.
    """
    git_dir = root / ".git"
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head[5:]
        ref_file = git_dir / ref
        if ref_file.is_file():
            return ref_file.read_text(encoding="utf-8").strip()[:7]
        for line in (git_dir / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(f" {ref}"):
                return line.split(" ", 1)[0][:7]
    except OSError:
        pass
    return "unknown"


def _append(path: Path, record: dict[str, Any]) -> None:
    """Append one record as a JSON line and push it to disk before returning."""
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _ollama_problem(host: str, model: str, exc: Exception) -> str:
    return (
        f"Could not get a summary from Ollama at {host} with model '{model}': {exc}\n"
        f"Is Ollama running (start it, or run 'ollama serve') and is the model downloaded "
        f"('ollama pull {model}')?"
    )


def measure(
    fixtures: Sequence[Fixture],
    *,
    runs: int,
    out: Path,
    model: str,
    host: str,
    timeout: float,
    tone_style: str | None,
    write: Callable[[str], object] = sys.stdout.write,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(datetime.UTC),
) -> int:
    """Generate ``runs`` summaries per fixture and save one record for each.

    Args:
        fixtures: The fixtures to run, in order.
        runs: Summaries per fixture.
        out: The main results file. It must not exist yet, so runs are never mixed.
        model: The Ollama model.
        host: The Ollama host; it must be a loopback address.
        timeout: Seconds to wait for each response.
        tone_style: The tone hint sent with the prompt, as ``qv export`` sends one.
        write: Where progress goes.
        clock: A monotonic clock in seconds.
        now: The current UTC time.

    Returns:
        0 when every run finished, 1 when a run failed after the first.

    Raises:
        ScriptError: If the host isn't loopback, a results file exists, or the first
            request fails.
    """
    if llm.is_remote(PROVIDER, host):
        raise ScriptError(
            f"Refusing host {host}: this script talks only to Ollama on this machine "
            "(localhost, 127.0.0.1 or ::1)."
        )
    if runs < 1:
        raise ScriptError("--runs must be at least 1")
    holdout_out = holdout_path(out)
    for path in (out, holdout_out):
        if path.exists():
            raise ScriptError(f"{path} already exists; pick a new --out so runs aren't mixed")
    out.parent.mkdir(parents=True, exist_ok=True)

    commit, checker = read_commit(), check_version()
    total, done = len(fixtures) * runs, 0
    for number, fixture in enumerate(fixtures, start=1):
        dossier = parse_dossier(fixture.path)
        dossier_context = llm.dossier_context_for_prompt(dossier)
        posting = matcher.parse_job_description(
            (fixture.path / "job_description.txt").read_text(encoding="utf-8"),
            source="job_description.txt",
        )
        for run in range(1, runs + 1):
            request, generator = llm.prepare_narrative(
                PROVIDER,
                api_key=None,
                model=model,
                host=host,
                timeout=timeout,
                dossier_context=dossier_context,
                job_description=posting.raw_text,
                tone_style=tone_style,
            )
            started = clock()
            try:
                raw = llm.send_narrative(generator, request)
            except LLMError as exc:
                if done == 0:
                    raise ScriptError(_ollama_problem(host, model, exc)) from exc
                write(f"Stopped at {fixture.name} run {run}: {exc}\n")
                return 1
            seconds = round(clock() - started, 1)
            checked = guardrails.check_narrative(raw, dossier_context)
            _append(
                holdout_out if fixture.holdout else out,
                {
                    "commit": commit,
                    "check_version": checker,
                    "prompt_version": short_hash(
                        request.system_prompt.encode(), request.user_prompt.encode()
                    ),
                    "model": model,
                    "tone_style": tone_style,
                    "fixture": fixture.name,
                    "run": run,
                    "time": now().isoformat(timespec="seconds"),
                    "seconds": seconds,
                    "raw": raw,
                    "summary": checked.text,
                    "removed": list(checked.removed),
                    "flags": [flag.to_dict() for flag in checked.flags],
                },
            )
            done += 1
            noun = "flag" if len(checked.flags) == 1 else "flags"
            write(
                f"[{done}/{total}] fixture {number}/{len(fixtures)} run {run}/{runs}: "
                f"{seconds}s, {len(checked.flags)} {noun}\n"
            )
    write(f"Done. Saved {done} runs to {out} (holdout runs, if any, to {holdout_out}).\n")
    return 0


def recheck(
    source: Path,
    out: Path | None,
    *,
    names: Sequence[str],
    fixtures_dir: Path = FIXTURES_DIR,
    write: Callable[[str], object] = sys.stdout.write,
) -> int:
    """Run the current output check over a saved results file and write a new file.

    No model is called. Each record keeps everything it had except ``summary``,
    ``removed``, ``flags`` and ``check_version``, which come from the current check run on
    its ``raw`` output and its fixture's bullets; ``recheck_of`` names the input file. The
    terminal gets counts only (never summary text or fixture claims), so a holdout file can
    be rechecked without showing what is in it.

    Args:
        source: A results file written by :func:`measure`.
        out: The new file. It must not exist, and may not be ``source``. ``None`` means
            ``<source stem>.recheck-<check_version><suffix>`` next to ``source``.
        names: The fixture names that exist; a record naming another is refused.
        fixtures_dir: The folder holding one subfolder per fixture.
        write: Where the counts go.

    Returns:
        0 when every record was rechecked.

    Raises:
        ScriptError: If a file can't be read, a record is unusable, or ``out`` exists.
    """
    version = check_version()
    if out is None:
        out = source.with_name(f"{source.stem}.recheck-{version}{source.suffix}")
    if out.resolve() == source.resolve() or out.exists():
        raise ScriptError(f"{out} already exists or is the input; pick a new --out")
    try:
        lines = source.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ScriptError(f"Can't read {source}: {exc}") from exc

    records: list[dict[str, Any]] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise ScriptError(f"{source} line {number} isn't JSON") from exc
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("raw"), str)
            or record.get("fixture") not in names
        ):
            raise ScriptError(
                f"{source} line {number} isn't a saved run of a known fixture "
                "(it needs 'fixture' and 'raw')"
            )
        records.append(record)
    if not records:
        raise ScriptError(f"{source} has no saved runs")

    contexts = {
        name: llm.dossier_context_for_prompt(parse_dossier(fixtures_dir / name))
        for name in {record["fixture"] for record in records}
    }
    by_kind: collections.Counter[str] = collections.Counter()
    flagged = 0
    for record in records:
        checked = guardrails.check_narrative(record["raw"], contexts[record["fixture"]])
        by_kind.update(flag.kind for flag in checked.flags)
        flagged += bool(checked.flags)
        _append(
            out,
            {
                **record,
                "check_version": version,
                "recheck_of": source.name,
                "summary": checked.text,
                "removed": list(checked.removed),
                "flags": [flag.to_dict() for flag in checked.flags],
            },
        )
    write(
        f"Rechecked {len(records)} saved runs from {source.name} with check {version}: "
        f"{flagged} with at least one flag, {sum(by_kind.values())} flags in all.\n"
    )
    for kind, count in sorted(by_kind.items()):
        write(f"  {kind}: {count}\n")
    write(f"Saved to {out}.\n")
    return 0


def build_parser(names: Sequence[str]) -> argparse.ArgumentParser:
    """Build the command line."""
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").split("\n\n", 1)[0],
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--fixtures",
        nargs="+",
        choices=sorted(names),
        metavar="NAME",
        help=f"fixtures to run (default: all of {', '.join(sorted(names))})",
    )
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS, help="summaries per fixture")
    parser.add_argument(
        "--recheck",
        type=Path,
        metavar="FILE",
        help="run the current output check over a saved results file: no model call, "
        "counts only on the terminal, a new file written (see --out)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="results file (default: a timestamped name here; with --recheck, "
        "<FILE stem>.recheck-<check_version> next to FILE)",
    )
    parser.add_argument("--model", default=llm.DEFAULT_OLLAMA_MODEL, help="Ollama model")
    parser.add_argument("--host", default=llm.DEFAULT_OLLAMA_HOST, help="Ollama host (loopback)")
    parser.add_argument("--timeout", type=float, default=llm.DEFAULT_OLLAMA_TIMEOUT)
    parser.add_argument(
        "--tone-style",
        default=DEFAULT_TONE_STYLE,
        help="tone hint sent with the prompt, as a mission template's tone_style",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    fixtures_dir: Path = FIXTURES_DIR,
    write: Callable[[str], object] = sys.stdout.write,
) -> int:
    """Run the script. See the module docstring."""
    try:
        available = load_fixtures(fixtures_dir)
        args = build_parser([f.name for f in available]).parse_args(argv)
        if args.recheck is not None:
            if args.fixtures is not None:
                raise ScriptError("--fixtures can't be used with --recheck")
            return recheck(
                args.recheck.expanduser(),
                args.out.expanduser() if args.out else None,
                names=[f.name for f in available],
                fixtures_dir=fixtures_dir,
                write=write,
            )
        chosen = [f for f in available if args.fixtures is None or f.name in args.fixtures]
        out = args.out or Path(
            f"combined-claims-{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%SZ}.jsonl"
        )
        return measure(
            chosen,
            runs=args.runs,
            out=out.expanduser(),
            model=args.model,
            host=args.host,
            timeout=args.timeout,
            tone_style=args.tone_style or None,
            write=write,
        )
    except ScriptError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    except QuestVectorError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
