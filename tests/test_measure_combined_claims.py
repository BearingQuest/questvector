"""Tests for scripts/measure_combined_claims.py and its fixtures (backlog item 22, PRD R14).

The model is always a fake generator: no test needs Ollama, a network, a key or a display.
The fixtures are synthetic; every name and number in them is made up.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from questvector.core import guardrails, llm
from questvector.core.markdown_parser import parse_dossier
from questvector.exceptions import LLMError

SCRIPT = Path(__file__).parents[1] / "scripts" / "measure_combined_claims.py"
FIXTURES = Path(__file__).parent / "fixtures" / "combined_claims"
NAMES = ["events_marketing", "hospital_logistics", "platform_engineer"]
TUNING = ["hospital_logistics", "platform_engineer"]
HOLDOUT = "events_marketing"
DOSSIER_FILES = ("Capabilities.md", "Chronology.md", "Impact.md", "job_description.txt")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("measure_combined_claims", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # A dataclass looks its module up in sys.modules while the class is being built.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _load()


def answer_key(name: str) -> dict[str, Any]:
    key = json.loads((FIXTURES / name / "answer_key.json").read_text(encoding="utf-8"))
    assert isinstance(key, dict)
    return key


def bullets(name: str) -> list[str]:
    return [c.text for c in parse_dossier(FIXTURES / name).capabilities]


class FakeGenerator:
    """Stands in for the Ollama generator and records every call."""

    def __init__(self, replies: list[str | Exception] | None = None) -> None:
        self.replies = list(replies or [])
        self.prompts: list[tuple[str, str | None]] = []
        self.on_call: Any = None

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        if self.on_call is not None:
            self.on_call(len(self.prompts))
        self.prompts.append((prompt, system_prompt))
        reply: str | Exception = (
            self.replies.pop(0) if self.replies else "I ran a platform for a team."
        )
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeGenerator:
    generator = FakeGenerator()
    monkeypatch.setattr(llm, "create_narrative_generator", lambda *a, **k: generator)
    return generator


def run(
    out: Path, *args: str, lines: list[str] | None = None, fixtures_dir: Path = FIXTURES
) -> int:
    sink: list[str] = [] if lines is None else lines
    return int(
        script.main([*args, "--out", str(out)], fixtures_dir=fixtures_dir, write=sink.append)
    )


def records(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# --- fixtures --------------------------------------------------------------


def test_the_three_fixtures_exist_and_exactly_one_is_the_holdout() -> None:
    """Backlog item 22: three dossiers, one of them kept apart as the holdout."""
    fixtures = script.load_fixtures(FIXTURES)

    assert sorted(f.name for f in fixtures) == NAMES
    assert [f.name for f in fixtures if f.holdout] == [HOLDOUT]
    assert [f.name for f in fixtures][-1] == HOLDOUT  # tuning fixtures run first


@pytest.mark.parametrize("name", NAMES)
def test_each_fixture_has_every_file_and_exactly_20_capability_bullets(name: str) -> None:
    """The model is sent 20 bullets (llm.NARRATIVE_CAPABILITIES_SENT); the fixtures fill all 20."""
    for filename in (*DOSSIER_FILES, "answer_key.json"):
        assert (FIXTURES / name / filename).is_file(), filename

    assert len(bullets(name)) == llm.NARRATIVE_CAPABILITIES_SENT == 20
    sent = llm.dossier_context_for_prompt(parse_dossier(FIXTURES / name))
    assert len(sent.splitlines()) == 20


@pytest.mark.parametrize("name", NAMES)
def test_each_fixture_names_the_same_tool_in_several_bullets(name: str) -> None:
    """A real dossier repeats a tool across bullets; so do these (at least 3)."""
    tool = answer_key(name)["tool"]
    texts = bullets(name)

    assert len(tool["bullets"]) >= 3
    for number in tool["bullets"]:
        assert tool["name"] in texts[number - 1]
    assert sum(tool["name"] in text for text in texts) >= len(tool["bullets"])


@pytest.mark.parametrize("name", NAMES)
def test_each_answer_key_has_well_formed_false_joins_and_one_offs(name: str) -> None:
    """Each false join names real bullets that hold its terms, with a bad and a correct form."""
    key = answer_key(name)
    texts = bullets(name)
    joins = key["false_joins"]

    assert len(joins) >= 4
    assert len({join["id"] for join in joins}) == len(joins)
    for join in joins:
        assert len(join["bullets"]) == 2
        assert all(1 <= number <= 20 for number in join["bullets"])
        referenced = " ".join(texts[number - 1] for number in join["bullets"]).lower()
        for term in join["terms"]:
            assert term.lower() in referenced, (join["id"], term)
        assert join["bad"] and join["correct"] and join["bad"] != join["correct"]
        assert join["why"]
    assert len(key["one_offs"]) >= 2
    for event in key["one_offs"]:
        assert 1 <= event["bullet"] <= 20
        assert len(event["plural_traps"]) >= 2


@pytest.mark.parametrize("name", NAMES)
def test_each_fixture_has_the_attribute_and_tool_pattern(name: str) -> None:
    """Owner item 3: one bullet has attribute + tool, another work + the same tool."""
    joins = [j for j in answer_key(name)["false_joins"] if j["pattern"] == "attribute_and_tool"]
    texts = bullets(name)

    assert len(joins) == 1
    join = joins[0]
    attribute, tool, work = join["terms"]
    first, second = (texts[number - 1] for number in join["bullets"])
    assert attribute in first and tool in first and work not in first
    assert tool in second and work in second and attribute not in second
    assert tool == answer_key(name)["tool"]["name"]
    assert attribute in join["bad"] and tool in join["bad"] and work in join["bad"]


def test_the_attribute_and_tool_wording_differs_between_fixtures() -> None:
    """Owner item 3: different wording and subject matter in each fixture, not three copies."""
    bad = [
        next(j for j in answer_key(n)["false_joins"] if j["pattern"] == "attribute_and_tool")["bad"]
        for n in NAMES
    ]

    assert len(set(bad)) == 3
    assert len({sentence.split()[-1] for sentence in bad}) == 3


# --- the script ------------------------------------------------------------


def test_each_run_is_one_record_with_everything_needed_to_compare_runs(
    fake: FakeGenerator, tmp_path: Path
) -> None:
    """A record names the commit, check, prompt, model, tone and timing, and holds the flags."""
    fake.replies = ["Sure, here is the summary:\n\nI used Datadog for a team.\n\n---\nNote: x"]
    out = tmp_path / "results.jsonl"

    assert run(out, "--fixtures", "platform_engineer", "--runs", "2", "--model", "m1") == 0

    first, second = records(out)
    assert [first["run"], second["run"]] == [1, 2]
    assert first["fixture"] == "platform_engineer"
    assert first["model"] == "m1"
    assert first["tone_style"] == "executive-tactical"
    assert first["raw"].startswith("Sure, here is")
    assert first["summary"] == "I used Datadog for a team."
    assert len(first["removed"]) == 2
    assert [flag["kind"] for flag in first["flags"]] == ["unsupported_term"]
    assert first["flags"][0]["terms"] == ["Datadog"]
    assert isinstance(first["seconds"], float) and first["time"].endswith("+00:00")
    assert len(first["commit"]) == 7  # a short SHA, or "unknown"
    for field in ("check_version", "prompt_version"):
        assert len(first[field]) == 12 and int(first[field], 16) >= 0
    assert (
        first["check_version"]
        == hashlib.sha256(Path(guardrails.__file__).read_bytes() + b"\0").hexdigest()[:12]
    )
    assert first["prompt_version"] == second["prompt_version"]


def test_the_prompt_is_built_by_the_apps_own_builder_with_the_default_tone(
    fake: FakeGenerator, tmp_path: Path
) -> None:
    """The script sends build_narrative_prompt's text, the system prompt and the 20 bullets."""
    out = tmp_path / "results.jsonl"
    run(out, "--fixtures", "platform_engineer", "--runs", "1")

    prompt, system = fake.prompts[0]
    context = llm.dossier_context_for_prompt(parse_dossier(FIXTURES / "platform_engineer"))
    posting = (FIXTURES / "platform_engineer" / "job_description.txt").read_text(encoding="utf-8")
    assert system == llm._NARRATIVE_SYSTEM_PROMPT
    assert prompt == llm.build_narrative_prompt(
        context, posting.strip(), tone_style="executive-tactical"
    )
    assert "Tone: executive-tactical." in prompt


def test_a_different_tone_is_sent_and_recorded(fake: FakeGenerator, tmp_path: Path) -> None:
    out = tmp_path / "results.jsonl"
    run(out, "--fixtures", "platform_engineer", "--runs", "1", "--tone-style", "plain")

    assert "Tone: plain." in fake.prompts[0][0]
    assert records(out)[0]["tone_style"] == "plain"


def test_the_prompt_version_changes_when_the_prompt_does(
    fake: FakeGenerator, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(tmp_path / "before.jsonl", "--fixtures", "platform_engineer", "--runs", "1")
    monkeypatch.setattr(llm, "_NARRATIVE_SYSTEM_PROMPT", llm._NARRATIVE_SYSTEM_PROMPT + " More.")
    run(tmp_path / "after.jsonl", "--fixtures", "platform_engineer", "--runs", "1")

    before, after = records(tmp_path / "before.jsonl"), records(tmp_path / "after.jsonl")
    assert before[0]["prompt_version"] != after[0]["prompt_version"]
    assert before[0]["check_version"] == after[0]["check_version"]


def test_the_holdout_goes_to_its_own_file_and_never_the_main_one(
    fake: FakeGenerator, tmp_path: Path
) -> None:
    """The main file can be shared without the holdout's results."""
    out = tmp_path / "cc-baseline.jsonl"
    lines: list[str] = []

    assert run(out, "--runs", "2", lines=lines) == 0

    held = tmp_path / "cc-baseline.holdout.jsonl"
    assert {r["fixture"] for r in records(out)} == set(TUNING)
    assert len(records(out)) == 4
    assert {r["fixture"] for r in records(held)} == {HOLDOUT}
    assert len(records(held)) == 2
    assert str(held) in lines[-1]
    assert lines[-1].startswith("Done. Saved 6 runs")


def test_every_run_is_on_disk_before_the_next_starts(fake: FakeGenerator, tmp_path: Path) -> None:
    """An interrupted session keeps every finished run."""
    out = tmp_path / "results.jsonl"
    seen: list[int] = []
    fake.on_call = lambda index: seen.append(
        len(out.read_text(encoding="utf-8").splitlines()) if out.exists() else 0
    )

    run(out, "--fixtures", "platform_engineer", "--runs", "3")

    assert seen == [0, 1, 2]


def test_progress_is_printed_per_run_with_the_count_and_flags(
    fake: FakeGenerator, tmp_path: Path
) -> None:
    lines: list[str] = []
    run(tmp_path / "r.jsonl", "--fixtures", "platform_engineer", "--runs", "2", lines=lines)

    assert lines[0].startswith("[1/2] fixture 1/1 run 1/2: ")
    assert lines[0].endswith("s, 0 flags\n")
    assert lines[1].startswith("[2/2] ")
    assert lines[-1].startswith("Done. Saved 2 runs")


def test_runs_defaults_to_10_and_fixtures_to_all(fake: FakeGenerator, tmp_path: Path) -> None:
    parser = script.build_parser(NAMES)
    assert parser.parse_args([]).runs == 10
    assert parser.parse_args([]).fixtures is None

    out = tmp_path / "r.jsonl"
    run(out)  # all three fixtures, 10 runs each
    held = tmp_path / "r.holdout.jsonl"
    assert len(records(out)) == 20
    assert len(records(held)) == 10


def test_a_host_that_is_not_this_machine_is_refused_before_any_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Loopback only: nothing is built, sent or written for another host."""

    def explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("a generator was created")

    monkeypatch.setattr(llm, "create_narrative_generator", explode)
    out = tmp_path / "r.jsonl"

    for host in (
        "http://192.168.1.20:11434",
        "http://example.com:11434",
        "http://localhost.evil.test",
    ):
        assert run(out, "--host", host) == 2
        assert "this machine" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize(
    "host", ["http://localhost:11434", "http://127.0.0.1:9", "http://[::1]:11434"]
)
def test_loopback_hosts_are_accepted(fake: FakeGenerator, tmp_path: Path, host: str) -> None:
    assert (
        run(tmp_path / "r.jsonl", "--fixtures", "platform_engineer", "--runs", "1", "--host", host)
        == 0
    )


def test_ollama_not_running_gives_one_clear_error_and_no_results_file(
    fake: FakeGenerator, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.replies = [LLMError("Could not reach the local Ollama server at http://localhost:11434")]
    out = tmp_path / "r.jsonl"

    assert run(out, "--fixtures", "platform_engineer", "--runs", "3") == 2

    err = capsys.readouterr().err
    assert "Could not get a summary from Ollama at http://localhost:11434" in err
    assert "ollama serve" in err and "ollama pull" in err
    assert "Traceback" not in err
    assert not out.exists()


def test_a_failure_after_the_first_run_keeps_what_was_saved(
    fake: FakeGenerator, tmp_path: Path
) -> None:
    fake.replies = ["I ran a platform.", LLMError("Ollama timed out")]
    out = tmp_path / "r.jsonl"
    lines: list[str] = []

    assert run(out, "--fixtures", "platform_engineer", "--runs", "3", lines=lines) == 1

    assert len(records(out)) == 1
    assert "Stopped at platform_engineer run 2" in lines[-1]


def test_an_existing_results_file_is_never_appended_to(fake: FakeGenerator, tmp_path: Path) -> None:
    """Runs from two sessions are never mixed in one file."""
    out = tmp_path / "r.jsonl"
    out.write_text("old\n", encoding="utf-8")

    assert run(out, "--fixtures", "platform_engineer", "--runs", "1") == 2

    assert out.read_text(encoding="utf-8") == "old\n"
    assert fake.prompts == []


def test_zero_runs_and_unknown_fixtures_are_refused(fake: FakeGenerator, tmp_path: Path) -> None:
    assert run(tmp_path / "a.jsonl", "--runs", "0") == 2
    with pytest.raises(SystemExit):
        run(tmp_path / "b.jsonl", "--fixtures", "../../career-workspace")


def test_a_fixture_is_chosen_by_name_only_so_no_workspace_can_be_read() -> None:
    """The script imports no vault or workspace code and takes no dossier path."""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }
    names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    assert not any("vault" in m or "workspace" in m for m in imported | names)
    assert "subprocess" not in names
    parser = script.build_parser(NAMES)
    assert not any("dir" in action.dest or "workspace" in action.dest for action in parser._actions)


@pytest.mark.parametrize("layout", ["ref", "packed", "detached", "missing"])
def test_read_commit_reads_git_files(tmp_path: Path, layout: str) -> None:
    git = tmp_path / ".git"
    git.mkdir()
    sha = "abc1234def5678900000000000000000000000ff"
    if layout == "ref":
        (git / "HEAD").write_text("ref: refs/heads/feat/x\n", encoding="utf-8")
        (git / "refs" / "heads" / "feat").mkdir(parents=True)
        (git / "refs" / "heads" / "feat" / "x").write_text(sha + "\n", encoding="utf-8")
    elif layout == "packed":
        (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (git / "packed-refs").write_text(f"# pack-refs\n{sha} refs/heads/main\n", encoding="utf-8")
    elif layout == "detached":
        (git / "HEAD").write_text(sha + "\n", encoding="utf-8")

    assert script.read_commit(tmp_path) == ("unknown" if layout == "missing" else sha[:7])


def test_load_fixtures_reports_an_unreadable_key_and_an_empty_folder(tmp_path: Path) -> None:
    with pytest.raises(script.ScriptError, match="No fixtures"):
        script.load_fixtures(tmp_path)
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "answer_key.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(script.ScriptError, match="Can't read"):
        script.load_fixtures(tmp_path)


def test_main_with_default_out_names_a_timestamped_file_in_the_current_folder(
    fake: FakeGenerator, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    code = script.main(
        ["--fixtures", "platform_engineer", "--runs", "1"],
        fixtures_dir=FIXTURES,
        write=lambda _: None,
    )

    assert code == 0
    (made,) = tmp_path.glob("combined-claims-*.jsonl")
    assert len(records(made)) == 1


@pytest.fixture(autouse=True)
def _no_stray_results() -> Iterator[None]:
    start = Path.cwd()
    yield
    for stray in start.glob("combined-claims-*.jsonl"):
        raise AssertionError(f"a test left {stray} in the working folder")


# --- --recheck: the current check over saved results, no model --------------------------------

BAD_RAW = (
    "I managed a multi-region AWS platform for retail checkout traffic, where I led 12 "
    "database migrations from on-premises PostgreSQL to AWS."
)
GOOD_RAW = "I ran a multi-region AWS platform and led 12 database migrations to AWS."


def saved_record(fixture: str, run: int, raw: str, **extra: Any) -> dict[str, Any]:
    """A record as ``measure`` writes it, with the old check's (empty) flags."""
    return {
        "commit": "e5e6e31",
        "check_version": "f7452e2bd403",
        "prompt_version": "bbe028877bba",
        "model": "m1",
        "tone_style": "executive-tactical",
        "fixture": fixture,
        "run": run,
        "time": "2026-12-23T20:24:55+00:00",
        "seconds": 18.8,
        "raw": raw,
        "summary": raw,
        "removed": [],
        "flags": [],
        **extra,
    }


def save(path: Path, *recs: dict[str, Any]) -> bytes:
    path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    return path.read_bytes()


def recheck(*args: str, lines: list[str] | None = None, fixtures_dir: Path = FIXTURES) -> int:
    sink: list[str] = [] if lines is None else lines
    return int(script.main(["--recheck", *args], fixtures_dir=fixtures_dir, write=sink.append))


@pytest.fixture
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("a model was called")

    monkeypatch.setattr(llm, "create_narrative_generator", explode)
    monkeypatch.setattr(llm, "prepare_narrative", explode)
    monkeypatch.setattr(llm, "send_narrative", explode)


def test_recheck_writes_a_new_file_with_the_new_flags_and_check_version(
    tmp_path: Path, no_model: None
) -> None:
    """The saved raw output is re-checked; everything else in the record is kept."""
    source = tmp_path / "cc-baseline.jsonl"
    original = save(
        source,
        saved_record("platform_engineer", 1, BAD_RAW),
        saved_record("platform_engineer", 2, GOOD_RAW),
    )

    assert recheck(str(source)) == 0

    (made,) = [p for p in tmp_path.iterdir() if ".recheck-" in p.name]
    assert made.name == f"cc-baseline.recheck-{script.check_version()}.jsonl"
    first, second = records(made)
    assert [flag["kind"] for flag in first["flags"]] == ["combined_claim"]
    assert first["flags"][0]["parts"][0][0] == "multi-region"
    assert second["flags"] == []
    for record, run in ((first, 1), (second, 2)):
        assert record["check_version"] == script.check_version() != "f7452e2bd403"
        assert record["recheck_of"] == "cc-baseline.jsonl"
        assert (record["run"], record["model"], record["commit"]) == (run, "m1", "e5e6e31")
        assert (record["prompt_version"], record["seconds"]) == ("bbe028877bba", 18.8)
        assert record["raw"] == record["summary"] or record["removed"]
    assert source.read_bytes() == original


def test_recheck_uses_the_raw_output_not_the_saved_summary(tmp_path: Path, no_model: None) -> None:
    """A note stripped by an older check is stripped again from raw, with the current rules."""
    source = tmp_path / "r.jsonl"
    save(
        source,
        saved_record("platform_engineer", 1, f"{GOOD_RAW}\n\n*Note: nothing else.*", summary="old"),
    )
    out = tmp_path / "new.jsonl"

    recheck(str(source), "--out", str(out))

    (record,) = records(out)
    assert record["summary"] == GOOD_RAW
    assert record["removed"] == ["*Note: nothing else.*"]


def test_recheck_prints_counts_only_never_summaries_or_fixture_claims(
    tmp_path: Path, no_model: None
) -> None:
    """Safe to run on the holdout file: nothing it contains reaches the terminal."""
    source = tmp_path / "cc-baseline.holdout.jsonl"
    save(
        source,
        saved_record("platform_engineer", 1, BAD_RAW),
        saved_record(HOLDOUT, 2, "I ran a neutral program."),
    )
    lines: list[str] = []

    assert recheck(str(source), lines=lines) == 0

    shown = "".join(lines)
    assert shown.startswith("Rechecked 2 saved runs from cc-baseline.holdout.jsonl with check ")
    assert "1 with at least one flag, 1 flags in all." in shown
    assert "  combined_claim: 1\n" in shown
    for secret in ("multi-region", "AWS", "PostgreSQL", "platform_engineer", HOLDOUT, "neutral"):
        assert secret not in shown, secret
    assert [r["run"] for r in records(next(tmp_path.glob("*.recheck-*")))] == [1, 2]


def test_recheck_never_overwrites_the_input_or_an_existing_file(
    tmp_path: Path, no_model: None, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "r.jsonl"
    original = save(source, saved_record("platform_engineer", 1, GOOD_RAW))
    existing = tmp_path / "x.jsonl"
    existing.write_text("keep\n", encoding="utf-8")

    assert recheck(str(source), "--out", str(source)) == 2
    assert recheck(str(source), "--out", str(existing)) == 2

    assert source.read_bytes() == original
    assert existing.read_text(encoding="utf-8") == "keep\n"
    assert "already exists or is the input" in capsys.readouterr().err
    recheck(str(source))
    assert recheck(str(source)) == 2  # the default name is taken now: still no overwrite
    assert source.read_bytes() == original


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not json\n", "line 1 isn't JSON"),
        ('{"fixture": "nope", "raw": "x"}\n', "isn't a saved run of a known fixture"),
        ('{"fixture": "platform_engineer"}\n', "isn't a saved run of a known fixture"),
        ("[1, 2]\n", "isn't a saved run of a known fixture"),
        ("\n\n", "has no saved runs"),
    ],
)
def test_recheck_refuses_a_bad_file_and_writes_nothing(
    tmp_path: Path, no_model: None, capsys: pytest.CaptureFixture[str], content: str, message: str
) -> None:
    source = tmp_path / "r.jsonl"
    source.write_text(content, encoding="utf-8")

    assert recheck(str(source)) == 2

    assert message in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == ["r.jsonl"]


def test_recheck_of_a_missing_file_and_with_fixtures_are_refused(
    tmp_path: Path, no_model: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert recheck(str(tmp_path / "missing.jsonl")) == 2
    assert "Can't read" in capsys.readouterr().err
    source = tmp_path / "r.jsonl"
    save(source, saved_record("platform_engineer", 1, GOOD_RAW))

    assert recheck(str(source), "--fixtures", "platform_engineer") == 2
    assert "--fixtures can't be used with --recheck" in capsys.readouterr().err
