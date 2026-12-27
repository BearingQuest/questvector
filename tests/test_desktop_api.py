"""Unit tests for questvector.desktop.app.Api.

These exercise the JS/Python bridge logic directly -- no pywebview runtime,
window, or display server is created or required.
"""

# ruff: noqa: RUF001
# The en dash is part of the resume date range under test.
from __future__ import annotations

import http.client
import json
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from confirm_send import OLLAMA_CONTEXT_ERROR, generate_confirmed, ollama_context_refusal
from export_text import pdf_text
from ollama_fake import FakeOllama

from questvector import cli
from questvector.core import vault
from questvector.desktop.app import Api


def test_launch_workspace_returns_ok_envelope(tmp_path: Path) -> None:
    """R18: a bridge method answers with an ok envelope."""
    api = Api()
    response = api.launch_workspace(str(tmp_path / "ws"))
    assert response["ok"] is True
    assert "workspace_dir" in response["data"]


def test_launch_workspace_returns_error_envelope_on_failure(tmp_path: Path) -> None:
    file_path = tmp_path / "not-a-dir"
    file_path.write_text("x", encoding="utf-8")

    api = Api()
    response = api.launch_workspace(str(file_path))

    assert response["ok"] is False
    assert "error" in response


def test_get_dossier_returns_parsed_sections(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    (workspace_dir / "Capabilities.md").write_text("## Cloud\n- AWS\n", encoding="utf-8")

    response = api.get_dossier(str(workspace_dir))

    assert response["ok"] is True
    assert response["data"]["capabilities"] == [{"domain": "Cloud", "text": "AWS"}]


def test_list_templates_returns_seven_starter_templates(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))

    response = api.list_templates(str(workspace_dir))

    assert response["ok"] is True
    assert len(response["data"]) == 7


def test_sync_ast_returns_match_result(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    (workspace_dir / "Capabilities.md").write_text(
        "## Cloud\n- AWS Terraform Kubernetes CI/CD\n", encoding="utf-8"
    )

    response = api.sync_ast(
        str(workspace_dir), "Looking for AWS Terraform Kubernetes", "devops-senior-mgr"
    )

    assert response["ok"] is True
    assert "g_force_score" in response["data"]


def test_sync_ast_unknown_template_returns_error_envelope(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))

    response = api.sync_ast(str(workspace_dir), "Some JD text", "does-not-exist")

    assert response["ok"] is False


def test_validate_template_returns_result_dict(tmp_path: Path) -> None:
    path = tmp_path / "t.yaml"
    path.write_text("categories:\n  - name: a\n    weight: 1.0\n", encoding="utf-8")

    api = Api()
    response = api.validate_template(str(path), False)

    assert response["ok"] is True
    assert response["data"]["valid"] is True


def test_export_bundle_writes_file(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))

    response = api.export_bundle(str(workspace_dir), "resume", "pdf")

    assert response["ok"] is True
    assert Path(response["data"]["output_path"]).exists()


def test_set_llm_key_and_generate_narrative_error_without_key(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))

    set_response = api.set_llm_key(str(workspace_dir), "pass", "anthropic", "")
    assert set_response["ok"] is True

    narrative_response = api.generate_narrative(str(workspace_dir), "some jd text", "pass")
    # A provider was stored but no real API key, so this must fail
    # gracefully, not crash.
    assert narrative_response["ok"] is False


def test_set_llm_key_unknown_provider_returns_error_envelope(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))

    response = api.set_llm_key(str(workspace_dir), "pass", "not-a-real-provider", "some-key")

    assert response["ok"] is False


def test_set_llm_key_ollama_needs_no_api_key(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))

    response = api.set_llm_key(str(workspace_dir), "pass", "ollama", "", "llama3.1")

    assert response["ok"] is True
    loaded = vault.load_vault(workspace_dir / ".questvector.vault", "pass")
    assert loaded.llm_provider == "ollama"
    assert loaded.llm_model == "llama3.1"
    assert loaded.api_key_for("ollama") is None


def test_generate_narrative_success_with_mocked_llm(tmp_path: Path) -> None:
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    vault.save_vault(
        workspace_dir / ".questvector.vault",
        "pass",
        vault.VaultData(llm_provider="anthropic", llm_api_keys={"anthropic": "sk-fake"}),
    )

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as mock_generator_cls:
        mock_generator_cls.return_value.generate.return_value = "Generated summary."
        response = generate_confirmed(api, workspace_dir, "some jd text", "pass")

    assert response["ok"] is True
    assert response["data"]["narrative"] == "Generated summary."


def test_generate_narrative_strips_and_flags_in_the_result(tmp_path: Path) -> None:
    """R14: the desktop result holds the cleaned text, what was removed and the flags."""
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    (workspace_dir / "Capabilities.md").write_text("## Cloud\n- Ran AWS\n", encoding="utf-8")
    vault.save_vault(
        workspace_dir / ".questvector.vault",
        "pass",
        vault.VaultData(llm_provider="anthropic", llm_api_keys={"anthropic": "sk-fake"}),
    )

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as mock_generator_cls:
        mock_generator_cls.return_value.generate.return_value = (
            "I ran AWS and Datadog.\n\n*Note: no SOC 2.*"
        )
        response = generate_confirmed(api, workspace_dir, "some jd text", "pass")

    assert response["ok"] is True
    data = response["data"]
    assert data["narrative"] == "I ran AWS and Datadog."
    assert data["removed"] == ["*Note: no SOC 2.*"]
    assert [(f["kind"], f["terms"]) for f in data["flags"]] == [("unsupported_term", ["Datadog"])]


def test_generate_narrative_reports_a_combined_claim_in_the_result(tmp_path: Path) -> None:
    """R14, backlog item 22: the desktop result carries the combined_claim flag and its parts."""
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    (workspace_dir / "Capabilities.md").write_text(
        "## Platform\n- Ran a multi-region Kubernetes platform\n- Moved 12 databases to AWS\n",
        encoding="utf-8",
    )
    vault.save_vault(
        workspace_dir / ".questvector.vault",
        "pass",
        vault.VaultData(llm_provider="anthropic", llm_api_keys={"anthropic": "sk-fake"}),
    )

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as mock_generator_cls:
        mock_generator_cls.return_value.generate.return_value = (
            "I led multi-region AWS database migrations."
        )
        response = generate_confirmed(api, workspace_dir, "some jd text", "pass")

    assert response["ok"] is True
    (flag,) = response["data"]["flags"]
    assert flag["kind"] == "combined_claim"
    assert flag["terms"] == ["multi-region", "AWS", "database"]
    assert flag["parts"] == [["multi-region"], ["AWS", "database"]]


def test_the_desktop_prompt_is_labelled_but_the_check_gets_the_unlabelled_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R14, backlog item 22: [E1] labels go to the model only; a label is never source text."""
    from questvector.desktop import app as desktop_app

    seen: dict[str, str] = {}
    real_send, real_check = desktop_app.send_narrative, desktop_app.check_narrative

    def spy_send(generator: object, request: object) -> str:
        seen["prompt"] = request.user_prompt  # type: ignore[attr-defined]
        return real_send(generator, request)  # type: ignore[arg-type]

    def spy_check(raw: str, sent_text: str) -> object:
        seen["sent"] = sent_text
        return real_check(raw, sent_text)

    monkeypatch.setattr(desktop_app, "send_narrative", spy_send)
    monkeypatch.setattr(desktop_app, "check_narrative", spy_check)
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    (workspace_dir / "Capabilities.md").write_text(
        "## Platform\n- Ran a multi-region Kubernetes platform\n- Moved 12 databases to AWS\n",
        encoding="utf-8",
    )
    vault.save_vault(
        workspace_dir / ".questvector.vault",
        "pass",
        vault.VaultData(llm_provider="anthropic", llm_api_keys={"anthropic": "sk-fake"}),
    )

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as mock_generator_cls:
        mock_generator_cls.return_value.generate.return_value = "I ran a platform."
        generate_confirmed(api, workspace_dir, "some jd text", "pass")

    assert (
        "[E1] Ran a multi-region Kubernetes platform\n[E2] Moved 12 databases to AWS"
        in (seen["prompt"])
    )
    assert seen["sent"] == "Ran a multi-region Kubernetes platform\nMoved 12 databases to AWS"


def test_generate_narrative_ollama_timeout_returns_error_instead_of_raising(tmp_path: Path) -> None:
    # A slow local model used to raise a raw TimeoutError through the bridge.
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    vault.save_vault(
        workspace_dir / ".questvector.vault",
        "pass",
        vault.VaultData(llm_provider="ollama", llm_model="llama3.1", llm_timeout=5.0),
    )

    with patch(
        "urllib.request.OpenerDirector.open", side_effect=TimeoutError("timed out")
    ) as mock_urlopen:
        response = api.generate_narrative(str(workspace_dir), "some jd text", "pass")

    assert response["ok"] is False
    assert "didn't finish within its 5-second limit" in response["error"]
    assert mock_urlopen.call_args.kwargs["timeout"] == 5.0


def test_list_llm_providers_includes_all_four() -> None:
    api = Api()
    response = api.list_llm_providers()

    assert response["ok"] is True
    ids = {provider["id"] for provider in response["data"]["providers"]}
    assert ids == {"anthropic", "openai", "gemini", "ollama"}
    ollama = next(p for p in response["data"]["providers"] if p["id"] == "ollama")
    assert ollama["is_local"] is True
    assert ollama["requires_api_key"] is False


def test_export_bundle_rejects_bad_names_and_writes_nothing_outside(tmp_path: Path) -> None:
    """R8, R18: a bad bundle name gets the error envelope and no file is written."""
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))
    before = {p for p in tmp_path.rglob("*")}

    for name in ["../x", "a/b", str(tmp_path / "abs"), "", "a" * 65, ".", ".."]:
        response = api.export_bundle(str(workspace_dir), name, "pdf")
        assert response["ok"] is False
        assert "Bundle name" in response["error"]

    assert {p for p in tmp_path.rglob("*")} == before


def _negated_workspace(tmp_path: Path) -> Path:
    workspace_dir = tmp_path / "ws"
    Api().launch_workspace(str(workspace_dir))
    (workspace_dir / "Capabilities.md").write_text(
        "## Cloud\n- AWS and Terraform automation\n- No hands-on Kubernetes\n", encoding="utf-8"
    )
    return workspace_dir


def test_sync_ast_matches_the_cli_json_and_includes_weak_categories(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R3: the bridge and `qv sync-ast --json` give one dict, with weak categories."""
    workspace_dir = _negated_workspace(tmp_path)
    jd_text = "Needs AWS, Terraform and Kubernetes"
    jd_path = tmp_path / "jd.txt"
    jd_path.write_text(jd_text, encoding="utf-8")
    argv = ["sync-ast", "--dir", str(workspace_dir), "--target", str(jd_path)]
    cli.main([*argv, "--template", "devops-senior-mgr", "--json"])
    cli_dict = json.loads(capsys.readouterr().out)

    response = Api().sync_ast(str(workspace_dir), jd_text, "devops-senior-mgr")

    assert response["ok"] is True
    assert response["data"] == cli_dict
    assert "weak_categories" in response["data"]
    assert response["data"]["negation_warnings"][0]["keywords"] == ["kubernetes"]
    assert all(c["counts_text"] for c in response["data"]["categories"])


def test_export_bundle_from_the_desktop_shows_counts_but_not_warnings(tmp_path: Path) -> None:
    """R8: a PDF exported from the window shows the asked counts and never the warnings."""
    workspace_dir = _negated_workspace(tmp_path)

    response = Api().export_bundle(
        str(workspace_dir),
        "scan",
        "pdf",
        "Needs AWS, Terraform and Kubernetes",
        "devops-senior-mgr",
    )

    assert response["ok"] is True
    text = pdf_text(Path(response["data"]["output_path"]))
    assert "template keywords in this posting are in your dossier" in text
    assert "No hands-on Kubernetes" in text  # the dossier body is exported as written
    assert "Check these lines" not in text
    assert "negat" not in text.lower()


def resume_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Api, Path]:
    import shutil
    from datetime import date

    from questvector.desktop import app

    workspace_dir = tmp_path / "ws"
    shutil.copytree(Path(__file__).parent / "fixtures" / "resume", workspace_dir)
    monkeypatch.setattr(app, "_today", lambda: date(2026, 11, 27))
    return Api(), workspace_dir


def test_export_bundle_resume_style_writes_a_resume_and_reports_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R9: the bridge's resume style writes the resume, with the cutoff and what it moved."""
    api, workspace_dir = resume_api(tmp_path, monkeypatch)

    response = api.export_bundle(str(workspace_dir), "cv", "pdf", None, None, "resume", 20)

    assert response["ok"] is True
    data = response["data"]
    assert data["style"] == "resume" and data["pdf_pages"] == 1
    assert data["notes"][0].startswith("Moved 1 role(s)")
    assert Path(data["output_path"]).read_bytes()[:5] == b"%PDF-"


def test_export_bundle_resume_style_errors_come_back_as_envelopes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R9: a missing Contact.md, a bad cutoff, a cutoff without the resume style or an unknown
    style each return an error envelope and write nothing."""
    api, workspace_dir = resume_api(tmp_path, monkeypatch)
    directory = str(workspace_dir)

    assert (
        "from 1 to 60"
        in api.export_bundle(directory, "cv", "docx", None, None, "resume", 0)["error"]
    )
    assert (
        "needs the resume style"
        in api.export_bundle(directory, "cv", "docx", None, None, "report", 20)["error"]
    )
    assert (
        "Unknown export style"
        in api.export_bundle(directory, "cv", "docx", None, None, "cv")["error"]
    )
    (workspace_dir / "Contact.md").unlink()
    missing = api.export_bundle(directory, "cv", "docx", None, None, "resume")
    assert missing["ok"] is False and str(workspace_dir / "Contact.md") in missing["error"]
    assert not (workspace_dir / "bundles").exists()


def test_export_bundle_defaults_to_the_report_style(tmp_path: Path) -> None:
    """R9: without a style the bridge exports the report, as before."""
    workspace_dir = tmp_path / "ws"
    api = Api()
    api.launch_workspace(str(workspace_dir))

    response = api.export_bundle(str(workspace_dir), "bundle", "docx")

    assert response["ok"] is True
    assert response["data"] == {"output_path": str(workspace_dir / "bundles" / "bundle.docx")}


def test_export_bundle_resume_docx_includes_the_file_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R10: a resume DOCX export from the window returns the check, failing or not."""
    api, workspace_dir = resume_api(tmp_path, monkeypatch)

    clean = api.export_bundle(str(workspace_dir), "cv", "docx", None, None, "resume", 20)

    assert clean["ok"] is True
    assert clean["data"]["check"]["passed"] is True
    assert clean["data"]["check"]["lines"][-1] == "Check PASS: 0 problem(s), 0 warning(s)"

    (workspace_dir / "Chronology.md").write_text(
        "## Lead — Acme (Jan 2020 – Present)\n- Mentored her to promotion\n", encoding="utf-8"
    )
    failing = api.export_bundle(str(workspace_dir), "cv2", "docx", None, None, "resume")

    assert failing["ok"] is True  # the file was written
    assert failing["data"]["check"]["passed"] is False
    assert Path(failing["data"]["output_path"]).exists()

    pdf = api.export_bundle(str(workspace_dir), "cv3", "pdf", None, None, "resume")
    assert pdf["data"]["check"] is None


def test_sync_ast_returns_the_relevance_keys(tmp_path: Path) -> None:
    """R3 (ADR-0033): the bridge returns coverage, relevance and the low-relevance level."""
    workspace_dir = _negated_workspace(tmp_path)

    response = Api().sync_ast(str(workspace_dir), "Needs AWS and Terraform", "devops-senior-mgr")
    data = response["data"]

    assert data["alert_level"] == "low_relevance"
    assert data["low_relevance"] is True
    assert (data["asked_template_count"], data["template_keyword_count"]) == (2, 36)
    assert data["relevance"] == 5.6
    assert data["relevance_text"] == "2 of 36 template keywords (6%)"
    assert "little of this template" in data["relevance_note"]
    assert data["coverage"] == data["g_force_score"]


def test_sync_ast_with_nothing_asked_has_no_coverage_number(tmp_path: Path) -> None:
    """R3 (ADR-0033): nothing asked: coverage is null and the text says nothing was found."""
    workspace_dir = _negated_workspace(tmp_path)

    data = Api().sync_ast(str(workspace_dir), "Needs welding", "devops-senior-mgr")["data"]

    assert data["coverage"] is None
    assert data["alert_level"] == "low_relevance"
    assert data["coverage_text"] == "no template keywords found in this posting"
    assert "no template keywords found" in data["relevance_note"].lower()
    assert "100%" not in data["coverage_text"] + data["relevance_note"]


def test_sync_ast_low_relevance_data_has_no_score_percentage(tmp_path: Path) -> None:
    """R3 (ADR-0033): what the window shows for a low-relevance result carries no percentage.

    The window reads `coverage_text`, `category_coverage_texts` and, for the gauge,
    `low_relevance` (it shows "--"); `coverage` itself stays in the data.
    """
    workspace_dir = _negated_workspace(tmp_path)

    data = Api().sync_ast(str(workspace_dir), "Needs AWS and Terraform", "devops-senior-mgr")[
        "data"
    ]

    assert data["low_relevance"] is True
    assert data["coverage"] == 100.0
    assert data["coverage_text"] == "not scored (low relevance)"
    assert set(data["category_coverage_texts"]) == {"-"}
    assert "%" not in data["coverage_text"] + "".join(data["category_coverage_texts"])


# --- R13: show, then confirm with a token (ADR-0034) ---------------------------------

_KEY = "sk-fake-key-for-the-bridge"
_JD = "Looking for AWS Terraform experience"


def _workspace_with_vault(tmp_path: Path, data: vault.VaultData) -> Path:
    workspace_dir = tmp_path / "ws"
    Api().launch_workspace(str(workspace_dir))
    (workspace_dir / "Capabilities.md").write_text(
        "## Cloud\n- Ran AWS with Terraform\n", encoding="utf-8"
    )
    vault.save_vault(workspace_dir / ".questvector.vault", "pass", data)
    return workspace_dir


def _anthropic_workspace(tmp_path: Path) -> Path:
    data = vault.VaultData(llm_provider="anthropic", llm_api_keys={"anthropic": _KEY})
    return _workspace_with_vault(tmp_path, data)


def _ollama_ok() -> MagicMock:
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps(
        {"response": "I ran AWS."}
    ).encode()
    return response


def test_preview_narrative_shows_the_request_and_sends_nothing(tmp_path: Path) -> None:
    """R13: step 1 returns provider, model, destination, both prompts and a token; no call."""
    workspace_dir = _anthropic_workspace(tmp_path)

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as generator_cls:
        response = Api().preview_narrative(str(workspace_dir), _JD, "pass")

    assert response["ok"] is True
    data = response["data"]
    generator_cls.return_value.generate.assert_not_called()
    assert data["remote"] is True
    assert data["provider"] == "anthropic"
    assert data["destination"] == "api.anthropic.com"
    assert "Ran AWS with Terraform" in data["user_prompt"]
    assert _JD in data["user_prompt"]
    assert data["system_prompt"].startswith("You are a career narrative assistant")
    assert len(data["token"]) == 64
    assert _KEY not in json.dumps(response)


def test_generate_narrative_sends_the_previewed_text_with_the_token(tmp_path: Path) -> None:
    """R13: with the matching token it sends, and the generator gets exactly the shown prompts."""
    workspace_dir = _anthropic_workspace(tmp_path)
    api = Api()

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as generator_cls:
        generate = generator_cls.return_value.generate
        generate.return_value = "I ran AWS."
        preview = api.preview_narrative(str(workspace_dir), _JD, "pass")["data"]
        response = api.generate_narrative(str(workspace_dir), _JD, "pass", preview["token"])

    assert response["ok"] is True
    assert generate.call_args.args[0] == preview["user_prompt"]
    assert generate.call_args.kwargs["system_prompt"] == preview["system_prompt"]


@pytest.mark.parametrize("token", ["", "0" * 64, "not-a-token", "tôken-ünïcode", None, 123])
def test_generate_narrative_refuses_a_missing_or_wrong_token(tmp_path: Path, token: object) -> None:
    """R13: a remote request without the matching token sends nothing and never raises."""
    workspace_dir = _anthropic_workspace(tmp_path)

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as generator_cls:
        response = Api().generate_narrative(str(workspace_dir), _JD, "pass", token)  # type: ignore[arg-type]

    assert response["ok"] is False
    assert "Nothing was sent" in response["error"]
    generator_cls.return_value.generate.assert_not_called()


def test_generate_narrative_without_the_token_argument_sends_nothing(tmp_path: Path) -> None:
    """R13: the old three-argument call can no longer reach a remote provider."""
    workspace_dir = _anthropic_workspace(tmp_path)

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as generator_cls:
        response = Api().generate_narrative(str(workspace_dir), _JD, "pass")

    assert response["ok"] is False
    generator_cls.return_value.generate.assert_not_called()


@pytest.mark.parametrize("change", ["dossier", "posting", "model"])
def test_generate_narrative_refuses_when_the_request_changed_after_the_preview(
    tmp_path: Path, change: str
) -> None:
    """R13: a dossier, posting or model changed between the steps sends nothing."""
    workspace_dir = _anthropic_workspace(tmp_path)
    api = Api()
    jd = _JD

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as generator_cls:
        token = api.preview_narrative(str(workspace_dir), jd, "pass")["data"]["token"]
        if change == "dossier":
            (workspace_dir / "Capabilities.md").write_text(
                "## Cloud\n- Ran AWS with Terraform\n- Also ran Kubernetes\n", encoding="utf-8"
            )
        elif change == "posting":
            jd = _JD + " and Kubernetes"
        else:
            vault.save_vault(
                workspace_dir / ".questvector.vault",
                "pass",
                vault.VaultData(
                    llm_provider="anthropic",
                    llm_model="another-model",
                    llm_api_keys={"anthropic": _KEY},
                ),
            )
        response = api.generate_narrative(str(workspace_dir), jd, "pass", token)

    assert response["ok"] is False
    assert "no longer matches" in response["error"]
    generator_cls.return_value.generate.assert_not_called()


def test_preview_narrative_errors_stay_in_the_envelope(tmp_path: Path) -> None:
    workspace_dir = _workspace_with_vault(tmp_path, vault.VaultData())

    no_provider = Api().preview_narrative(str(workspace_dir), _JD, "pass")
    wrong_pass = Api().preview_narrative(str(workspace_dir), _JD, "wrong")

    assert no_provider["ok"] is False
    assert "No LLM provider" in no_provider["error"]
    assert wrong_pass["ok"] is False


def test_loopback_ollama_needs_no_token_and_the_window_is_told(tmp_path: Path) -> None:
    """R13: local Ollama is unchanged: no confirmation, sent without a token, with a notice."""
    workspace_dir = _workspace_with_vault(
        tmp_path, vault.VaultData(llm_provider="ollama", llm_model="m")
    )
    api = Api()

    with patch("urllib.request.OpenerDirector.open", return_value=_ollama_ok()) as mock_urlopen:
        preview = api.preview_narrative(str(workspace_dir), _JD, "pass")
        mock_urlopen.assert_not_called()  # step 1 never sends
        response = api.generate_narrative(str(workspace_dir), _JD, "pass")

    assert preview["data"]["remote"] is False
    assert "is on this machine: nothing leaves it." in preview["data"]["notice"]
    assert response["ok"] is True
    assert response["data"]["narrative"] == "I ran AWS."
    mock_urlopen.assert_called_once()


def test_ollama_on_another_host_is_remote_in_the_window_too(tmp_path: Path) -> None:
    """R13: a non-loopback Ollama host needs the token, like the three cloud providers."""
    workspace_dir = _workspace_with_vault(
        tmp_path,
        vault.VaultData(llm_provider="ollama", llm_model="m", llm_host="http://192.0.2.1:11434"),
    )
    api = Api()

    with patch("urllib.request.OpenerDirector.open", return_value=_ollama_ok()) as mock_urlopen:
        preview = api.preview_narrative(str(workspace_dir), _JD, "pass")
        refused = api.generate_narrative(str(workspace_dir), _JD, "pass", "")
        mock_urlopen.assert_not_called()
        sent = api.generate_narrative(str(workspace_dir), _JD, "pass", preview["data"]["token"])

    assert preview["data"]["remote"] is True
    assert preview["data"]["destination"] == "http://192.0.2.1:11434"
    assert preview["data"]["display_name"] == "Ollama (remote host)"
    assert preview["data"]["notice"] is None
    assert refused["ok"] is False
    assert sent["ok"] is True


def test_a_posting_too_long_for_ollama_is_refused_in_both_steps_and_sends_nothing(
    tmp_path: Path,
) -> None:
    """Backlog item 26: the window gets the refusal in the envelope, with no text echoed."""
    workspace_dir = _workspace_with_vault(
        tmp_path, vault.VaultData(llm_provider="ollama", llm_model="m")
    )
    long_jd = "ZEBRA-MARKER-7731 " + "word " * 20000
    api = Api()

    with patch("urllib.request.OpenerDirector.open") as mock_urlopen:
        preview = api.preview_narrative(str(workspace_dir), long_jd, "pass")
        generated = api.generate_narrative(str(workspace_dir), long_jd, "pass")

    mock_urlopen.assert_not_called()
    for response in (preview, generated):
        assert response["ok"] is False
        assert "The job posting is too long" in response["error"]
        assert "export without the AI summary" in response["error"]
        assert "ZEBRA-MARKER-7731" not in json.dumps(response)


def test_a_normal_posting_still_previews_and_sends_for_local_ollama(tmp_path: Path) -> None:
    workspace_dir = _workspace_with_vault(
        tmp_path, vault.VaultData(llm_provider="ollama", llm_model="m")
    )
    api = Api()

    with patch("urllib.request.OpenerDirector.open", return_value=_ollama_ok()) as mock_urlopen:
        preview = api.preview_narrative(str(workspace_dir), _JD, "pass")
        generated = api.generate_narrative(str(workspace_dir), _JD, "pass")

    assert preview["ok"] is True
    assert generated["ok"] is True
    sent = json.loads(mock_urlopen.call_args.args[0].data)
    assert sent["options"]["num_ctx"] == 16384


def test_ollamas_own_refusal_of_a_long_prompt_reaches_the_window(tmp_path: Path) -> None:
    """Backlog item 26: the bridge returns the refusal in the envelope, never raises."""
    workspace_dir = _workspace_with_vault(
        tmp_path, vault.VaultData(llm_provider="ollama", llm_model="m")
    )
    refusal = ollama_context_refusal()

    with patch("urllib.request.OpenerDirector.open", side_effect=refusal):
        response = Api().generate_narrative(str(workspace_dir), _JD, "pass")

    assert response["ok"] is False
    assert "Ollama refused the request" in response["error"]
    assert OLLAMA_CONTEXT_ERROR in response["error"]
    assert "export without the AI summary" in response["error"]


# --- R31: which bullets are sent (ADR-0038) ----------------------------------------------------

# 30 bullets: 25 about nothing in the posting, then five that echo it ("AWS Terraform").
_LONG = (
    "## Cloud\n"
    + "".join(f"- Managed unrelated duty number {n:02d}\n" for n in range(1, 26))
    + "".join(f"- Ran AWS Terraform platform number {n}\n" for n in range(26, 31))
)


def _long_workspace(tmp_path: Path, data: vault.VaultData) -> Path:
    workspace_dir = _workspace_with_vault(tmp_path, data)
    (workspace_dir / "Capabilities.md").write_text(_LONG, encoding="utf-8")
    return workspace_dir


_LOCAL = vault.VaultData(llm_provider="ollama", llm_model="m")


def test_a_local_preview_calls_no_model_and_shows_only_the_request_that_will_go_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R31, R13: the window never shows a summary prompt that is not the one that will be sent."""
    workspace_dir = _long_workspace(tmp_path, _LOCAL)
    fake = FakeOllama(choice="11, 12", summary="I ran AWS.").install(monkeypatch)
    api = Api()

    preview = api.preview_narrative(str(workspace_dir), _JD, "pass")

    assert fake.requests == []  # the preview calls no model
    shown = preview["data"]
    assert shown["pending_choice"] is True and shown["bullet_choice"] is None
    assert shown["remote"] is False and shown["token"] == ""
    assert "several minutes" in shown["notice"] and "30 capability bullets" in shown["notice"]
    assert "about a minute" not in shown["notice"]
    assert "Dossier excerpts:" not in shown["user_prompt"]  # not the summary prompt
    assert "\n30. Ran AWS Terraform platform number 30" in shown["user_prompt"]

    generated = api.generate_narrative(str(workspace_dir), _JD, "pass")

    first, second = fake.requests
    assert first["kind"] == "choice" and second["kind"] == "summary"
    # what the preview showed is exactly what went first
    assert first["payload"]["prompt"] == f"{shown['system_prompt']}\n\n{shown['user_prompt']}"
    assert generated["ok"] is True
    chosen = generated["data"]["bullet_choice"]
    assert chosen["rule"] == "ai" and chosen["word_match_places"] == 18
    assert chosen["reason"] == "too_few_numbers" and len(chosen["chosen"]) == 20
    assert "chosen by the local AI model" in chosen["message"]


def test_the_check_and_the_summary_request_use_exactly_the_chosen_bullets_in_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R31, R14: the text sent, the text shown and the text checked are one string."""
    from questvector.desktop import app as desktop_app

    workspace_dir = _long_workspace(tmp_path, _LOCAL)
    numbers = ", ".join(str(n) for n in range(11, 31))
    fake = FakeOllama(choice=numbers, summary="I ran AWS.").install(monkeypatch)
    seen: list[str] = []
    real_check = desktop_app.check_narrative
    monkeypatch.setattr(
        desktop_app,
        "check_narrative",
        lambda raw, sent: (seen.append(sent), real_check(raw, sent))[1],
    )

    response = Api().generate_narrative(str(workspace_dir), _JD, "pass")

    prompt = fake.requests[1]["payload"]["prompt"]
    assert response["ok"] is True
    (context,) = seen
    assert context.splitlines()[0] == "Managed unrelated duty number 11"
    assert len(context.splitlines()) == 20
    for number, line in enumerate(context.splitlines(), start=1):
        assert f"[E{number}] {line}" in prompt
    assert "duty number 10" not in prompt


def test_a_remote_provider_gets_word_match_and_the_token_still_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R31, ADR-0034: word match gives the same 20 in both steps, so the token still matches."""
    from questvector.desktop import app as desktop_app

    workspace_dir = _long_workspace(
        tmp_path, vault.VaultData(llm_provider="anthropic", llm_api_keys={"anthropic": _KEY})
    )
    fake = FakeOllama().install(monkeypatch)
    seen: list[str] = []
    real_check = desktop_app.check_narrative
    monkeypatch.setattr(
        desktop_app,
        "check_narrative",
        lambda raw, sent: (seen.append(sent), real_check(raw, sent))[1],
    )
    api = Api()

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as generator_cls:
        generator_cls.return_value.generate.return_value = "I ran AWS."
        preview = api.preview_narrative(str(workspace_dir), _JD, "pass")["data"]
        again = api.preview_narrative(str(workspace_dir), _JD, "pass")["data"]
        response = api.generate_narrative(str(workspace_dir), _JD, "pass", preview["token"])

    assert fake.requests == []
    assert preview["token"] == again["token"] and preview["pending_choice"] is False
    assert preview["bullet_choice"]["rule"] == "word_match"
    assert preview["bullet_choice"]["reason"] == "remote"
    assert len(preview["bullet_choice"]["chosen"]) == 20
    assert response["ok"] is True
    assert generator_cls.return_value.generate.call_args.args[0] == preview["user_prompt"]
    assert response["data"]["bullet_choice"] == preview["bullet_choice"]
    (context,) = seen
    assert all(f"Ran AWS Terraform platform number {n}" in context for n in range(26, 31))
    assert context == "\n".join(
        line.split("] ", 1)[1]
        for line in preview["user_prompt"].splitlines()
        if line.startswith("[E")
    )


@pytest.mark.parametrize("change", ["dossier", "posting"])
def test_a_changed_dossier_or_posting_still_sends_nothing_with_the_new_choice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """R31, R13: the bullets are chosen again at send time, so a change shows as a new token."""
    workspace_dir = _long_workspace(
        tmp_path, vault.VaultData(llm_provider="anthropic", llm_api_keys={"anthropic": _KEY})
    )
    fake = FakeOllama().install(monkeypatch)
    api = Api()
    jd = _JD

    with patch("questvector.core.llm.AnthropicNarrativeGenerator") as generator_cls:
        token = api.preview_narrative(str(workspace_dir), jd, "pass")["data"]["token"]
        if change == "dossier":
            (workspace_dir / "Capabilities.md").write_text(
                _LONG + "- Ran AWS Terraform platform number 31\n", encoding="utf-8"
            )
        else:
            jd = _JD + " and Kubernetes"
        response = api.generate_narrative(str(workspace_dir), jd, "pass", token)

    assert response["ok"] is False and "no longer matches" in response["error"]
    generator_cls.return_value.generate.assert_not_called()
    assert fake.requests == []


def test_a_local_server_that_cannot_answer_the_choice_returns_todays_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R31: unreachable, missing model or timeout stop in the envelope, with no summary request."""
    workspace_dir = _long_workspace(tmp_path, _LOCAL)
    fake = FakeOllama(choice=urllib.error.URLError("refused")).install(monkeypatch)

    response = Api().generate_narrative(str(workspace_dir), _JD, "pass")

    assert response["ok"] is False
    assert "Could not reach the local Ollama server" in response["error"]
    assert [request["kind"] for request in fake.requests] == ["choice"]


def test_a_short_dossier_previews_the_summary_request_and_names_the_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R31: 20 bullets or fewer: no first request, no pending step, rule "all"."""
    workspace_dir = _workspace_with_vault(tmp_path, _LOCAL)
    fake = FakeOllama(summary="I ran AWS.").install(monkeypatch)
    api = Api()

    preview = api.preview_narrative(str(workspace_dir), _JD, "pass")["data"]
    response = api.generate_narrative(str(workspace_dir), _JD, "pass")

    assert preview["pending_choice"] is False and preview["bullet_choice"]["rule"] == "all"
    assert "Dossier excerpts:" in preview["user_prompt"]
    assert [request["kind"] for request in fake.requests] == ["summary"]
    assert response["data"]["bullet_choice"]["rule"] == "all"


@pytest.mark.parametrize(
    "failure", [ConnectionResetError("reset by peer"), http.client.IncompleteRead(b"par")]
)
@pytest.mark.parametrize("step", ["choice", "summary"])
def test_a_connection_lost_while_a_reply_is_read_returns_an_error_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: BaseException, step: str
) -> None:
    """R31: the bridge never raises: an error in the envelope, no summary, no fallback."""
    workspace_dir = _long_workspace(tmp_path, _LOCAL)
    if step == "choice":
        fake = FakeOllama(choice=failure)
    else:
        fake = FakeOllama(choice=", ".join(str(n) for n in range(11, 31)), summary=failure)  # type: ignore[arg-type]
    fake.install(monkeypatch)

    response = Api().generate_narrative(str(workspace_dir), _JD, "pass")

    assert response["ok"] is False
    assert "was lost while its reply was being read" in response["error"]
    assert [r["kind"] for r in fake.requests] == (
        ["choice"] if step == "choice" else ["choice", "summary"]
    )
