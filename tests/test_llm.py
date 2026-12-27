"""Unit tests for questvector.core.llm.

External boundary (each provider's SDK / network, and the local Ollama
HTTP server) is always mocked here -- no test in this module makes a real
network call or requires a running Ollama server.
"""

from __future__ import annotations

import importlib.util
import inspect
import io
import json
import sys
import urllib.error
from email.message import Message
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from confirm_send import OLLAMA_CONTEXT_ERROR, destination_hostname, ollama_context_refusal

from questvector.core.llm import (
    ANTHROPIC_THINKING_OFF_MODELS,
    DEFAULT_OLLAMA_TIMEOUT,
    OLLAMA_MAX_TOKENS,
    OLLAMA_NUM_CTX,
    PROVIDERS,
    AnthropicNarrativeGenerator,
    GeminiNarrativeGenerator,
    NarrativeGenerator,
    NarrativeRequest,
    OllamaNarrativeGenerator,
    OpenAINarrativeGenerator,
    ProviderSpec,
    build_narrative_prompt,
    check_prompt_fits,
    create_narrative_generator,
    estimate_prompt_tokens,
    is_remote,
    prepare_narrative,
    send_narrative,
)
from questvector.exceptions import LLMError


def _sdk_installed(module: str) -> bool:
    """Return True if ``module`` can be imported, without importing it.

    ``find_spec`` raises for a dotted name whose parent package is missing
    (``google.genai`` without ``google``), so that case counts as absent.
    """
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


# These tests patch a provider SDK directly, so they need it installed. Each
# SDK is an optional extra (see pyproject.toml); without it the tests skip
# with this reason instead of failing. CI installs `.[dev,llm]` so they run.
requires_anthropic = pytest.mark.skipif(
    not _sdk_installed("anthropic"),
    reason="anthropic SDK not installed (pip install -e '.[llm-anthropic]')",
)
requires_openai = pytest.mark.skipif(
    not _sdk_installed("openai"), reason="openai SDK not installed (pip install -e '.[llm-openai]')"
)
requires_gemini = pytest.mark.skipif(
    not _sdk_installed("google.genai"),
    reason="google-genai SDK not installed (pip install -e '.[llm-gemini]')",
)

# --- Anthropic -------------------------------------------------------------


def test_generator_requires_api_key() -> None:
    with pytest.raises(LLMError):
        AnthropicNarrativeGenerator(api_key="")


def test_generator_raises_when_anthropic_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "anthropic", None)  # forces ImportError on `import anthropic`
    with pytest.raises(LLMError):
        AnthropicNarrativeGenerator(api_key="sk-test")


@requires_anthropic
def test_generate_returns_text_from_mocked_client() -> None:
    """R11: narrative generation runs only when called and returns the model's text."""
    from anthropic.types import TextBlock

    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = SimpleNamespace(
            content=[TextBlock(type="text", text="Tailored summary paragraph.")],
            stop_reason="end_turn",
        )

        generator = AnthropicNarrativeGenerator(api_key="sk-test")
        result = generator.generate("some prompt")

    assert result == "Tailored summary paragraph."
    mock_client.messages.create.assert_called_once()


def _anthropic_create_kwargs(model: str) -> dict[str, object]:
    """Run one mocked Anthropic generation and return the request's keyword arguments."""
    from anthropic.types import TextBlock

    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = SimpleNamespace(
            content=[TextBlock(type="text", text="Summary.")], stop_reason="end_turn"
        )

        AnthropicNarrativeGenerator(api_key="sk-test", model=model).generate("some prompt")

    return dict(mock_client.messages.create.call_args.kwargs)


@requires_anthropic
@pytest.mark.parametrize("model", sorted(ANTHROPIC_THINKING_OFF_MODELS))
def test_generate_turns_thinking_off_for_models_that_think_by_default(model: str) -> None:
    kwargs = _anthropic_create_kwargs(model)

    assert kwargs["thinking"] == {"type": "between_tools"}


@requires_anthropic
def test_generate_sends_no_thinking_setting_to_other_models() -> None:
    import anthropic

    kwargs = _anthropic_create_kwargs("claude-other-test-model")

    assert kwargs["thinking"] is anthropic.omit


@requires_anthropic
def test_generate_raises_clear_error_on_refusal_even_with_partial_text() -> None:
    from anthropic.types import TextBlock

    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = SimpleNamespace(
            content=[TextBlock(type="text", text="Partial")], stop_reason="refusal"
        )

        generator = AnthropicNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError, match="declined"):
            generator.generate("some prompt")


@requires_anthropic
def test_generate_raises_clear_error_when_token_limit_hit_before_text() -> None:
    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = SimpleNamespace(
            content=[SimpleNamespace(type="thinking", thinking="")], stop_reason="max_tokens"
        )

        generator = AnthropicNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError, match="600-token limit"):
            generator.generate("some prompt")


@requires_anthropic
def test_generate_raises_on_empty_response_content() -> None:
    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = SimpleNamespace(
            content=[], stop_reason="end_turn"
        )

        generator = AnthropicNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


@requires_anthropic
def test_generate_raises_when_no_text_blocks_present() -> None:
    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = SimpleNamespace(
            content=[SimpleNamespace(type="tool_use", text=None)], stop_reason="end_turn"
        )

        generator = AnthropicNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


@requires_anthropic
def test_generate_wraps_api_error_as_llm_error() -> None:
    import anthropic

    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.side_effect = anthropic.APIError(
            message="boom", request=MagicMock(), body=None
        )

        generator = AnthropicNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


# --- OpenAI ------------------------------------------------------------


def test_openai_generator_requires_api_key() -> None:
    with pytest.raises(LLMError):
        OpenAINarrativeGenerator(api_key="")


def test_openai_generator_raises_when_openai_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "openai", None)
    with pytest.raises(LLMError):
        OpenAINarrativeGenerator(api_key="sk-test")


@requires_openai
def test_openai_generate_returns_text_from_mocked_client() -> None:
    with patch("openai.OpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_openai_cls.return_value = mock_client
        mock_client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content="Tailored summary paragraph."))
            ]
        )

        generator = OpenAINarrativeGenerator(api_key="sk-test")
        result = generator.generate("some prompt")

    assert result == "Tailored summary paragraph."
    mock_client.chat.completions.create.assert_called_once()


@requires_openai
def test_openai_generate_raises_on_empty_choices() -> None:
    with patch("openai.OpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_openai_cls.return_value = mock_client
        mock_client.chat.completions.create.return_value = SimpleNamespace(choices=[])

        generator = OpenAINarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


@requires_openai
def test_openai_generate_wraps_api_error_as_llm_error() -> None:
    import openai

    with patch("openai.OpenAI") as mock_openai_cls:
        mock_client = MagicMock()
        mock_openai_cls.return_value = mock_client
        mock_client.chat.completions.create.side_effect = openai.APIError(
            message="boom", request=MagicMock(), body=None
        )

        generator = OpenAINarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


# --- Gemini --------------------------------------------------------------


def test_gemini_generator_requires_api_key() -> None:
    with pytest.raises(LLMError):
        GeminiNarrativeGenerator(api_key="")


def test_gemini_generator_raises_when_sdk_not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "google.genai", None)
    with pytest.raises(LLMError):
        GeminiNarrativeGenerator(api_key="sk-test")


@requires_gemini
def test_gemini_generate_returns_text_from_mocked_client() -> None:
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.return_value = SimpleNamespace(
            text="Tailored summary paragraph."
        )

        generator = GeminiNarrativeGenerator(api_key="sk-test")
        result = generator.generate("some prompt")

    assert result == "Tailored summary paragraph."
    mock_client.models.generate_content.assert_called_once()


@requires_gemini
def test_gemini_generate_raises_on_empty_text() -> None:
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.return_value = SimpleNamespace(text=None)

        generator = GeminiNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


@requires_gemini
@pytest.mark.parametrize("value", [42, ["a list"], {"not": "text"}])
def test_gemini_generate_rejects_a_non_string_text(value: object) -> None:
    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.return_value = SimpleNamespace(text=value)

        generator = GeminiNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError, match="not text") as exc_info:
            generator.generate("some prompt")

    assert "sk-test" not in str(exc_info.value)
    assert str(value) not in str(exc_info.value)


@requires_gemini
def test_gemini_generate_wraps_api_error_as_llm_error() -> None:
    from google.genai import errors as genai_errors

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.side_effect = genai_errors.APIError(
            500, {"error": {"message": "boom"}}
        )

        generator = GeminiNarrativeGenerator(api_key="sk-test")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


# --- Model not found (all remote providers) --------------------------------

# A plain word, not a real key prefix, so secret scanners don't flag it.
_NOT_FOUND_KEY = "plainnotfoundkeymarker"


def _model_not_found_error(provider: str, *, code: str = "model_not_found") -> Exception:
    """Build each SDK's own "model not found" error, echoing the key in its message."""
    message = f"model 'retired-model' not found for key {_NOT_FOUND_KEY}"
    if provider == "anthropic":
        import anthropic
        import httpx2

        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        body = {"type": "error", "error": {"type": "not_found_error", "message": message}}
        return anthropic.NotFoundError(
            message, response=httpx2.Response(404, request=request), body=body
        )
    if provider == "openai":
        import httpx2
        import openai

        request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
        body = {"message": message, "type": "invalid_request_error", "param": None, "code": code}
        return openai.NotFoundError(
            message, response=httpx2.Response(404, request=request), body=body
        )
    from google.genai import errors as genai_errors

    return genai_errors.ClientError(
        404, {"error": {"code": 404, "message": message, "status": "NOT_FOUND"}}
    )


_REMOTE_PROVIDER_CALLS = [
    pytest.param("anthropic", "anthropic.Anthropic", "messages.create", marks=requires_anthropic),
    pytest.param("openai", "openai.OpenAI", "chat.completions.create", marks=requires_openai),
    pytest.param("gemini", "google.genai.Client", "models.generate_content", marks=requires_gemini),
]


def _generate_with_error(provider: str, client_path: str, call: str, error: Exception) -> LLMError:
    """Run one mocked generation whose SDK call raises ``error``; return the LLMError."""
    with patch(client_path) as client_cls:
        method = client_cls.return_value
        for attribute in call.split("."):
            method = getattr(method, attribute)
        method.side_effect = error
        generator = create_narrative_generator(
            provider, api_key=_NOT_FOUND_KEY, model="retired-model"
        )
        with pytest.raises(LLMError) as excinfo:
            generator.generate("some prompt")
    return excinfo.value


@pytest.mark.parametrize(("provider", "client_path", "call"), _REMOTE_PROVIDER_CALLS)
def test_model_not_found_names_provider_model_and_fix(
    provider: str, client_path: str, call: str
) -> None:
    sdk_error = _model_not_found_error(provider)
    assert _NOT_FOUND_KEY in str(sdk_error)  # the SDK error really does echo it

    error = _generate_with_error(provider, client_path, call, sdk_error)
    message = str(error)

    assert PROVIDERS[provider].display_name in message
    assert "'retired-model'" in message
    assert f"qv vault set-key --provider {provider} --model NAME" in message
    assert _NOT_FOUND_KEY not in message
    assert _NOT_FOUND_KEY not in repr(error.context)


@requires_openai
def test_openai_404_for_another_reason_stays_a_generic_api_error() -> None:
    error = _generate_with_error(
        "openai",
        "openai.OpenAI",
        "chat.completions.create",
        _model_not_found_error("openai", code="other_code"),
    )

    assert "qv vault set-key" not in str(error)
    assert _NOT_FOUND_KEY not in str(error)


# --- Ollama (local) --------------------------------------------------------


def test_ollama_generator_requires_model_name() -> None:
    with pytest.raises(LLMError):
        OllamaNarrativeGenerator(model="")


@pytest.mark.parametrize(
    "host",
    [
        "file:///etc/passwd",
        "file://localhost/etc/passwd",  # a scheme the urllib opener accepts, with a host
        "ftp://localhost",
        "localhost:11434",  # parsed as the scheme "localhost"
        "localhost",  # no scheme
        "//localhost:11434",  # no scheme
        "http://",  # no host
        "https:///path",  # no host
        "",
    ],
)
def test_ollama_generator_rejects_non_http_host(host: str) -> None:
    with pytest.raises(LLMError, match="http:// or https://"):
        OllamaNarrativeGenerator(model="llama3.1", host=host)


@pytest.mark.parametrize(
    "host",
    ["http://localhost:11434", "http://192.168.1.5:11434/", "https://ollama.example.test:11434/"],
)
def test_ollama_generator_accepts_http_and_https_hosts(host: str) -> None:
    OllamaNarrativeGenerator(model="llama3.1", host=host)


def test_ollama_generator_never_opens_a_url_when_the_host_is_rejected() -> None:
    with (
        patch("urllib.request.OpenerDirector.open") as mock_urlopen,
        pytest.raises(LLMError, match="http:// or https://"),
    ):
        OllamaNarrativeGenerator(model="llama3.1", host="file:///etc/passwd").generate("p")
    mock_urlopen.assert_not_called()


def test_ollama_generate_returns_text_from_mocked_server() -> None:
    fake_response = MagicMock()
    fake_response.read.return_value = json.dumps(
        {"response": "Tailored summary paragraph."}
    ).encode("utf-8")
    fake_response.__enter__.return_value = fake_response

    with patch("urllib.request.OpenerDirector.open", return_value=fake_response) as mock_urlopen:
        generator = OllamaNarrativeGenerator(model="llama3.1")
        result = generator.generate("some prompt")

    assert result == "Tailored summary paragraph."
    mock_urlopen.assert_called_once()


def test_ollama_generate_raises_when_server_unreachable() -> None:
    with patch(
        "urllib.request.OpenerDirector.open",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


def test_ollama_generate_raises_on_empty_response_field() -> None:
    fake_response = MagicMock()
    fake_response.read.return_value = json.dumps({"response": ""}).encode("utf-8")
    fake_response.__enter__.return_value = fake_response

    with patch("urllib.request.OpenerDirector.open", return_value=fake_response):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError):
            generator.generate("some prompt")


@pytest.mark.parametrize("value", [42, ["a list"], {"not": "text"}])
def test_ollama_generate_rejects_a_non_string_response(value: object) -> None:
    fake_response = MagicMock()
    fake_response.read.return_value = json.dumps({"response": value}).encode("utf-8")
    fake_response.__enter__.return_value = fake_response

    with patch("urllib.request.OpenerDirector.open", return_value=fake_response):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError, match="not text") as exc_info:
            generator.generate("some prompt")

    assert str(value) not in str(exc_info.value)


def test_ollama_generate_raises_when_the_response_field_is_missing() -> None:
    fake_response = MagicMock()
    fake_response.read.return_value = json.dumps({"done": True}).encode("utf-8")
    fake_response.__enter__.return_value = fake_response

    with patch("urllib.request.OpenerDirector.open", return_value=fake_response):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError, match="empty response"):
            generator.generate("some prompt")


def _ollama_response(body: dict[str, object]) -> MagicMock:
    """Build a fake ``urlopen`` response whose body is ``body`` as JSON."""
    fake_response = MagicMock()
    fake_response.read.return_value = json.dumps(body).encode("utf-8")
    fake_response.__enter__.return_value = fake_response
    return fake_response


def _ollama_http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    """Build the ``HTTPError`` urllib raises for a non-2xx Ollama reply."""
    return urllib.error.HTTPError(
        "http://localhost:11434/api/generate", code, "Error", Message(), io.BytesIO(body)
    )


def test_ollama_generate_switches_thinking_off() -> None:
    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        OllamaNarrativeGenerator(model="gemma4").generate("some prompt")

    sent = json.loads(mock_urlopen.call_args.args[0].data)
    assert sent["think"] is False


def test_ollama_generate_uses_default_timeout() -> None:
    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        OllamaNarrativeGenerator(model="llama3.1").generate("some prompt")

    assert mock_urlopen.call_args.kwargs["timeout"] == DEFAULT_OLLAMA_TIMEOUT


def test_ollama_generate_passes_custom_timeout_to_urlopen() -> None:
    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        OllamaNarrativeGenerator(model="llama3.1", timeout=42).generate("some prompt")

    assert mock_urlopen.call_args.kwargs["timeout"] == 42


@pytest.mark.parametrize("timeout", [0, -5])
def test_ollama_generator_rejects_non_positive_timeout(timeout: float) -> None:
    with pytest.raises(LLMError, match="positive number of seconds"):
        OllamaNarrativeGenerator(model="llama3.1", timeout=timeout)


@pytest.mark.parametrize(
    "error",
    [TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out"))],
    ids=["read-timeout", "connect-timeout"],
)
def test_ollama_generate_raises_llm_error_on_timeout(error: Exception) -> None:
    with patch("urllib.request.OpenerDirector.open", side_effect=error):
        generator = OllamaNarrativeGenerator(model="llama3.1", timeout=7)
        with pytest.raises(LLMError, match="didn't finish within its 7-second limit") as exc_info:
            generator.generate("some prompt")

    assert "--timeout" in str(exc_info.value)
    assert exc_info.value.context["timeout"] == 7


def test_ollama_generate_reports_missing_model_on_404() -> None:
    error = _ollama_http_error(404, b'{"error":"model \'gemma4\' not found"}')
    with patch("urllib.request.OpenerDirector.open", side_effect=error):
        generator = OllamaNarrativeGenerator(model="gemma4")
        with pytest.raises(LLMError, match="isn't downloaded") as exc_info:
            generator.generate("some prompt")

    assert "ollama pull gemma4" in str(exc_info.value)
    assert "is it running" not in str(exc_info.value)
    assert exc_info.value.context["ollama_error"] == "model 'gemma4' not found"


def test_ollama_generate_reports_other_http_errors_with_ollama_detail() -> None:
    error = _ollama_http_error(400, b'{"error":"\\"llama3.1\\" does not support thinking"}')
    with patch("urllib.request.OpenerDirector.open", side_effect=error):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError, match=r"HTTP 400\): \"llama3.1\" does not support thinking"):
            generator.generate("some prompt")


def test_ollama_generate_http_error_without_json_body_uses_reason() -> None:
    with patch(
        "urllib.request.OpenerDirector.open", side_effect=_ollama_http_error(500, b"not json")
    ):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError, match=r"HTTP 500\): Error"):
            generator.generate("some prompt")


def test_ollama_generate_unreachable_server_still_says_is_it_running() -> None:
    with patch(
        "urllib.request.OpenerDirector.open",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError, match="is it running"):
            generator.generate("some prompt")


def test_ollama_generate_reports_token_limit_spent_on_thinking() -> None:
    # Shaped like gemma4's real reply on 20 Oct, before thinking was switched off.
    body = {
        "response": "",
        "thinking": "Let me consider...",
        "done_reason": "length",
        "eval_count": 600,
    }
    with patch("urllib.request.OpenerDirector.open", return_value=_ollama_response(body)):
        generator = OllamaNarrativeGenerator(model="gemma4")
        with pytest.raises(LLMError, match="whole 600-token limit reasoning") as exc_info:
            generator.generate("some prompt")

    assert exc_info.value.context["done_reason"] == "length"
    assert exc_info.value.context["eval_count"] == 600


def test_ollama_generate_reports_token_limit_without_thinking() -> None:
    body = {"response": "", "done_reason": "length", "eval_count": 600}
    with patch("urllib.request.OpenerDirector.open", return_value=_ollama_response(body)):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError, match="hit its 600-token limit before writing an answer"):
            generator.generate("some prompt")


def test_ollama_generate_empty_response_no_longer_guesses_model_not_pulled() -> None:
    body = {"response": "", "done_reason": "stop", "eval_count": 0}
    with patch("urllib.request.OpenerDirector.open", return_value=_ollama_response(body)):
        generator = OllamaNarrativeGenerator(model="llama3.1")
        with pytest.raises(LLMError, match="empty response") as exc_info:
            generator.generate("some prompt")

    assert "pulled" not in str(exc_info.value)


# --- Ollama context window (backlog item 26, ADR-0037) -----------------------

_MARKER = "ZEBRA-MARKER-7731"  # stands for posting or dossier text that must never be echoed
_ROOM = OLLAMA_NUM_CTX - OLLAMA_MAX_TOKENS  # tokens the prompt may use


def _sent_options(mock_urlopen: MagicMock) -> dict[str, object]:
    options: dict[str, object] = json.loads(mock_urlopen.call_args_list[0].args[0].data)["options"]
    return options


def test_the_window_is_one_named_constant_of_16384() -> None:
    assert OLLAMA_NUM_CTX == 16384
    assert OLLAMA_MAX_TOKENS == 600


def test_ollama_request_carries_num_ctx_and_num_predict() -> None:
    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        OllamaNarrativeGenerator(model="gemma4").generate("some prompt")

    assert _sent_options(mock_urlopen) == {"num_ctx": OLLAMA_NUM_CTX, "num_predict": 600}


def test_estimate_counts_each_ascii_digit_as_a_token() -> None:
    assert estimate_prompt_tokens("1234567890") == 10
    assert estimate_prompt_tokens("a" * 10) == 4  # 2.5 characters per token, rounded up
    assert estimate_prompt_tokens("12 ab") == 2 + 2  # two digits; the space and letters: 3 / 2.5


def test_estimate_counts_other_characters_by_their_utf8_bytes() -> None:
    assert estimate_prompt_tokens("é") == 2
    assert estimate_prompt_tokens("日本語") == 9
    assert estimate_prompt_tokens("😀") == 4
    assert estimate_prompt_tokens("\ud800") == 3  # a lone surrogate must not raise


def test_a_prompt_of_digits_is_refused_where_the_same_number_of_letters_is_not() -> None:
    count = _ROOM  # as digits it needs `count` tokens plus the separator, so it is over
    with pytest.raises(LLMError, match="too long"):
        check_prompt_fits("", "1" * count)
    check_prompt_fits("", "a" * count)


def test_a_prompt_just_under_the_limit_is_sent_and_one_character_more_is_not() -> None:
    fits = "a" * (int(_ROOM * 2.5) - 2)  # with the two newlines, exactly _ROOM tokens
    assert estimate_prompt_tokens(f"\n\n{fits}") == _ROOM
    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        assert OllamaNarrativeGenerator(model="m").generate(fits, system_prompt="") == "ok"
    mock_urlopen.assert_called_once()

    with (
        patch("urllib.request.OpenerDirector.open") as never,
        pytest.raises(LLMError, match="too long"),
    ):
        OllamaNarrativeGenerator(model="m").generate(fits + "a", system_prompt="")
    never.assert_not_called()


def test_the_generator_refuses_a_prompt_that_cannot_fit_and_sends_nothing() -> None:
    long_prompt = f"{_MARKER} " + "word " * 20000
    with (
        patch("urllib.request.OpenerDirector.open") as mock_urlopen,
        pytest.raises(LLMError, match="job posting is too long") as exc_info,
    ):
        OllamaNarrativeGenerator(model="m").generate(long_prompt)

    mock_urlopen.assert_not_called()
    message = str(exc_info.value)
    assert f"{OLLAMA_NUM_CTX:,}" in message
    assert "up to about" in message
    assert "export without the AI summary" in message
    assert _MARKER not in message
    assert _MARKER not in json.dumps(exc_info.value.context)


def test_prepare_narrative_refuses_a_posting_that_cannot_fit_before_any_preview() -> None:
    with (
        patch("urllib.request.OpenerDirector.open") as mock_urlopen,
        pytest.raises(LLMError, match="job posting is too long") as exc_info,
    ):
        prepare_narrative(
            "ollama",
            api_key=None,
            model="m",
            host=None,
            timeout=None,
            dossier_context=f"Ran AWS {_MARKER}",
            job_description=f"{_MARKER} " + "word " * 20000,
        )

    mock_urlopen.assert_not_called()
    assert _MARKER not in str(exc_info.value)


def test_prepare_narrative_accepts_a_normal_posting_for_ollama() -> None:
    request, _generator = prepare_narrative(
        "ollama",
        api_key=None,
        model="m",
        host=None,
        timeout=None,
        dossier_context="Ran AWS",
        job_description="Looking for AWS experience",
    )
    assert request.provider_id == "ollama"


def test_the_prepare_time_check_leaves_remote_providers_alone() -> None:
    with patch("questvector.core.llm.AnthropicNarrativeGenerator"):
        request, _generator = prepare_narrative(
            "anthropic",
            api_key="sk-fake",
            model=None,
            host=None,
            timeout=None,
            dossier_context="Ran AWS",
            job_description="word " * 20000,
        )
    assert request.remote is True


def test_the_prepare_time_check_and_the_generator_use_the_same_function() -> None:
    # Same text, same room: whatever prepare accepts the generator accepts, and the reverse.
    for size in (_ROOM * 3, _ROOM * 4):
        prompt = "a" * size
        with pytest.raises(LLMError) as prepared:
            check_prompt_fits("", prompt)
        with (
            patch("urllib.request.OpenerDirector.open") as mock_urlopen,
            pytest.raises(LLMError) as generated,
        ):
            OllamaNarrativeGenerator(model="m").generate(prompt, system_prompt="")
        mock_urlopen.assert_not_called()
        assert str(prepared.value) == str(generated.value)


def test_ollamas_own_refusal_of_a_long_prompt_is_explained_with_what_to_do() -> None:
    with (
        patch("urllib.request.OpenerDirector.open", side_effect=ollama_context_refusal()),
        pytest.raises(LLMError, match="longer than the context length available") as exc_info,
    ):
        OllamaNarrativeGenerator(model="m").generate("some prompt")

    message = str(exc_info.value)
    assert OLLAMA_CONTEXT_ERROR in message
    assert "No summary was made" in message
    assert "export without the AI summary" in message
    assert "HTTP" not in message  # the status was not recorded, so none is claimed
    assert exc_info.value.context["ollama_error"] == OLLAMA_CONTEXT_ERROR


def test_ollamas_refusal_is_explained_when_it_comes_back_in_the_reply_body() -> None:
    body = {"error": OLLAMA_CONTEXT_ERROR}
    with (
        patch("urllib.request.OpenerDirector.open", return_value=_ollama_response(body)),
        pytest.raises(LLMError, match="export without the AI summary"),
    ):
        OllamaNarrativeGenerator(model="m").generate("some prompt")


def test_other_ollama_errors_keep_their_own_message() -> None:
    error = _ollama_http_error(500, b'{"error":"something else broke"}')
    with (
        patch("urllib.request.OpenerDirector.open", side_effect=error),
        pytest.raises(LLMError, match=r"HTTP 500\): something else broke"),
    ):
        OllamaNarrativeGenerator(model="m").generate("some prompt")


# --- Provider registry / factory --------------------------------------------


def test_providers_registry_has_all_four_providers() -> None:
    """R12: the provider registry holds the four supported providers."""
    assert set(PROVIDERS) == {"anthropic", "openai", "gemini", "ollama"}


def test_only_ollama_is_marked_local() -> None:
    assert PROVIDERS["ollama"].is_local is True
    assert all(not spec.is_local for name, spec in PROVIDERS.items() if name != "ollama")


def test_only_ollama_does_not_require_api_key() -> None:
    assert PROVIDERS["ollama"].requires_api_key is False
    assert all(spec.requires_api_key for name, spec in PROVIDERS.items() if name != "ollama")


@pytest.mark.parametrize(
    ("provider", "generator_class"),
    [
        ("anthropic", AnthropicNarrativeGenerator),
        ("openai", OpenAINarrativeGenerator),
        ("gemini", GeminiNarrativeGenerator),
    ],
)
def test_generator_default_model_matches_registry(provider: str, generator_class: type) -> None:
    # Checks the link, not the model id, so a default change needs no test edit.
    default = inspect.signature(generator_class.__init__).parameters["model"].default

    assert default
    assert default == PROVIDERS[provider].default_model


def test_create_narrative_generator_unknown_provider_raises() -> None:
    with pytest.raises(LLMError):
        create_narrative_generator("not-a-real-provider", api_key="sk-test")


@requires_anthropic
def test_create_narrative_generator_dispatches_to_anthropic() -> None:
    generator = create_narrative_generator("anthropic", api_key="sk-test")
    assert isinstance(generator, AnthropicNarrativeGenerator)


@requires_openai
def test_create_narrative_generator_dispatches_to_openai() -> None:
    generator = create_narrative_generator("openai", api_key="sk-test")
    assert isinstance(generator, OpenAINarrativeGenerator)


@requires_gemini
def test_create_narrative_generator_dispatches_to_gemini() -> None:
    generator = create_narrative_generator("gemini", api_key="sk-test")
    assert isinstance(generator, GeminiNarrativeGenerator)


def test_create_narrative_generator_dispatches_to_ollama_without_api_key() -> None:
    generator = create_narrative_generator("ollama", model="llama3.1")
    assert isinstance(generator, OllamaNarrativeGenerator)


def test_create_narrative_generator_passes_timeout_to_ollama() -> None:
    generator = create_narrative_generator("ollama", model="llama3.1", timeout=45)
    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        generator.generate("some prompt")

    assert mock_urlopen.call_args.kwargs["timeout"] == 45


def test_registering_a_fifth_provider_requires_no_change_to_the_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Proves the registry is genuinely data-driven: a new ProviderSpec with
    # its own factory is enough to make create_narrative_generator() (and,
    # by extension, the CLI's --provider choices and the desktop bridge's
    # list_llm_providers()) support it -- no branch anywhere needs editing.
    class _FakeGenerator:
        def __init__(self, greeting: str) -> None:
            self.greeting = greeting

        def generate(self, prompt: str) -> str:
            return f"{self.greeting}: {prompt}"

    def _make_fake(*, api_key: object, model: str, host: object, timeout: object) -> _FakeGenerator:
        return _FakeGenerator(greeting=model)

    fake_spec = ProviderSpec(
        provider_id="fake-local",
        display_name="Fake Local Provider",
        is_local=True,
        requires_api_key=False,
        default_model="fake-model",
        api_key_setup_url=None,
        setup_note="A test-only provider.",
        install_extra=None,
        factory=_make_fake,
    )
    monkeypatch.setitem(PROVIDERS, "fake-local", fake_spec)

    generator = create_narrative_generator("fake-local")

    assert isinstance(generator, _FakeGenerator)
    assert generator.generate("hi") == "fake-model: hi"


# --- Prompt assembly ---------------------------------------------------------


def test_build_narrative_prompt_includes_both_inputs() -> None:
    prompt = build_narrative_prompt("Dossier facts here", "Job description here")
    assert "Dossier facts here" in prompt
    assert "Job description here" in prompt


def test_build_narrative_prompt_includes_tone_style_when_given() -> None:
    prompt = build_narrative_prompt("Dossier facts", "JD text", tone_style="executive-tactical")
    assert "executive-tactical" in prompt


# --- R13: what leaves the machine (ADR-0034) ----------------------------------

_KEY = "QVKEYMARKER-not-a-real-key"
_DOSSIER = "Ran AWS with Terraform for platform teams"
_POSTING = "We need a platform lead with Terraform"


@pytest.mark.parametrize(
    ("provider", "host", "expected"),
    [
        ("anthropic", None, True),
        ("openai", None, True),
        ("gemini", None, True),
        ("anthropic", "http://localhost:11434", True),  # a host never makes a remote provider local
        ("ollama", None, False),
        ("ollama", "", False),
        ("ollama", "http://localhost:11434", False),
        ("ollama", "http://LOCALHOST:11434", False),
        ("ollama", "http://localhost.:11434", False),
        ("ollama", "http://127.0.0.1:11434", False),
        ("ollama", "http://127.1.2.3:11434", False),
        ("ollama", "https://127.0.0.1", False),
        ("ollama", "http://[::1]:11434", False),
        ("ollama", "http://[::ffff:127.0.0.1]:11434", False),
        ("ollama", "http://localhost.example.com:11434", True),
        ("ollama", "http://localhost-box:11434", True),
        ("ollama", "http://127.0.0.1.example.com:11434", True),
        ("ollama", "http://0.0.0.0:11434", True),
        ("ollama", "http://192.0.2.1:11434", True),
        ("ollama", "http://10.0.0.5:11434", True),
        ("ollama", "http://[2001:db8::1]:11434", True),
        ("ollama", "http://ollama.internal:11434", True),
        ("ollama", "localhost:11434", True),  # no scheme: unparseable, so remote
        ("ollama", "http://[::1", True),  # malformed
        ("no-such-provider", None, True),
    ],
)
def test_is_remote_decides_what_leaves_the_machine(
    provider: str, host: str | None, expected: bool
) -> None:
    """R13: three providers are always remote; Ollama only when its host is not loopback."""
    assert is_remote(provider, host) is expected


_GENERATOR_CLASSES = {
    "anthropic": "AnthropicNarrativeGenerator",
    "openai": "OpenAINarrativeGenerator",
    "gemini": "GeminiNarrativeGenerator",
}


def _prepare(
    provider: str = "ollama", *, real: bool = False, **overrides: object
) -> tuple[NarrativeRequest, NarrativeGenerator]:
    """Build a request; a cloud provider's generator is a mock unless ``real`` (needs its SDK)."""
    if provider in _GENERATOR_CLASSES and not real:
        with patch(f"questvector.core.llm.{_GENERATOR_CLASSES[provider]}"):
            return _prepare(provider, real=True, **overrides)
    args: dict[str, object] = {
        "api_key": _KEY if provider != "ollama" else None,
        "model": None,
        "host": None,
        "timeout": None,
        "dossier_context": _DOSSIER,
        "job_description": _POSTING,
    }
    args.update(overrides)
    return prepare_narrative(provider, **args)  # type: ignore[arg-type]


def _shown_prompts(request: NarrativeRequest) -> tuple[str, str]:
    """Read the system and user prompt back out of the preview text, as a user sees them."""
    _, rest = request.preview_text().split("--- System prompt ---\n", 1)
    system, user = rest.split("\n\n--- User prompt (dossier excerpts and job description) ---\n", 1)
    return system, user


def test_the_preview_holds_exactly_the_two_prompts() -> None:
    """R13: what the preview shows as the system and user prompt is those strings, no more."""
    request, _ = _prepare("anthropic")

    assert _shown_prompts(request) == (request.system_prompt, request.user_prompt)
    assert request.preview_text().endswith(request.user_prompt)


def test_request_names_provider_model_and_destination_never_the_key() -> None:
    """R13: the preview says who gets it and where, and the API key is nowhere in it."""
    request, _generator = _prepare("anthropic", model="claude-test")
    text = request.preview_text()

    assert "Anthropic (Claude)" in text
    assert "claude-test" in text
    assert destination_hostname(text) == "api.anthropic.com"
    assert request.remote is True
    everything = text + json.dumps(request.to_dict()) + repr(request)
    assert _KEY not in everything


def test_ollama_destination_is_the_configured_host() -> None:
    """R13: a custom Ollama host is shown (without a trailing slash) as the destination."""
    request, _ = _prepare("ollama", model="m", host="http://192.0.2.1:11434/")

    assert request.destination == "http://192.0.2.1:11434"
    assert request.remote is True


def test_loopback_ollama_request_is_not_remote_and_has_a_notice() -> None:
    """R13: loopback Ollama needs no confirmation and says nothing leaves the machine."""
    request, _ = _prepare("ollama", model="m")

    assert request.remote is False
    assert "nothing leaves it" in request.local_notice()


def test_remote_request_has_no_local_notice() -> None:
    request, _ = _prepare("anthropic")

    assert request.local_notice() is None


def test_token_changes_with_every_part_of_the_request() -> None:
    """R13: the token is a hash of the exact content, so any change to it changes the token."""
    base, _ = _prepare("anthropic", model="a")
    same, _ = _prepare("anthropic", model="a")
    tokens = {
        base.token(),
        _prepare("anthropic", model="b")[0].token(),
        _prepare("openai", model="a")[0].token(),
        _prepare("anthropic", model="a", dossier_context=_DOSSIER + "!")[0].token(),
        _prepare("anthropic", model="a", job_description=_POSTING + "!")[0].token(),
        _prepare("ollama", model="a", host="http://192.0.2.1:11434")[0].token(),
    }

    assert same.token() == base.token()
    assert len(tokens) == 6
    assert _KEY not in base.token()


def test_prepare_narrative_sends_nothing() -> None:
    """R13: preparing a request builds the generator but makes no call."""
    with patch("urllib.request.OpenerDirector.open") as mock_urlopen:
        _prepare("ollama", model="m", host="http://192.0.2.1:11434")

    mock_urlopen.assert_not_called()


def test_prepare_narrative_unknown_provider_fails() -> None:
    with pytest.raises(LLMError, match="Unknown LLM provider"):
        _prepare("no-such-provider")


def test_send_narrative_passes_the_requests_own_prompts() -> None:
    """R13: the generator is given the request's system and user prompt, nothing else."""
    request, _ = _prepare("anthropic")
    generator = MagicMock()
    generator.generate.return_value = "Summary."

    assert send_narrative(generator, request) == "Summary."
    generator.generate.assert_called_once_with(
        request.user_prompt,
        system_prompt=request.system_prompt,
    )


def test_previewed_text_is_the_text_ollama_sends() -> None:
    """R13: the shown system and user prompt are in the real request body, in order."""
    request, generator = _prepare("ollama", model="m", host="http://192.0.2.1:11434")

    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        send_narrative(generator, request)

    sent = json.loads(mock_urlopen.call_args.args[0].data)
    shown_system, shown_user = _shown_prompts(request)
    assert sent["prompt"] == f"{shown_system}\n\n{shown_user}"
    assert _DOSSIER in sent["prompt"]
    assert _POSTING in sent["prompt"]
    assert mock_urlopen.call_args.args[0].full_url.startswith("http://192.0.2.1:11434/")


@requires_anthropic
def test_previewed_text_is_the_text_anthropic_sends() -> None:
    """R13: the shown prompts are the ``system`` and user message the SDK is given."""
    from anthropic.types import TextBlock

    with patch("anthropic.Anthropic") as mock_anthropic_cls:
        client = mock_anthropic_cls.return_value
        client.messages.create.return_value = SimpleNamespace(
            content=[TextBlock(type="text", text="Summary.")], stop_reason="end_turn"
        )
        request, generator = _prepare("anthropic", real=True)
        send_narrative(generator, request)

    kwargs = client.messages.create.call_args.kwargs
    shown_system, shown_user = _shown_prompts(request)
    assert kwargs["system"] == shown_system
    assert kwargs["messages"] == [{"role": "user", "content": shown_user}]


@requires_openai
def test_previewed_text_is_the_text_openai_sends() -> None:
    """R13: the shown prompts are the two messages the SDK is given."""
    with patch("openai.OpenAI") as mock_openai_cls:
        client = mock_openai_cls.return_value
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Summary."))]
        )
        request, generator = _prepare("openai", real=True)
        send_narrative(generator, request)

    messages = client.chat.completions.create.call_args.kwargs["messages"]
    shown_system, shown_user = _shown_prompts(request)
    assert messages == [
        {"role": "system", "content": shown_system},
        {"role": "user", "content": shown_user},
    ]


@requires_gemini
def test_previewed_text_is_the_text_gemini_sends() -> None:
    """R13: the shown prompts are the contents and system instruction the SDK is given."""
    with patch("google.genai.Client") as mock_client_cls:
        client = mock_client_cls.return_value
        client.models.generate_content.return_value = SimpleNamespace(text="Summary.")
        request, generator = _prepare("gemini", real=True)
        send_narrative(generator, request)

    kwargs = client.models.generate_content.call_args.kwargs
    shown_system, shown_user = _shown_prompts(request)
    assert kwargs["contents"] == shown_user
    assert kwargs["config"].system_instruction == shown_system


def test_generators_still_default_to_the_built_in_system_prompt() -> None:
    """A direct ``generate(prompt)`` call (the live tests) sends the built-in system prompt."""
    with patch(
        "urllib.request.OpenerDirector.open", return_value=_ollama_response({"response": "ok"})
    ) as mock_urlopen:
        OllamaNarrativeGenerator(model="m").generate("the prompt")

    sent = json.loads(mock_urlopen.call_args.args[0].data)
    assert sent["prompt"].startswith("You are a career narrative assistant.")
    assert sent["prompt"].endswith("\n\nthe prompt")


def test_remote_ollama_is_not_labelled_local() -> None:
    """R13: the preview names a non-loopback Ollama "remote host", never "local"."""
    request, _ = _prepare("ollama", model="m", host="http://192.0.2.1:11434")
    loopback, _ = _prepare("ollama", model="m")

    assert request.display_name == "Ollama (remote host)"
    assert "local" not in request.preview_text().split("--- System prompt")[0]
    assert request.to_dict()["display_name"] == "Ollama (remote host)"
    assert loopback.display_name == PROVIDERS["ollama"].display_name


@pytest.mark.parametrize("tone", ["executive-tactical", "analytical", "plain"])
def test_tone_line_reads_the_same_for_any_style(tone: str) -> None:
    """The tone hint has no article to get wrong ("a executive-tactical")."""
    prompt = build_narrative_prompt("facts", "posting", tone_style=tone)

    assert f"Tone: {tone}. " in prompt
    assert " a " + tone not in prompt
    assert "Tone:" not in build_narrative_prompt("facts", "posting")
