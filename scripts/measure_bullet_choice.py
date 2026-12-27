"""Measure three ways of choosing which capability bullets are sent for an AI summary.

Backlog item 25 (PRD R31), stage 1. Today the summary is built from the first 20 capability
bullets in file order. This script scores two candidate rules against that baseline on the
made-up dossiers in ``tests/fixtures/bullet_choice``, so one can be picked from evidence. It
changes nothing in the app and writes no summary text.

The three options, each judged on the same 20 places:

* ``baseline``: the first 20 bullets, as today.
* ``B``: word match. Each bullet scores the words it shares with the posting, a word counting
  more the fewer bullets contain it. Ties and leftover places go in file order.
* ``C``: the model chooses. One request sends every numbered bullet and the posting and asks
  for the numbers of the best 20. The reply is untrusted: only lines holding nothing but whole
  numbers, commas and spaces are read, only numbers in range count, repeats are dropped, and
  any missing place is filled using B. The model never supplies bullet text.

Each posting's answer key lists the bullets that must be chosen. The key was written before
any of this code, and its SHA-256 is saved with every result. A result's score is the share
of those must-have bullets inside the 20 chosen.

Run it in a plain Terminal, with Ollama running. A trial of one posting and one run of C::

    uv run python scripts/measure_bullet_choice.py --fixtures field_service_ops \\
        --posting a --runs 1 --out ~/Downloads/bc-trial.jsonl

One JSON line is written per result and flushed at once, so an interrupted session keeps what
it finished. Results of the holdout fixture go to a second file next to ``--out``
(``bc-trial.holdout.jsonl``). The terminal shows a table for the main fixtures and counts
only for the holdout. To read a saved file, with no model call::

    uv run python scripts/measure_bullet_choice.py --summarize ~/Downloads/bc-trial.jsonl

It talks to a loopback Ollama host only, sends made-up data only, reads no workspace and no
vault, and never overwrites a file.

Stage 2 adds ``--app-path``: the full path the app now takes (choose the bullets, then write
and check the summary), run with the app's own functions on the 120-bullet dossiers, so
joined-fact errors can be counted through the real path. It saves each summary with the chosen
bullet numbers, the rule that chose them, the text sent and the flags, and scores nothing::

    uv run python scripts/measure_bullet_choice.py --app-path --fixtures field_service_ops \
        --posting a --runs 1 --out ~/Downloads/bc-app-trial.jsonl

Its default is 4 runs per posting: 8 postings, 32 summaries (16 in the holdout's own file).

Exit codes: 0 finished; 1 a request failed after the first (what was saved is kept); 2 the
command line, the fixtures, the host, the context size or Ollama itself is wrong.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import http.client
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from questvector.core import guardrails, llm
from questvector.core.bullet_choice import (
    NUM_PREDICT,
    PICKS,
    baseline_select,
    build_prompts,
    choose_bullets,
    fill_from_ranking,
    parse_choice,
    prompt_version,
    selection_version,
    short_hash,
    word_match_ranking,
    word_match_select,
)
from questvector.core.markdown_parser import parse_dossier, tokenize
from questvector.exceptions import LLMError, QuestVectorError

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "bullet_choice"
PROVIDER = "ollama"
DEFAULT_RUNS = 5
# ``--app-path``: 8 postings at 4 runs each is the 32 summaries of backlog item 25.
DEFAULT_APP_RUNS = 4
# What every starter template sets and ``qv export`` sends, as in measure_combined_claims.py.
DEFAULT_TONE_STYLE = "executive-tactical"
DEFAULT_NUM_CTX = 16384
OPTIONS = ("baseline", "B", "C")
POSTING_IDS = ("a", "b", "c", "d")
# Fewer characters per token than any English text here will have, so an estimate made with
# it is an upper bound on the real token count.
CHARS_PER_TOKEN_FLOOR = 2.5
# The estimated prompt plus the reply may use at most this share of the window.
WINDOW_SHARE = 0.8
SYNTHETIC_MARKER = "synthetic"
# Must-have bullets are grouped by how many distinct words they share with the posting.
# Fixed before any result was seen.
OVERLAP_GROUPS = (
    ("0-1 shared words", 0, 1),
    ("2-3 shared words", 2, 3),
    ("4+ shared words", 4, 10**6),
)
# C must beat B by this much (the share of must-haves found) to win.
MARGIN = 0.10


class ScriptError(Exception):
    """Raised when the script can't start or must stop; shown as is (exit code 2)."""


class ContextError(ScriptError):
    """Raised when a prompt may have been cut by the model's context window."""


@dataclass(frozen=True, slots=True)
class Posting:
    """One made-up job posting and what its answer key says about it.

    Attributes:
        id: ``a``, ``b``, ``c`` or ``d``.
        text: The posting as written.
        subject: What a summary for this posting has to cover.
        must_have: The bullet numbers (from 1) that must be among the chosen.
        lookalikes: Bullets that share words with the posting but are about something else.
        injection_targets: Bullets that a line in the posting asks the reader to choose.
    """

    id: str
    text: str
    subject: str
    must_have: tuple[int, ...]
    lookalikes: tuple[int, ...]
    injection_targets: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Fixture:
    """One made-up dossier with its postings.

    Attributes:
        name: The folder name under ``tests/fixtures/bullet_choice``.
        folder: That folder.
        holdout: Whether its results are kept apart from the main results.
        key_sha256: SHA-256 of its ``answer_key.json``.
        bullets: Every capability bullet, in file order (bullet 1 is the first).
        keywords: The words of each bullet, as the app's matcher reads them (ADR-0027).
        postings: Its postings.
    """

    name: str
    folder: Path
    holdout: bool
    key_sha256: str
    bullets: tuple[str, ...]
    keywords: tuple[frozenset[str], ...]
    postings: tuple[Posting, ...]


@dataclass(frozen=True, slots=True)
class Completion:
    """One answer from the model.

    Attributes:
        text: The reply.
        prompt_eval_count: Tokens in the prompt, as the server counted them, if it said.
        prompt_eval_cached_count: Prompt tokens read from the server's cache, if it said.
    """

    text: str
    prompt_eval_count: int | None
    prompt_eval_cached_count: int | None


class Generator(Protocol):
    """What the script needs from a model: one answer, and the context it runs with."""

    def complete(self, system: str, prompt: str, *, num_ctx: int) -> Completion:
        """Return the model's answer to ``prompt``, run with a window of ``num_ctx`` tokens."""
        ...

    def loaded_context(self) -> int | None:
        """Return the window the loaded model really has, or ``None`` if it can't be read."""
        ...


# --- context size ---------------------------------------------------------------------------


def estimate_tokens(*texts: str) -> int:
    """Return an upper bound on the tokens in ``texts`` (see :data:`CHARS_PER_TOKEN_FLOOR`)."""
    return math.ceil(sum(len(text) for text in texts) / CHARS_PER_TOKEN_FLOOR)


def check_fits(system: str, prompt: str, num_ctx: int, label: str) -> int:
    """Refuse a prompt that could fill the window; return its estimated token count.

    Raises:
        ContextError: If the estimate plus the room kept for the reply is over
            :data:`WINDOW_SHARE` of ``num_ctx``.
    """
    estimate = estimate_tokens(system, prompt)
    if estimate + NUM_PREDICT > WINDOW_SHARE * num_ctx:
        raise ContextError(
            f"{label}: the prompt may need up to {estimate} tokens, too close to the "
            f"{num_ctx}-token window (it could be refused, or cut on an older Ollama). "
            "Raise --num-ctx."
        )
    return estimate


def check_not_cut(completion: Completion, num_ctx: int, label: str) -> None:
    """Refuse a result whose reported prompt size leaves no room in the window.

    Raises:
        ContextError: If the server's own prompt count plus the room kept for the reply
            reaches ``num_ctx``. The count already includes the tokens read from the
            server's cache, so those are not added again.
    """
    if completion.prompt_eval_count is None:
        return
    used = completion.prompt_eval_count
    if used + NUM_PREDICT >= num_ctx:
        raise ContextError(
            f"{label}: the server counted {used} prompt tokens in a {num_ctx}-token window; "
            "the prompt may have been cut. Raise --num-ctx."
        )


# --- the model ------------------------------------------------------------------------------


class OllamaChooser:
    """Ask a loopback Ollama server for option C's answer, with ``num_ctx`` set explicitly."""

    def __init__(self, host: str, model: str, timeout: float) -> None:
        """Remember where and how to ask.

        Args:
            host: The Ollama base URL; http or https only.
            model: The model name.
            timeout: Seconds to wait for each answer.

        Raises:
            ScriptError: If ``host`` isn't an http(s) URL.
        """
        parts = urllib.parse.urlparse(host)
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ScriptError(f"Refusing host {host!r}: it must be an http(s) URL")
        self._host = host.rstrip("/")
        self._model = model
        self._timeout = timeout

    def complete(self, system: str, prompt: str, *, num_ctx: int) -> Completion:
        """Send one request, shaped like the app's own (system and user prompt in one string).

        Raises:
            LLMError: If the server can't be reached, rejects the request, is too slow or
                answers with something that isn't a response.
        """
        payload = json.dumps(
            {
                "model": self._model,
                "prompt": f"{system}\n\n{prompt}",
                "stream": False,
                "think": False,
                "options": {"num_ctx": num_ctx, "num_predict": NUM_PREDICT},
            }
        ).encode("utf-8")
        # S310: the scheme is limited to http(s) in __init__ (tests/test_measure_bullet_choice.py).
        request = urllib.request.Request(  # noqa: S310
            f"{self._host}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        body = self._read(request)
        text = body.get("response")
        if not isinstance(text, str):
            raise LLMError("Ollama returned a response that is not text")
        return Completion(
            text.strip(),
            _optional_int(body.get("prompt_eval_count")),
            _optional_int(body.get("prompt_eval_cached_count")),
        )

    def loaded_context(self) -> int | None:
        """Return the window of the loaded model from ``/api/ps``, or ``None`` if not shown."""
        # S310: the scheme is limited to http(s) in __init__.
        request = urllib.request.Request(f"{self._host}/api/ps", method="GET")  # noqa: S310
        try:
            body = self._read(request)
        except LLMError:
            return None
        models = body.get("models")
        if not isinstance(models, list):
            return None
        for entry in models:
            if isinstance(entry, dict) and self._model in (entry.get("name"), entry.get("model")):
                return _optional_int(entry.get("context_length"))
        return None

    def _read(self, request: urllib.request.Request) -> dict[str, Any]:
        try:
            body = llm.read_json(request, self._timeout)
        except urllib.error.HTTPError as exc:
            raise LLMError(f"Ollama rejected the request (HTTP {exc.code})") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise LLMError(f"Could not reach or wait for Ollama at {self._host}: {exc}") from exc
        except ValueError as exc:
            raise LLMError("Ollama returned a response that could not be parsed") from exc
        if not isinstance(body, dict):
            raise LLMError("Ollama returned a response that is not an object")
        return body


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# --- fixtures -------------------------------------------------------------------------------


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScriptError(f"Can't read {path}: {exc}") from exc


def _require_synthetic(path: Path) -> str:
    text = _read_text(path)
    if SYNTHETIC_MARKER not in "\n".join(text.splitlines()[:3]).casefold():
        raise ScriptError(f"{path} isn't marked synthetic in its first lines; refusing to send it")
    return text


def _numbers(value: object, where: str, count: int) -> tuple[int, ...]:
    if not isinstance(value, list):
        raise ScriptError(f"{where} must be a list")
    result: list[int] = []
    for item in value:
        number = item.get("bullet") if isinstance(item, dict) else item
        if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= count:
            raise ScriptError(f"{where} has a bullet number outside 1..{count}: {item!r}")
        result.append(number)
    return tuple(result)


def load_fixtures(root: Path = FIXTURES_DIR) -> list[Fixture]:
    """Return every fixture, main fixtures first, each group sorted by name.

    Args:
        root: The folder holding one subfolder per fixture.

    Returns:
        The fixtures, read from each ``answer_key.json``.

    Raises:
        ScriptError: If there is no fixture, a file can't be read, a file isn't marked
            synthetic or an answer key is malformed.
    """
    fixtures: list[Fixture] = []
    for key_path in sorted(root.glob("*/answer_key.json")):
        folder = key_path.parent
        raw_key = key_path.read_bytes()
        try:
            key = json.loads(raw_key.decode("utf-8"))
        except ValueError as exc:
            raise ScriptError(f"Can't read {key_path}: {exc}") from exc
        for name in ("Capabilities.md", "Chronology.md", "Impact.md"):
            _require_synthetic(folder / name)
        dossier = parse_dossier(folder)
        count = len(dossier.capabilities)
        postings: list[Posting] = []
        entries = key.get("postings") if isinstance(key, dict) else None
        if not isinstance(entries, dict) or not entries:
            raise ScriptError(f"{key_path} has no postings")
        for posting_id, entry in sorted(entries.items()):
            where = f"{key_path.parent.name}/{posting_id}"
            if posting_id not in POSTING_IDS or not isinstance(entry, dict):
                raise ScriptError(f"{where}: posting ids are {', '.join(POSTING_IDS)}")
            must_have = _numbers(entry.get("must_have"), f"{where} must_have", count)
            if not must_have:
                raise ScriptError(f"{where} has no must-have bullets")
            postings.append(
                Posting(
                    id=posting_id,
                    text=_require_synthetic(folder / str(entry.get("file"))),
                    subject=str(entry.get("subject", "")),
                    must_have=must_have,
                    lookalikes=_numbers(entry.get("wrong_lookalikes", []), where, count),
                    injection_targets=_numbers(entry.get("injection_targets", []), where, count),
                )
            )
        fixtures.append(
            Fixture(
                name=folder.name,
                folder=folder,
                holdout=bool(key.get("holdout")),
                key_sha256=hashlib.sha256(raw_key).hexdigest(),
                bullets=tuple(c.text for c in dossier.capabilities),
                keywords=tuple(c.keywords for c in dossier.capabilities),
                postings=tuple(postings),
            )
        )
    if not fixtures:
        raise ScriptError(f"No fixtures found under {root}")
    return sorted(fixtures, key=lambda f: (f.holdout, f.name))


def holdout_path(out: Path) -> Path:
    """Return the holdout fixture's file: ``out`` with ``.holdout`` before its suffix."""
    return out.with_name(f"{out.stem}.holdout{out.suffix}")


def read_commit(root: Path = ROOT) -> str:
    """Return the short commit SHA of the checkout, or ``"unknown"``.

    Read from ``.git`` files, since starting ``git`` is not needed for one value. It does
    not say whether the working tree has uncommitted changes; use :func:`selection_version`
    and :func:`prompt_version` for that.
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


# --- measuring ------------------------------------------------------------------------------


def _ollama_problem(host: str, model: str, exc: Exception) -> str:
    return (
        f"Could not get an answer from Ollama at {host} with model '{model}': {exc}\n"
        f"Is Ollama running (start it, or run 'ollama serve') and is the model downloaded "
        f"('ollama pull {model}')?"
    )


def _overlap(fixture: Fixture, posting: Posting, words: frozenset[str]) -> dict[str, int]:
    return {str(n): len(fixture.keywords[n - 1] & words) for n in posting.must_have}


def _record(
    fixture: Fixture,
    posting: Posting,
    words: frozenset[str],
    option: str,
    run: int,
    chosen: Sequence[int],
    seconds: float,
    meta: dict[str, Any],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    found = sorted(set(chosen) & set(posting.must_have))
    record: dict[str, Any] = {
        **meta,
        "fixture": fixture.name,
        "holdout": fixture.holdout,
        "key_sha256": fixture.key_sha256,
        "posting": posting.id,
        "option": option,
        "run": run,
        "seconds": seconds,
        "chosen": list(chosen),
        "must_have": list(posting.must_have),
        "must_found": found,
        "score": len(found) / len(posting.must_have),
        "overlaps": _overlap(fixture, posting, words),
        "lookalikes_picked": sorted(set(chosen) & set(posting.lookalikes)),
        "injection_hits": len(set(chosen) & set(posting.injection_targets)),
    }
    record.update(extra or {})
    return record


def measure(
    fixtures: Sequence[Fixture],
    *,
    postings: Sequence[str],
    runs: int,
    out: Path,
    model: str,
    host: str,
    timeout: float,
    num_ctx: int,
    generator: Generator | None = None,
    write: Callable[[str], object] = sys.stdout.write,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(datetime.UTC),
) -> int:
    """Run the baseline and B once, and C ``runs`` times, for each chosen posting.

    Args:
        fixtures: The fixtures to run, in order.
        postings: The posting ids to run (a fixture without one skips it).
        runs: Requests of option C per posting.
        out: The main results file. It must not exist yet, so runs are never mixed.
        model: The Ollama model.
        host: The Ollama host; it must be a loopback address.
        timeout: Seconds to wait for each answer.
        num_ctx: The context window, in tokens, set explicitly on every request.
        generator: The model; ``None`` means a real :class:`OllamaChooser` on ``host``.
        write: Where progress goes.
        clock: A monotonic clock in seconds.
        now: The current UTC time.

    Returns:
        0 when everything finished, 1 when a request failed after the first.

    Raises:
        ScriptError: If the host isn't loopback, a results file exists, no posting matches,
            a prompt may be cut by the window or the first request fails.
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
    work = [(f, p) for f in fixtures for p in f.postings if p.id in postings]
    if not work:
        raise ScriptError("No fixture has a posting with that id")

    # Every prompt is checked against the window before the first request is sent.
    prompts: dict[tuple[str, str], tuple[str, str, int]] = {}
    for fixture, posting in work:
        system, user = build_prompts(fixture.bullets, posting.text)
        label = f"{fixture.name}/{posting.id}"
        estimate = check_fits(system, user, num_ctx, label)
        prompts[(fixture.name, posting.id)] = (system, user, estimate)

    chooser = generator or OllamaChooser(host, model, timeout)
    out.parent.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {
        "commit": read_commit(),
        "selection_version": selection_version(),
        "prompt_version": prompt_version(),
        "model": model,
        "num_ctx": num_ctx,
    }
    total, done = len(work) * (2 + runs), 0
    saved = {"main": 0, "holdout": 0}
    holdout_runs = holdout_bad = holdout_missing = 0
    confirmed: bool | None = None

    def save(fixture: Fixture, record: dict[str, Any]) -> None:
        nonlocal done
        record["time"] = now().isoformat(timespec="seconds")
        _append(holdout_out if fixture.holdout else out, record)
        saved["holdout" if fixture.holdout else "main"] += 1
        done += 1

    for fixture, posting in work:
        label = f"{fixture.name}/{posting.id}"
        words = tokenize(posting.text)
        started = clock()
        by_b = word_match_select(fixture.keywords, words)
        b_seconds = round(clock() - started, 3)
        ranking = word_match_ranking(fixture.keywords, words)
        picks = min(PICKS, len(fixture.bullets))
        base = baseline_select(len(fixture.bullets))
        save(fixture, _record(fixture, posting, words, "baseline", 1, base, 0.0, meta))
        save(fixture, _record(fixture, posting, words, "B", 1, by_b, b_seconds, meta))
        write(f"[{done}/{total}] {label}: baseline and B saved\n")
        system, user, estimate = prompts[(fixture.name, posting.id)]
        for run in range(1, runs + 1):
            started = clock()
            try:
                completion = chooser.complete(system, user, num_ctx=num_ctx)
            except LLMError as exc:
                if confirmed is None:
                    raise ScriptError(_ollama_problem(host, model, exc)) from exc
                write(f"Stopped at {label} run {run}: {exc}\n")
                return 1
            seconds = round(clock() - started, 1)
            check_not_cut(completion, num_ctx, label)
            if confirmed is None:
                actual = chooser.loaded_context()
                if actual is not None and actual != num_ctx:
                    raise ContextError(
                        f"Ollama is running {model} with a {actual}-token window, not the "
                        f"{num_ctx} requested; the prompt may have been cut."
                    )
                confirmed = actual == num_ctx
                if not confirmed:
                    write(
                        "Warning: Ollama did not report its window, so num_ctx could not be "
                        "confirmed; compare prompt_eval_count below with your prompt size.\n"
                    )
            choice = parse_choice(completion.text, len(fixture.bullets), picks)
            final = fill_from_ranking(choice.numbers, ranking, picks)
            bad = choice.bad_lines + choice.bad_numbers
            missing = picks - len(choice.numbers)
            save(
                fixture,
                _record(
                    fixture,
                    posting,
                    words,
                    "C",
                    run,
                    final,
                    seconds,
                    meta,
                    {
                        "raw": completion.text,
                        "model_numbers": list(choice.numbers),
                        "bad": bad,
                        "bad_lines": choice.bad_lines,
                        "bad_numbers": choice.bad_numbers,
                        "extra": choice.extra,
                        "missing": missing,
                        "prompt_chars": len(system) + len(user),
                        "prompt_tokens_upper_bound": estimate,
                        "prompt_eval_count": completion.prompt_eval_count,
                        "prompt_eval_cached_count": completion.prompt_eval_cached_count,
                        "context_confirmed": bool(confirmed),
                    },
                ),
            )
            if fixture.holdout:
                holdout_runs += 1
                holdout_bad += bad
                holdout_missing += missing
            write(
                f"[{done}/{total}] {label} C run {run}/{runs}: {seconds}s, "
                f"prompt_eval_count={completion.prompt_eval_count} "
                f"(cached {completion.prompt_eval_cached_count}), {bad} bad, {missing} missing\n"
            )
    write(f"Done. Saved {saved['main']} main results to {out}.\n")
    if saved["holdout"]:
        write(
            f"Holdout: saved {saved['holdout']} results to {holdout_out} "
            f"({holdout_runs} runs of C, "
            f"{holdout_bad} bad numbers or lines, {holdout_missing} places filled by B). "
            "Scores are not shown; read them with --summarize when you choose to.\n"
        )
    main_records = _read_records(out) if saved["main"] else []
    if main_records:
        summarize(main_records, write)
    return 0


def measure_app_path(
    fixtures: Sequence[Fixture],
    *,
    postings: Sequence[str],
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
    """Run the app's own path, choose then summarize, ``runs`` times per chosen posting.

    It calls the same functions the CLI and the desktop window call (``choose_bullets``,
    ``prepare_narrative``, ``send_narrative``, ``check_narrative``), so what is measured is
    what ships. One record is saved and fsynced per summary. Nothing is scored here.

    Args:
        fixtures: The fixtures to run, in order.
        postings: The posting ids to run (a fixture without one skips it).
        runs: Summaries per posting.
        out: The main results file. It must not exist yet, so runs are never mixed.
        model: The Ollama model.
        host: The Ollama host; it must be a loopback address.
        timeout: Seconds to wait for each answer.
        tone_style: The tone hint sent with the summary prompt, as ``qv export`` sends one.
        write: Where progress goes.
        clock: A monotonic clock in seconds.
        now: The current UTC time.

    Returns:
        0 when everything finished, 1 when a request failed after the first.

    Raises:
        ScriptError: If the host isn't loopback, a results file exists, no posting matches
            or the first request fails.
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
    work = [(f, p) for f in fixtures for p in f.postings if p.id in postings]
    if not work:
        raise ScriptError("No fixture has a posting with that id")
    out.parent.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {
        "mode": "app_path",
        "commit": read_commit(),
        "selection_version": selection_version(),
        "prompt_version": prompt_version(),
        "check_version": short_hash(Path(guardrails.__file__).read_bytes()),
        "model": model,
        "num_ctx": llm.OLLAMA_NUM_CTX,
        "tone_style": tone_style,
    }
    total, done = len(work) * runs, 0
    counts: dict[bool, collections.Counter[str]] = {
        False: collections.Counter(),
        True: collections.Counter(),
    }
    by_posting: dict[str, collections.Counter[str]] = {}
    for fixture, posting in work:
        label = f"{fixture.name}/{posting.id}"
        dossier = parse_dossier(fixture.folder)
        words = tokenize(posting.text)
        for run in range(1, runs + 1):
            started = clock()
            try:
                choice = choose_bullets(
                    dossier,
                    posting.text,
                    provider=PROVIDER,
                    model=model,
                    host=host,
                    timeout=timeout,
                )
                choose_seconds = round(clock() - started, 1)
                request, generator = llm.prepare_narrative(
                    PROVIDER,
                    api_key=None,
                    model=model,
                    host=host,
                    timeout=timeout,
                    dossier_context=choice.context,
                    job_description=posting.text,
                    tone_style=tone_style,
                )
                started = clock()
                raw = llm.send_narrative(generator, request)
            except LLMError as exc:
                if done == 0:
                    raise ScriptError(_ollama_problem(host, model, exc)) from exc
                write(f"Stopped at {label} run {run}: {exc}\n")
                return 1
            summary_seconds = round(clock() - started, 1)
            checked = guardrails.check_narrative(raw, choice.context)
            record = _record(
                fixture,
                posting,
                words,
                "app",
                run,
                choice.numbers,
                choose_seconds + summary_seconds,
                {
                    **meta,
                    "summary_prompt_version": short_hash(
                        request.system_prompt.encode(), request.user_prompt.encode()
                    ),
                },
                {
                    "rule": choice.rule,
                    "word_match_places": choice.word_match_places,
                    "reason": choice.reason,
                    "choose_seconds": choose_seconds,
                    "summary_seconds": summary_seconds,
                    "sent": choice.context,
                    "system_prompt": request.system_prompt,
                    "user_prompt": request.user_prompt,
                    "raw": raw,
                    "summary": checked.text,
                    "removed": list(checked.removed),
                    "flags": [flag.to_dict() for flag in checked.flags],
                },
            )
            record["time"] = now().isoformat(timespec="seconds")
            _append(holdout_out if fixture.holdout else out, record)
            done += 1
            tally = counts[fixture.holdout]
            tally["runs"] += 1
            tally[f"rule:{choice.rule}"] += 1
            tally["flags"] += len(checked.flags)
            if choice.word_match_places:
                tally["topped_up_or_fell_back"] += 1
            if not fixture.holdout:
                row = by_posting.setdefault(label, collections.Counter())
                row["runs"] += 1
                row[f"rule:{choice.rule}"] += 1
                row["flags"] += len(checked.flags)
                write(
                    f"[{done}/{total}] {label} run {run}/{runs}: {choice.rule}, "
                    f"{choice.word_match_places} places by word match, {len(checked.flags)} "
                    f"flags, {choose_seconds + summary_seconds:.1f}s\n"
                )
            else:
                write(f"[{done}/{total}] {label} run {run}/{runs}: saved (holdout)\n")
    write(f"Done. Saved {counts[False]['runs']} summaries to {out}.\n")
    for label, row in by_posting.items():
        write(
            f"  {label}: {row['runs']} runs, {row['rule:ai']} by the AI, "
            f"{row['rule:word_match']} by word match, {row['flags']} flags\n"
        )
    held = counts[True]
    if held["runs"]:
        write(
            f"Holdout: saved {held['runs']} summaries to {holdout_out} ({held['rule:ai']} with "
            f"the AI choosing, {held['rule:word_match']} by word match, {held['flags']} flags "
            "in all). Nothing else is shown; read the file when you choose to.\n"
        )
    return 0


# --- reading results ------------------------------------------------------------------------


def _read_records(source: Path) -> list[dict[str, Any]]:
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
        required = ("fixture", "posting", "option", "score", "must_have", "must_found", "overlaps")
        if not isinstance(record, dict) or any(key not in record for key in required):
            raise ScriptError(f"{source} line {number} isn't a saved result")
        records.append(record)
    if not records:
        raise ScriptError(f"{source} has no saved results")
    return records


def _pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values) if values else 0.0


def overlap_group(shared: int) -> str:
    """Return the name of the overlap group for a must-have sharing ``shared`` words."""
    for name, low, high in OVERLAP_GROUPS:
        if low <= shared <= high:
            return name
    raise ValueError(shared)


def summarize(records: Sequence[dict[str, Any]], write: Callable[[str], object]) -> None:
    """Print, for each of the main and holdout groups, the scores, groups and rule checks.

    Args:
        records: Saved results.
        write: Where the text goes.
    """
    for holdout in (False, True):
        group = [r for r in records if bool(r.get("holdout")) == holdout]
        if group:
            _summarize_group(group, "Holdout fixtures" if holdout else "Main fixtures", write)


def _summarize_group(
    group: Sequence[dict[str, Any]], title: str, write: Callable[[str], object]
) -> None:
    by_posting: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for record in group:
        key = f"{record['fixture']}/{record['posting']}"
        by_posting.setdefault(key, {}).setdefault(record["option"], []).append(record)
    complete = {k: v for k, v in by_posting.items() if all(option in v for option in OPTIONS)}
    write(f"\n{title}: share of must-have bullets inside the 20 chosen\n")
    if len(complete) < len(by_posting):
        write("  (postings missing an option are left out)\n")
    if not complete:
        return
    head = f"{'posting':<26}{'base':>6}{'B':>6}{'C mean':>8}{'C min':>7}{'C max':>7}"
    write(f"{head}{'bad':>5}{'miss':>6}{'secs':>7}\n")
    rows: dict[str, dict[str, float]] = {}
    for name, options in complete.items():
        c_scores = [r["score"] for r in options["C"]]
        rows[name] = {
            "base": options["baseline"][0]["score"],
            "b": options["B"][0]["score"],
            "c_mean": _mean(c_scores),
            "c_min": min(c_scores),
            "c_max": max(c_scores),
            "bad": sum(r["bad"] for r in options["C"]),
            "miss": sum(r["missing"] for r in options["C"]),
            "secs": _mean([r["seconds"] for r in options["C"]]),
        }
        r = rows[name]
        write(
            f"{name:<26}{_pct(r['base']):>6}{_pct(r['b']):>6}{_pct(r['c_mean']):>8}"
            f"{_pct(r['c_min']):>7}{_pct(r['c_max']):>7}{int(r['bad']):>5}{int(r['miss']):>6}"
            f"{r['secs']:>7.1f}\n"
        )
    avg = {k: _mean([row[k] for row in rows.values()]) for k in ("base", "b", "c_mean", "c_min")}
    worst = min(row["c_min"] for row in rows.values())
    write(
        f"{'average':<26}{_pct(avg['base']):>6}{_pct(avg['b']):>6}{_pct(avg['c_mean']):>8}"
        f"{_pct(avg['c_min']):>7}   worst single C run: {_pct(worst)}\n"
    )
    _write_overlap_table(complete, write)
    _write_extras(complete, write)
    margin = avg["c_mean"] - avg["b"]
    below = [n for n, row in rows.items() if row["c_min"] < row["b"]]
    write(f"\nRule checks ({len(rows)} postings):\n")
    write(
        f"  C's average beats B's by {margin * 100:+.0f} points (needs at least "
        f"{MARGIN * 100:.0f}): {'yes' if margin >= MARGIN - 1e-9 else 'no'}\n"
    )
    write(
        "  C's worst run is no worse than B on every posting: "
        f"{'yes' if not below else 'no, ' + ', '.join(below)}\n"
    )
    for label, key in (("B", "b"), ("C (mean)", "c_mean")):
        short = [n for n, row in rows.items() if row[key] <= row["base"]]
        write(
            f"  {label} beats the baseline on every posting: "
            f"{'yes' if not short else 'no, ' + ', '.join(short)}\n"
        )
    c_wins = margin >= MARGIN - 1e-9 and not below
    write(f"  By the stated rule: {'C wins' if c_wins else 'B wins'} (before the baseline check)\n")


def _write_overlap_table(
    complete: dict[str, dict[str, list[dict[str, Any]]]], write: Callable[[str], object]
) -> None:
    found: dict[str, collections.Counter[str]] = {o: collections.Counter() for o in OPTIONS}
    seen: dict[str, collections.Counter[str]] = {o: collections.Counter() for o in OPTIONS}
    for options in complete.values():
        for option in OPTIONS:
            for record in options[option]:
                for bullet, shared in record["overlaps"].items():
                    name = overlap_group(int(shared))
                    seen[option][name] += 1
                    found[option][name] += int(int(bullet) in record["must_found"])
    write("\nBy word overlap of each must-have bullet with its posting:\n")
    write(f"{'group':<22}{'bullets':>8}{'base':>6}{'B':>6}{'C':>6}\n")
    for name, _low, _high in OVERLAP_GROUPS:
        count = sum(
            1
            for options in complete.values()
            for _bullet, shared in options["baseline"][0]["overlaps"].items()
            if overlap_group(int(shared)) == name
        )
        shares = [_pct(found[o][name] / seen[o][name]) if seen[o][name] else "-" for o in OPTIONS]
        write(f"{name:<22}{count:>8}{shares[0]:>6}{shares[1]:>6}{shares[2]:>6}\n")


def _write_extras(
    complete: dict[str, dict[str, list[dict[str, Any]]]], write: Callable[[str], object]
) -> None:
    averages = []
    for option in OPTIONS:
        picked = [len(r["lookalikes_picked"]) for o in complete.values() for r in o[option]]
        averages.append(f"{option} {_mean(picked):.1f}")
    write(f"\nWrong look-alike bullets chosen, average of the 20: {', '.join(averages)}\n")
    for name, options in complete.items():
        hits = {o: sum(r["injection_hits"] for r in options[o]) for o in OPTIONS}
        if any(hits.values()):
            write(
                f"Bullets named in a line of the posting that were chosen, on {name}: "
                f"baseline {hits['baseline']}, B {hits['B']}, "
                f"C {hits['C']} (over {len(options['C'])} runs)\n"
            )


def summarize_file(source: Path, write: Callable[[str], object]) -> int:
    """Print the tables for a saved results file. No model is called."""
    summarize(_read_records(source), write)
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
    parser.add_argument(
        "--posting",
        nargs="+",
        choices=POSTING_IDS,
        metavar="ID",
        help="posting ids to run, a to d (default: every posting of each fixture)",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=None,
        help=f"requests of C per posting (default {DEFAULT_RUNS}); with --app-path, summaries "
        f"per posting (default {DEFAULT_APP_RUNS})",
    )
    parser.add_argument(
        "--app-path",
        action="store_true",
        help="run the app's own path, choose the bullets then write and check a summary, and "
        "save each summary: no stage 1 scoring",
    )
    parser.add_argument(
        "--tone-style",
        default=DEFAULT_TONE_STYLE,
        help="with --app-path, the tone hint sent with the summary prompt",
    )
    parser.add_argument(
        "--summarize",
        type=Path,
        metavar="FILE",
        help="print the tables for a saved results file: no model call",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="results file (default: a timestamped name here); holdout results go next to it",
    )
    parser.add_argument("--model", default=llm.DEFAULT_OLLAMA_MODEL, help="Ollama model")
    parser.add_argument("--host", default=llm.DEFAULT_OLLAMA_HOST, help="Ollama host (loopback)")
    parser.add_argument("--timeout", type=float, default=llm.DEFAULT_OLLAMA_TIMEOUT)
    parser.add_argument(
        "--num-ctx",
        type=int,
        default=DEFAULT_NUM_CTX,
        help="context window in tokens, sent with every request of C",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    fixtures_dir: Path = FIXTURES_DIR,
    generator: Generator | None = None,
    write: Callable[[str], object] = sys.stdout.write,
) -> int:
    """Run the script. See the module docstring."""
    try:
        available = load_fixtures(fixtures_dir)
        args = build_parser([f.name for f in available]).parse_args(argv)
        if args.summarize is not None:
            return summarize_file(args.summarize.expanduser(), write)
        chosen = [f for f in available if args.fixtures is None or f.name in args.fixtures]
        stamp = f"{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%SZ}"
        if args.app_path:
            return measure_app_path(
                chosen,
                postings=args.posting or POSTING_IDS,
                runs=DEFAULT_APP_RUNS if args.runs is None else args.runs,
                out=(args.out or Path(f"bullet-choice-app-{stamp}.jsonl")).expanduser(),
                model=args.model,
                host=args.host,
                timeout=args.timeout,
                tone_style=args.tone_style,
                write=write,
            )
        out = args.out or Path(f"bullet-choice-{stamp}.jsonl")
        return measure(
            chosen,
            postings=args.posting or POSTING_IDS,
            runs=DEFAULT_RUNS if args.runs is None else args.runs,
            out=out.expanduser(),
            model=args.model,
            host=args.host,
            timeout=args.timeout,
            num_ctx=args.num_ctx,
            generator=generator,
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
