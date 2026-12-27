"""The desktop window's page: strict CSP, no inline code, and data rendered as text.

R18: the window renders dossier, template and error text as text, under a
strict Content-Security-Policy (ADR-0029).
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

WEB_DIR = Path(__file__).resolve().parents[1] / "questvector" / "desktop" / "web"

EXPECTED_CSP = {
    "default-src": "'none'",
    "script-src": "'self' 'unsafe-eval'",
    "style-src": "'self'",
    "img-src": "'self'",
    "font-src": "'self'",
    "connect-src": "'none'",
    "base-uri": "'none'",
    "form-action": "'none'",
}

BANNED_JS = ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"]


class _PageScan(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.csp_values: list[str] = []
        self.inline_script = False
        self.style_tags = 0
        self.style_attrs = 0
        self.event_handlers: list[str] = []
        self.export_format_values: list[str] = []
        self.export_format_selected: list[str] = []
        self._in_script = False
        self._in_export_format = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "select":
            self._in_export_format = values.get("id") == "export-format"
        if tag == "option" and self._in_export_format:
            self.export_format_values.append(values.get("value") or "")
            if "selected" in values:
                self.export_format_selected.append(values.get("value") or "")
        if tag == "meta" and (values.get("http-equiv") or "").lower() == (
            "content-security-policy"
        ):
            self.csp_values.append(values.get("content") or "")
        if tag == "script":
            self._in_script = True
            if "src" not in values:
                self.inline_script = True
        if tag == "style":
            self.style_tags += 1
        for name, _ in attrs:
            if name == "style":
                self.style_attrs += 1
            if name.startswith("on"):
                self.event_handlers.append(name)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False
        if tag == "select":
            self._in_export_format = False

    def handle_data(self, data: str) -> None:
        if self._in_script and data.strip():
            self.inline_script = True


def _scan_index() -> _PageScan:
    scan = _PageScan()
    scan.feed((WEB_DIR / "index.html").read_text(encoding="utf-8"))
    return scan


def test_index_has_exactly_the_agreed_csp() -> None:
    scan = _scan_index()
    assert len(scan.csp_values) == 1
    directives = [d.strip() for d in scan.csp_values[0].split(";") if d.strip()]
    parsed = dict(d.split(None, 1) for d in directives)
    assert len(directives) == len(parsed)
    assert parsed == EXPECTED_CSP


def test_index_has_no_inline_code_or_handlers() -> None:
    scan = _scan_index()
    assert not scan.inline_script
    assert scan.style_tags == 0
    assert scan.style_attrs == 0
    assert scan.event_handlers == []


@pytest.mark.parametrize("api", BANNED_JS)
def test_app_js_never_inserts_markup(api: str) -> None:
    """A text scan: a guardrail against reintroducing markup sinks, not proof of safety."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert re.search(re.escape(api), source) is None


def test_scan_result_has_places_for_counts_warnings_and_weak_categories() -> None:
    """R3: the window has the count line, weak categories and the negation list, filled as text."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    for element_id in (
        "gauge-counts",
        "gauge-relevance",
        "relevance-note",
        "weak-categories-list",
        "negation-list",
    ):
        assert f'id="{element_id}"' in html
        assert f'"{element_id}"' in source
    for key in (
        "counts_text",
        "weak_categories",
        "negation_warnings",
        "relevance_text",
        "relevance_note",
    ):
        assert key in source


def test_gauge_has_a_low_relevance_state_with_a_word_and_a_muted_color() -> None:
    """R3 (ADR-0033): LOW_RELEVANCE shows the words "LOW RELEVANCE", muted, with no number."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert '"low_relevance"' in source
    assert "LOW RELEVANCE" in source
    assert "var(--hud-text-dim)" in source
    assert "coverage === null" in source  # nothing asked: no number
    assert "result.low_relevance ? null" in source  # not scored: the gauge shows "--"
    assert "category_coverage_texts" in source


def test_gauge_hides_its_fill_when_there_is_nothing_to_show() -> None:
    """R3: not scored (null) or 0 must not leave the round cap's dot at the 100% end of the arc."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert re.search(r'fill\.style\.display\s*=\s*shown <= 0 \? "none" : ""', source)
    assert "const shown = coverage === null ? 0 : coverage;" in source


def test_narrative_result_has_places_for_removed_text_and_flags() -> None:
    """R14: the window lists what the output check removed and flagged, filled as text."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    for element_id in ("narrative-removed", "narrative-flags"):
        assert f'id="{element_id}"' in html
        assert f'"{element_id}"' in source
    assert "response.data" in source and "flag.sentence" in source


def test_export_panel_has_a_style_choice_a_cutoff_box_and_a_notes_list() -> None:
    """R9: the export panel offers the resume style and cutoff, and lists what was left out."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    for element_id in ("export-style", "export-cutoff", "export-notes"):
        assert f'id="{element_id}"' in html
        assert f'"{element_id}"' in source
    assert 'value="resume"' in html
    assert "api.export_bundle(" in source and "style, cutoffYears" in source


def test_export_format_lists_docx_first_and_selects_it() -> None:
    """R8: the window opens on DOCX, the default format; PDF stays on the list."""
    scan = _scan_index()

    assert scan.export_format_values == ["docx", "pdf"]
    assert scan.export_format_selected == ["docx"]


def test_export_shows_the_file_check_lines_and_failure_as_text() -> None:
    """R10: the window lists the file check's lines and says when the check failed."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")

    assert "check.lines" in source
    assert "FILE CHECK FAILED" in source


def test_send_panel_exists_hidden_and_has_send_and_cancel() -> None:
    """R13: the confirmation panel is in the page, starts hidden and has Send and Cancel."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert re.search(r'<div class="send-preview hidden" id="send-preview">', html)
    for element_id in (
        "send-preview-summary",
        "send-preview-text",
        "btn-send-narrative",
        "btn-cancel-narrative",
        "narrative-local-note",
    ):
        assert f'id="{element_id}"' in html
        assert f'"{element_id}"' in source


def test_send_panel_is_filled_as_text_only() -> None:
    """R13 (ADR-0029): the prompt text reaches the panel through textContent, never markup."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    for element_id in ("send-preview-summary", "send-preview-text", "narrative-local-note"):
        assert re.search(rf'getElementById\("{element_id}"\)\.textContent\s*=', source)
    for api in BANNED_JS:
        assert api not in source


def test_generate_is_two_steps_and_a_remote_request_waits_for_send() -> None:
    """R13: the page previews first; only Send passes the token; Cancel sends nothing."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert source.count("api.generate_narrative(") == 1  # the one call site: sendNarrative
    assert source.count("api.preview_narrative(") == 1
    click = source[source.index('"btn-generate-narrative").addEventListener') :]
    local_branch, remote_rest = click.split("pendingNarrative = {", 1)
    assert 'return sendNarrative(dir, jdText, passphrase, "", busy)' in local_branch  # local only
    assert "if (!request.remote)" in local_branch
    assert "sendNarrative(" not in remote_rest.split('"btn-send-narrative"')[0]
    send = source[source.index('"btn-send-narrative").addEventListener') :]
    assert (
        "sendNarrative(dir, jdText, passphrase, token)" in send.split('"btn-cancel-narrative"')[0]
    )
    cancel = source[source.index('"btn-cancel-narrative").addEventListener') :]
    assert "sendNarrative(" not in cancel.split("// --- Bridge readiness")[0]
    assert '"NOT SENT"' in cancel


def test_the_window_says_which_rule_chose_the_bullets_and_that_a_choice_can_take_a_minute() -> None:
    """R31 (ADR-0038): a text-only line names the rule, and the status warns of the wait."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert 'id="narrative-bullets-note"' in html
    assert re.search(r'getElementById\("narrative-bullets-note"\)\.textContent\s*=', source)
    assert "CHOOSING THE BEST 20 BULLETS, THEN WRITING THE SUMMARY" in source
    assert "request.pending_choice" in source
    assert "request.bullet_choice.message" in source  # the remote panel shows the rule too


def test_loopback_ollama_shows_the_one_line_note_and_no_panel() -> None:
    """R13: a request that stays on this machine fills the note and never shows the panel."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    branch = source[source.index("if (!request.remote)") :].split("pendingNarrative = {", 1)[0]
    assert 'getElementById("narrative-local-note").textContent = request.notice' in branch
    assert 'classList.remove("hidden")' not in branch


def _function_body(source: str, header: str) -> str:
    """Return the text of the JavaScript function that starts with ``header``."""
    start = source.index(header)
    depth, index = 0, source.index("{", start)
    begin = index
    while True:
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        index += 1
        if depth == 0:
            return source[begin:index]


def test_the_status_covers_both_steps_and_counts_elapsed_time_every_second() -> None:
    """R31 (ADR-0038): a long local wait never looks frozen: both steps named, a ticking clock."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "CHOOSING THE BEST 20 BULLETS, THEN WRITING THE SUMMARY" in source
    assert "ABOUT A MINUTE" not in source and "about a minute" not in source
    timer = _function_body(source, "function startNarrativeTimer(")
    assert "setInterval(tick, 1000)" in timer and "ELAPSED" in timer
    assert "formatElapsed(" in timer and "setStatus(" in timer
    assert "clearInterval(narrativeTimer)" in _function_body(source, "function stopNarrativeTimer(")
    send = _function_body(source, "async function sendNarrative(")
    assert send.index("startNarrativeTimer(busy)") < send.index("api.generate_narrative(")
    assert "stopNarrativeTimer()" in send


def test_generate_is_off_while_a_request_runs_and_on_again_however_it_ends() -> None:
    """R13: one request at a time; done, refused, cancelled and failed all re-enable the button."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    busy = _function_body(source, "function setNarrativeBusy(")
    assert 'getElementById("btn-generate-narrative").disabled = busy' in busy
    click = source[source.index('"btn-generate-narrative").addEventListener') :]
    click = click.split('"btn-send-narrative"')[0]
    assert "if (narrativeRunning) return;" in click
    assert click.index("setNarrativeBusy(true)") < click.index("api.preview_narrative(")
    refused = click[click.index("if (!preview.ok)") : click.index("const request = preview.data")]
    assert "setNarrativeBusy(false)" in refused  # refused by the bridge
    send = _function_body(source, "async function sendNarrative(")
    assert send.index("setNarrativeBusy(true)") < send.index("api.generate_narrative(")
    assert "finally" in send and "setNarrativeBusy(false)" in send.split("finally", 1)[1]  # done
    assert "setNarrativeBusy(false)" in _function_body(
        source, "function hideSendPreview("
    )  # cancel


def test_a_bridge_call_that_throws_shows_a_fixed_failure_and_frees_the_button() -> None:
    """R13: no stuck status: NARRATIVE FAILED, a fixed message, the timer stopped, the button on."""
    source = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    failed = _function_body(source, "function narrativeFailed(")
    assert "stopNarrativeTimer()" in failed and "hideSendPreview()" in failed  # button on again
    assert 'setStatus("NARRATIVE FAILED", "critical")' in failed
    assert "The narrative request failed unexpectedly." in failed
    # nothing from the exception, the dossier, the posting or the passphrase is shown
    for word in ("error.message", "jdText", "passphrase"):
        assert word not in failed
    # both places that call the bridge catch what it throws
    for header in ("async function sendNarrative(",):
        assert "catch (error) {\n    narrativeFailed();" in _function_body(source, header)
    click = source[source.index('"btn-generate-narrative").addEventListener') :]
    assert "} catch (error) {\n    narrativeFailed();" in click.split('"btn-send-narrative"')[0]
    # the Send button goes through sendNarrative, which catches
    assert (
        source.count("api.generate_narrative(") == 1 and source.count("api.preview_narrative(") == 1
    )
