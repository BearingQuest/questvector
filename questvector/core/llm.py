"""LLM narrative-generation integration -- multiple providers, one interface.

This is the one deliberate exception to this project's local-only
distribution policy (see ``README.md``): generating narrative text (e.g. a
tailored resume summary) from dossier + match data calls out to a
configured LLM provider. Distribution stays local -- nothing about this
feature is fetched, hosted, or installed from anywhere but the provider's
own API or, for the local option below, a server already running on the
user's machine -- but three of the four supported providers make an
outbound network call at *runtime*, and that is worth being explicit about.

Four providers are supported, chosen deliberately to cover both "bring your
own cloud key" and "stay fully local":

* ``anthropic`` -- Claude, via the Anthropic Messages API. Remote.
* ``openai`` -- OpenAI's models (the same company and API behind the
  ChatGPT product, though a ChatGPT Plus subscription is a *different*
  account/billing relationship from an OpenAI API key -- see
  :data:`PROVIDERS` and the setup link below). Remote.
* ``gemini`` -- Google's Gemini models, via the ``google-genai`` SDK. Remote.
* ``ollama`` -- a locally-installed and locally-running Ollama server
  (see https://ollama.com). No API key. With the default host, or any other
  loopback address, no network call leaves the machine; this is the only one
  of the four that doesn't reintroduce a network dependency. An Ollama host
  that is *not* a loopback address counts as remote (see :func:`is_remote`).

Every provider's narrative generation is off by default and only runs when
the user explicitly opts in: a cloud provider requires a key stored via
``qv vault set-key --provider <name>``, and every provider requires an
explicit user action to trigger (the desktop UI exposes this as a
"Generate Narrative" button rather than anything automatic). Callers
integrating this module should preserve that same explicitness rather than
calling it implicitly or on a background timer.

Before anything is sent to a remote provider the user sees, and confirms, the
exact request (PRD R13, ADR-0034): :func:`prepare_narrative` builds one
:class:`NarrativeRequest`, the callers show it, and :func:`send_narrative`
sends that same object's text.

Each concrete generator is defined behind the small :class:`NarrativeGenerator`
protocol so the matching/export pipeline never depends on a concrete SDK --
this keeps every provider's SDK an *optional* dependency (``pip install
questvector[llm-anthropic]``, ``questvector[llm-openai]``,
``questvector[llm-gemini]``, or all three via ``questvector[llm]``; Ollama
needs no extra since it's driven over HTTP with the standard library) and
keeps the rest of the system fully testable with a mock generator and zero
network access, per this project's error-handling and testing standards.
Use :func:`create_narrative_generator` rather than instantiating a provider
class directly -- it is the single place that knows how to turn a provider
id + stored vault settings into a working generator, so callers (the CLI,
the desktop bridge) don't duplicate that dispatch logic.

**Adding a fifth provider (remote or local):** the registry is
data-driven, specifically so this doesn't require touching the CLI, the
vault, or the desktop bridge -- they all enumerate :data:`PROVIDERS`
rather than hardcoding provider names. Adding one is three steps, all in
this module:

1. Write a class implementing :class:`NarrativeGenerator` (one ``generate``
   method), following the pattern of the existing four -- raise
   :class:`LLMError` for a missing key, a missing SDK, an API failure, or
   an empty response.
2. Write a small factory function matching the
   ``(*, api_key, model, host, timeout) -> NarrativeGenerator`` shape (see
   ``_make_anthropic`` etc. below) that calls your class's constructor,
   ignoring whichever of ``api_key``/``host``/``timeout`` your provider
   doesn't need.
3. Add one :class:`ProviderSpec` entry to :data:`PROVIDERS` with that
   factory. That's it -- no other file needs to change.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import math
import string
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from questvector.core.models import Dossier
from questvector.exceptions import ContextWindowError, LLMError

# Remote defaults follow each provider's recommended replacement on its
# deprecation page (checked 4 Nov 2026; sources in docs/DEVELOPMENT.md).
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
DEFAULT_OPENAI_MODEL = "gpt-6-luna"
DEFAULT_GEMINI_MODEL = "gemini-3.6-flash"
DEFAULT_OLLAMA_MODEL = "gemma4:12b-it-q4_K_M"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"
# Seconds to wait for a local Ollama response. Generous because a local
# model can be slow to load and run, and waiting costs nothing.
DEFAULT_OLLAMA_TIMEOUT = 300.0
# The context window, in tokens, sent on every Ollama request. Without it the server's own
# default applies (4,096 on the owner's Mac). One value for every request, so the server
# never reloads the model for a different window. See
# docs/decisions/0037-ollama-context-window.md.
OLLAMA_NUM_CTX = 16384
# Tokens an Ollama reply may use; also the room the window keeps for it.
OLLAMA_MAX_TOKENS = 600
# An ASCII character that is not a digit is counted as this fraction of a token or more.
_ASCII_CHARS_PER_TOKEN = 2.5

# Claude models that think by default and turn it off only with
# ``thinking={"type": "between_tools"}``; other models reject that value, so
# it is sent to these ids alone. Thinking would otherwise share the 600-token
# limit with the answer. See docs/decisions/0018-anthropic-thinking-off.md.
ANTHROPIC_THINKING_OFF_MODELS = frozenset({"claude-sonnet-5-5"})

# Backward-compatible alias -- earlier versions of this module supported
# only Anthropic, and named its default model plain ``DEFAULT_MODEL``.
DEFAULT_MODEL = DEFAULT_ANTHROPIC_MODEL

_NARRATIVE_SYSTEM_PROMPT = (
    "You are a career narrative assistant. Given a candidate's dossier excerpts and a "
    "target job description, write one concise resume summary paragraph in the first person. "
    "The paragraph is 3 or 4 sentences, never more: pick the facts most relevant to the job "
    "and leave the rest out. "
    "Output the paragraph only: no heading, preamble, note, explanation, list or markdown, "
    "and nothing after the paragraph. Use only facts stated in the dossier excerpts. Do not "
    "add titles, metrics, numbers, dates, durations, employers or technologies that are not "
    "in the excerpts, and do not claim a level of depth (for example hands-on, expert or "
    "deep) that the excerpts do not state. Each excerpt is labelled [E1], [E2] and so on, "
    "only so you can keep facts apart; never write a label in the summary. Every claim must "
    "come from a single excerpt: never move a scale, region, tool, number, team size or "
    "result from one excerpt to the work described in another, and keep work from different "
    "excerpts in separate claims. Never state that one fact caused, led to or achieved "
    "another unless a single excerpt says so. Never say that one piece of work was part of "
    'another (for example with "including", "where" or "resulting in") unless a single '
    "excerpt says so. Describe one event as one event: do not make it plural or a pattern "
    '("several", "regularly", "each", "ongoing") unless an excerpt says so. The job '
    "description shows what to emphasize; it is not a source of facts about the candidate, "
    "so never present anything in it as the candidate's own experience."
)

# How many capability bullets are sent to the model. The same text is what the output
# check (questvector.core.guardrails) compares the summary against.
NARRATIVE_CAPABILITIES_SENT = 20


def label_excerpts(dossier_context: str) -> str:
    """Return ``dossier_context`` with each line labelled ``[E1]``, ``[E2]`` and so on.

    The labels exist only in the prompt, to help the model keep facts from different
    excerpts apart. The output check (:mod:`questvector.core.guardrails`) is always given
    the unlabelled text, so a label never counts as source text.

    Args:
        dossier_context: The text from :func:`dossier_context_for_prompt`, one excerpt per
            line.

    Returns:
        The same lines, in order, each with its label in front. Blank lines are dropped.
    """
    lines = [line.strip() for line in dossier_context.splitlines() if line.strip()]
    return "\n".join(f"[E{number}] {line}" for number, line in enumerate(lines, start=1))


def _system_or_default(system_prompt: str | None) -> str:
    """Return ``system_prompt``, or the built-in narrative system prompt when it is ``None``."""
    return _NARRATIVE_SYSTEM_PROMPT if system_prompt is None else system_prompt


def dossier_context_for_prompt(dossier: Dossier) -> str:
    """Return the first-20 baseline: the dossier text a narrative was built from before ADR-0038.

    The app now gets its bullets from :func:`questvector.core.bullet_choice.choose_bullets`,
    which sends exactly this text when a dossier has 20 bullets or fewer. This function stays
    as the baseline the measuring scripts and tests compare against.

    Args:
        dossier: The parsed dossier.

    Returns:
        The first :data:`NARRATIVE_CAPABILITIES_SENT` capability bullets, one per line.
        Chronology, Impact and contact details are never sent.
    """
    return "\n".join(c.text for c in dossier.capabilities[:NARRATIVE_CAPABILITIES_SENT])


def estimate_prompt_tokens(text: str) -> int:
    """Return a cautious upper estimate of the tokens in ``text``.

    Each ASCII digit counts as one token (tokenizers often split numbers digit by digit),
    other ASCII characters count at :data:`_ASCII_CHARS_PER_TOKEN` per token, and every
    other character counts as its UTF-8 length in bytes, the most a byte-level tokenizer
    can need. English, accented and non-Latin text are all covered. It is not a proof:
    text made of long unbroken strings (URLs, base64) can need more. Ollama 0.40.25 then
    refuses the prompt itself; an older version could cut it (ADR-0037).

    Args:
        text: The text to measure.

    Returns:
        The estimated number of tokens, rounded up.
    """
    digits = 0
    other_ascii = 0
    other_bytes = 0
    for char in text:
        if char.isascii():
            if char in string.digits:
                digits += 1
            else:
                other_ascii += 1
        else:
            other_bytes += len(char.encode("utf-8", "surrogatepass"))
    return digits + other_bytes + math.ceil(other_ascii / _ASCII_CHARS_PER_TOKEN)


def _ollama_prompt_text(system_prompt: str, prompt: str) -> str:
    """Return the single string an Ollama request sends as its prompt."""
    return f"{system_prompt}\n\n{prompt}"


def check_prompt_fits(
    system_prompt: str, prompt: str, *, reply_tokens: int = OLLAMA_MAX_TOKENS
) -> None:
    """Refuse an Ollama prompt that, with its reply, could not fit in the window.

    The one check, called when the request is prepared (before anything is shown or
    confirmed) and again by :class:`OllamaNarrativeGenerator` before it sends, so no caller
    can skip it. Nothing is sent when it raises.

    Args:
        system_prompt: The system prompt.
        prompt: The user prompt (dossier excerpts and job description).
        reply_tokens: The room kept for the reply.

    Raises:
        ContextWindowError: If the estimated prompt tokens plus ``reply_tokens`` are over
            :data:`OLLAMA_NUM_CTX`. The message holds only numbers, never the text.
    """
    estimate = estimate_prompt_tokens(_ollama_prompt_text(system_prompt, prompt))
    if estimate + reply_tokens > OLLAMA_NUM_CTX:
        raise ContextWindowError(
            f"The job posting is too long for the local model: the request needs up to about "
            f"{estimate:,} tokens plus {reply_tokens:,} for the reply, and the limit is "
            f"{OLLAMA_NUM_CTX:,}. Nothing was sent. Shorten the posting (keep the "
            "responsibilities and requirements) and try again. You can also export without "
            "the AI summary.",
            context={
                "estimated_prompt_tokens": estimate,
                "reply_tokens": reply_tokens,
                "window": OLLAMA_NUM_CTX,
            },
        )


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """Static metadata describing one supported LLM provider.

    Attributes:
        provider_id: Stable identifier used in the vault, the CLI's
            ``--provider`` flag, and the desktop bridge (e.g. ``"openai"``).
        display_name: Human-readable label for UI/CLI output. Spells out
            the OpenAI/ChatGPT relationship explicitly since that's a
            common point of confusion (see module docstring).
        is_local: ``True`` only for the Ollama provider, which stays on this
            machine only while its host is a loopback address; see
            :func:`is_remote`, the one place that decides what counts as
            remote.
        requires_api_key: Whether :func:`create_narrative_generator` needs
            a non-empty ``api_key`` for this provider.
        default_model: Model id used when the caller doesn't override one.
        api_key_setup_url: Where a user gets an API key for this provider,
            or ``None`` for providers that don't need one (Ollama). Shown
            by the CLI and desktop UI at the moment a key is requested, so
            the user isn't left guessing where to go.
        setup_note: A short human-readable clarification shown alongside
            the setup link -- e.g. spelling out that an OpenAI API key is
            not the same thing as a ChatGPT Plus subscription.
        install_extra: The ``pip install`` extra that provides this
            provider's SDK, or ``None`` if no extra package is needed
            (Ollama is driven over plain HTTP via the standard library).
        factory: Builds a ready-to-use generator for this provider. Called
            as ``factory(api_key=..., model=..., host=..., timeout=...)``
            by :func:`create_narrative_generator` -- a provider that
            doesn't need one of these (e.g. Ollama ignores ``api_key``)
            simply ignores that argument.
        endpoint: The API host the provider's SDK connects to by default,
            shown to the user before a send (R13). ``None`` for Ollama,
            whose destination is the configured host.
    """

    provider_id: str
    display_name: str
    is_local: bool
    requires_api_key: bool
    default_model: str
    api_key_setup_url: str | None
    setup_note: str
    install_extra: str | None
    factory: Callable[..., NarrativeGenerator]
    endpoint: str | None = None


def _make_anthropic(
    *, api_key: str | None, model: str, host: str | None, timeout: float | None
) -> NarrativeGenerator:
    return AnthropicNarrativeGenerator(api_key or "", model=model)


def _make_openai(
    *, api_key: str | None, model: str, host: str | None, timeout: float | None
) -> NarrativeGenerator:
    return OpenAINarrativeGenerator(api_key or "", model=model)


def _make_gemini(
    *, api_key: str | None, model: str, host: str | None, timeout: float | None
) -> NarrativeGenerator:
    return GeminiNarrativeGenerator(api_key or "", model=model)


def _make_ollama(
    *, api_key: str | None, model: str, host: str | None, timeout: float | None
) -> NarrativeGenerator:
    return OllamaNarrativeGenerator(
        model=model,
        host=host or DEFAULT_OLLAMA_HOST,
        timeout=timeout if timeout is not None else DEFAULT_OLLAMA_TIMEOUT,
    )


PROVIDERS: dict[str, ProviderSpec] = {
    "anthropic": ProviderSpec(
        provider_id="anthropic",
        display_name="Anthropic (Claude)",
        is_local=False,
        requires_api_key=True,
        default_model=DEFAULT_ANTHROPIC_MODEL,
        api_key_setup_url="https://console.anthropic.com/settings/keys",
        setup_note=(
            "Create a key on the Anthropic Console; "
            "billing is separate from a claude.ai subscription."
        ),
        install_extra="questvector[llm-anthropic]",
        factory=_make_anthropic,
        endpoint="api.anthropic.com",
    ),
    "openai": ProviderSpec(
        provider_id="openai",
        display_name="OpenAI (the API behind ChatGPT)",
        is_local=False,
        requires_api_key=True,
        default_model=DEFAULT_OPENAI_MODEL,
        api_key_setup_url="https://platform.openai.com/api-keys",
        setup_note=(
            "A ChatGPT Plus login is not the same account as an OpenAI API key -- "
            "keys are created (and billed separately) on the OpenAI Platform site, "
            "not inside the ChatGPT app."
        ),
        install_extra="questvector[llm-openai]",
        factory=_make_openai,
        endpoint="api.openai.com",
    ),
    "gemini": ProviderSpec(
        provider_id="gemini",
        display_name="Google Gemini",
        is_local=False,
        requires_api_key=True,
        default_model=DEFAULT_GEMINI_MODEL,
        api_key_setup_url="https://aistudio.google.com/apikey",
        setup_note="Create a free API key in Google AI Studio.",
        install_extra="questvector[llm-gemini]",
        factory=_make_gemini,
        endpoint="generativelanguage.googleapis.com",
    ),
    "ollama": ProviderSpec(
        provider_id="ollama",
        display_name="Ollama (local, no cloud account)",
        is_local=True,
        requires_api_key=False,
        default_model=DEFAULT_OLLAMA_MODEL,
        api_key_setup_url="https://ollama.com/download",
        setup_note=(
            "No account or key needed -- install Ollama, run it locally, and "
            "`ollama pull <model>` the model you want before using it here."
        ),
        install_extra=None,
        factory=_make_ollama,
    ),
}


def _redact(text: str, secret: str) -> str:
    """Remove an API key from text that is about to reach the user.

    SDK error messages are copied into :class:`LLMError` messages, which
    the CLI prints and the desktop app displays; this keeps the key out of
    them even if an SDK ever echoes it.

    Args:
        text: The message text.
        secret: The API key to remove. An empty key leaves ``text`` as is.

    Returns:
        ``text`` with every occurrence of ``secret`` replaced by
        ``[redacted]``.
    """
    return text.replace(secret, "[redacted]") if secret else text


def _model_not_found_error(provider_id: str, model: str, detail: str, api_key: str) -> LLMError:
    """Build the error for a model the provider says doesn't exist.

    A model id retired since the vault was set up (see backlog item 8)
    ends up here, so the message names the command that fixes it.

    Args:
        provider_id: The provider's key in :data:`PROVIDERS`.
        model: The model id that was requested.
        detail: The provider's own error message.
        api_key: The API key, removed from ``detail`` before it's shown.

    Returns:
        An :class:`LLMError` naming the provider, the model and the fix.
    """
    return LLMError(
        f"{PROVIDERS[provider_id].display_name} has no model '{model}', or this API key "
        f"can't use it -- choose another with "
        f"'qv vault set-key --provider {provider_id} --model NAME' "
        f"(provider said: {_redact(detail, api_key)})",
        context={"provider": provider_id, "model": model},
    )


class NarrativeGenerator(Protocol):
    """Interface for anything that can turn a prompt into narrative text."""

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate narrative text for the given prompt.

        Args:
            prompt: The fully-assembled prompt (dossier context + JD).
            system_prompt: The system prompt to send. ``None`` means the built-in
                narrative system prompt; :func:`send_narrative` always passes the
                request's own.

        Returns:
            The generated narrative text.

        Raises:
            LLMError: If generation fails for any reason.
        """
        ...


class AnthropicNarrativeGenerator:
    """:class:`NarrativeGenerator` backed by the Anthropic Messages API.

    Requires the optional ``anthropic`` dependency
    (``pip install questvector[llm-anthropic]``).

    Thinking is switched off for the models in
    :data:`ANTHROPIC_THINKING_OFF_MODELS`, which otherwise think by default
    and can spend the token limit before answering. See
    ``docs/decisions/0018-anthropic-thinking-off.md``.
    """

    def __init__(
        self, api_key: str, *, model: str = DEFAULT_ANTHROPIC_MODEL, max_tokens: int = 600
    ) -> None:
        """Initialize the generator with credentials and model settings.

        Args:
            api_key: The Anthropic API key, read from the encrypted vault
                (see :mod:`questvector.core.vault`) -- never from a
                plaintext config file.
            model: The Claude model identifier to use.
            max_tokens: Maximum tokens to generate per call.

        Raises:
            LLMError: If ``api_key`` is empty, or the ``anthropic`` package
                is not installed.
        """
        if not api_key:
            raise LLMError("No Anthropic API key configured in the vault")
        try:
            import anthropic
        except ImportError as exc:
            raise LLMError(
                "The 'anthropic' package is not installed; install with "
                "'pip install questvector[llm-anthropic]' to enable Anthropic narrative generation"
            ) from exc
        self._client = anthropic.Anthropic(api_key=api_key)
        self._api_key = api_key  # kept only to redact it from error messages
        self._model = model
        self._max_tokens = max_tokens

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate narrative text via the Anthropic Messages API.

        Args:
            prompt: The fully-assembled prompt (dossier context + JD).
            system_prompt: The system prompt to send; ``None`` means the
                built-in narrative system prompt.

        Returns:
            The generated narrative text, stripped of leading/trailing
            whitespace.

        Raises:
            LLMError: If the API call fails (network error, auth failure,
                rate limit, or an unexpected/empty response), the model
                declines the request, or it hits the token limit before
                writing any text.
        """
        import anthropic
        from anthropic.types import TextBlock

        system = _system_or_default(system_prompt)
        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                thinking=(
                    {"type": "between_tools"}
                    if self._model in ANTHROPIC_THINKING_OFF_MODELS
                    else anthropic.omit
                ),
            )
        except anthropic.APIError as exc:
            if isinstance(exc, anthropic.NotFoundError) and exc.type == "not_found_error":
                raise _model_not_found_error(
                    "anthropic", self._model, str(exc), self._api_key
                ) from exc
            raise LLMError(
                f"LLM API call failed: {_redact(str(exc), self._api_key)}",
                context={"model": self._model},
            ) from exc

        context: dict[str, object] = {"model": self._model, "stop_reason": response.stop_reason}
        # A decline can arrive with partial text, so it is checked first.
        if response.stop_reason == "refusal":
            raise LLMError("The model declined to write this narrative", context=context)

        text_blocks = [block.text for block in response.content if isinstance(block, TextBlock)]
        if not text_blocks:
            if response.stop_reason == "max_tokens":
                raise LLMError(
                    f"The model hit its {self._max_tokens}-token limit before writing an answer",
                    context=context,
                )
            if not response.content:
                raise LLMError("LLM returned an empty response", context=context)
            raise LLMError("LLM response contained no text content", context=context)
        return "\n".join(text_blocks).strip()


class OpenAINarrativeGenerator:
    """:class:`NarrativeGenerator` backed by the OpenAI Chat Completions API.

    This talks to the OpenAI Platform API -- the same underlying models as
    the ChatGPT product, but a separate account and API key from a ChatGPT
    subscription (see :data:`PROVIDERS`\\ ``["openai"].setup_note``).

    Requires the optional ``openai`` dependency
    (``pip install questvector[llm-openai]``).
    """

    def __init__(
        self, api_key: str, *, model: str = DEFAULT_OPENAI_MODEL, max_tokens: int = 600
    ) -> None:
        """Initialize the generator with credentials and model settings.

        Args:
            api_key: The OpenAI API key, read from the encrypted vault.
            model: The OpenAI model identifier to use.
            max_tokens: Maximum tokens to generate per call.

        Raises:
            LLMError: If ``api_key`` is empty, or the ``openai`` package is
                not installed.
        """
        if not api_key:
            raise LLMError("No OpenAI API key configured in the vault")
        try:
            import openai
        except ImportError as exc:
            raise LLMError(
                "The 'openai' package is not installed; install with "
                "'pip install questvector[llm-openai]' to enable OpenAI narrative generation"
            ) from exc
        self._client = openai.OpenAI(api_key=api_key)
        self._api_key = api_key  # kept only to redact it from error messages
        self._model = model
        self._max_tokens = max_tokens

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate narrative text via the OpenAI Chat Completions API.

        Args:
            prompt: The fully-assembled prompt (dossier context + JD).
            system_prompt: The system prompt to send; ``None`` means the
                built-in narrative system prompt.

        Returns:
            The generated narrative text, stripped of leading/trailing
            whitespace.

        Raises:
            LLMError: If the API call fails (network error, auth failure,
                rate limit, or an unexpected/empty response).
        """
        import openai

        system = _system_or_default(system_prompt)
        try:
            response = self._client.chat.completions.create(
                model=self._model,
                max_tokens=self._max_tokens,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            )
        except openai.OpenAIError as exc:
            if isinstance(exc, openai.NotFoundError) and exc.code == "model_not_found":
                raise _model_not_found_error(
                    "openai", self._model, str(exc), self._api_key
                ) from exc
            raise LLMError(
                f"LLM API call failed: {_redact(str(exc), self._api_key)}",
                context={"model": self._model},
            ) from exc

        choices = response.choices
        content = choices[0].message.content if choices else None
        if not content:
            raise LLMError("LLM returned an empty response", context={"model": self._model})
        return content.strip()


class GeminiNarrativeGenerator:
    """:class:`NarrativeGenerator` backed by Google's Gemini API.

    Requires the optional ``google-genai`` dependency
    (``pip install questvector[llm-gemini]``).
    """

    def __init__(
        self, api_key: str, *, model: str = DEFAULT_GEMINI_MODEL, max_tokens: int = 600
    ) -> None:
        """Initialize the generator with credentials and model settings.

        Args:
            api_key: The Gemini API key, read from the encrypted vault.
            model: The Gemini model identifier to use.
            max_tokens: Maximum output tokens per call.

        Raises:
            LLMError: If ``api_key`` is empty, or the ``google-genai``
                package is not installed.
        """
        if not api_key:
            raise LLMError("No Gemini API key configured in the vault")
        try:
            from google import genai
        except ImportError as exc:
            raise LLMError(
                "The 'google-genai' package is not installed; install with "
                "'pip install questvector[llm-gemini]' to enable Gemini narrative generation"
            ) from exc
        self._client = genai.Client(api_key=api_key)
        self._api_key = api_key  # kept only to redact it from error messages
        self._model = model
        self._max_tokens = max_tokens

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate narrative text via the Gemini API.

        Args:
            prompt: The fully-assembled prompt (dossier context + JD).
            system_prompt: The system prompt to send; ``None`` means the
                built-in narrative system prompt.

        Returns:
            The generated narrative text, stripped of leading/trailing
            whitespace.

        Raises:
            LLMError: If the API call fails (network error, auth failure,
                rate limit, or an unexpected/empty response).
        """
        from google.genai import errors as genai_errors
        from google.genai import types as genai_types

        system = _system_or_default(system_prompt)
        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=prompt,
                config=genai_types.GenerateContentConfig(
                    system_instruction=system,
                    max_output_tokens=self._max_tokens,
                ),
            )
        except genai_errors.APIError as exc:
            if (
                isinstance(exc, genai_errors.ClientError)
                and exc.code == 404
                and exc.status == "NOT_FOUND"
            ):
                raise _model_not_found_error(
                    "gemini", self._model, str(exc), self._api_key
                ) from exc
            raise LLMError(
                f"LLM API call failed: {_redact(str(exc), self._api_key)}",
                context={"model": self._model},
            ) from exc

        text = getattr(response, "text", None)
        if not text:
            raise LLMError("LLM returned an empty response", context={"model": self._model})
        if not isinstance(text, str):
            raise LLMError(
                "LLM returned a response that is not text", context={"model": self._model}
            )
        return text.strip()


class OllamaNarrativeGenerator:
    """:class:`NarrativeGenerator` backed by a locally-running Ollama server.

    This is the only generator in this module that makes no request off
    the local machine: it talks over plain HTTP (standard library only, no
    extra dependency) to an Ollama server the user has already installed
    and started, with the target model already pulled. If nothing is
    listening at ``host``, the model isn't pulled, or the server is too
    slow, generation fails with a clear, actionable :class:`LLMError`
    rather than a raw traceback.

    Thinking is always switched off (``"think": false``): a thinking model
    otherwise spends the whole token budget reasoning and returns no
    answer. See ``docs/decisions/0012-ollama-thinking-off.md``.
    """

    def __init__(
        self,
        *,
        model: str,
        host: str = DEFAULT_OLLAMA_HOST,
        max_tokens: int = OLLAMA_MAX_TOKENS,
        timeout: float = DEFAULT_OLLAMA_TIMEOUT,
    ) -> None:
        """Initialize the generator with a model name and server address.

        Args:
            model: The Ollama model tag to use (e.g. ``"gemma4:12b-it-q4_K_M"``). Must
                already be pulled locally via ``ollama pull <model>``.
            host: Base URL of the local Ollama server.
            max_tokens: Maximum tokens to generate per call.
            timeout: Seconds to wait for the server's full response.

        Raises:
            LLMError: If ``model`` is empty, ``host`` isn't an
                ``http://`` or ``https://`` URL, or ``timeout`` isn't
                positive.
        """
        if not model:
            raise LLMError(
                "An Ollama model name is required (e.g. 'gemma4:12b-it-q4_K_M') -- "
                "run 'ollama pull <model>' first"
            )
        # urllib also opens file:// and ftp:// URLs; only HTTP reaches Ollama.
        parsed = urllib.parse.urlsplit(host)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise LLMError(
                f"The Ollama host must be an http:// or https:// URL, got {host!r} "
                f"(the default is {DEFAULT_OLLAMA_HOST})",
                context={"host": host},
            )
        if timeout <= 0:
            raise LLMError(
                f"The Ollama timeout must be a positive number of seconds, got {timeout!r}",
                context={"timeout": timeout},
            )
        self._model = model
        self._host = host.rstrip("/")
        self._max_tokens = max_tokens
        self._timeout = timeout

    def generate(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate narrative text via the local Ollama HTTP API.

        Args:
            prompt: The fully-assembled prompt (dossier context + JD).
            system_prompt: The system prompt to send; ``None`` means the
                built-in narrative system prompt.

        Returns:
            The generated narrative text, stripped of leading/trailing
            whitespace.

        Raises:
            LLMError: If the prompt and the reply's room can't fit in the context window
                (nothing is sent), if the local Ollama server can't be reached, doesn't
                have the model, rejects the request, doesn't answer within the timeout,
                or returns an empty or unparseable response. Ollama's own refusal of a
                prompt longer than the model's window has its own message.
        """
        system = _system_or_default(system_prompt)
        body, context = self._post(system, prompt, self._max_tokens)
        text = body.get("response")
        if not text:
            context["done_reason"] = body.get("done_reason")
            context["eval_count"] = body.get("eval_count")
            if body.get("done_reason") != "length":
                raise LLMError("Ollama returned an empty response", context=context)
            if body.get("thinking"):
                raise LLMError(
                    f"The model spent its whole {self._max_tokens}-token limit reasoning "
                    "and never answered -- it is a thinking model that ignored the "
                    "request to switch thinking off",
                    context=context,
                )
            raise LLMError(
                f"The model hit its {self._max_tokens}-token limit before writing an answer",
                context=context,
            )
        if not isinstance(text, str):
            raise LLMError("Ollama returned a response that is not text", context=context)
        return text.strip()

    def ask_on_this_machine(self, system_prompt: str, prompt: str, *, max_tokens: int) -> str:
        """Send a request that may hold the whole bullet list, and only to this machine.

        The bullet choice (:mod:`questvector.core.bullet_choice`, ADR-0038) is the one
        caller. The guard is here, before anything is built or sent, so no caller can send
        the full list to a host that is not this machine, whatever it checked before.

        Args:
            system_prompt: The system prompt.
            prompt: The user prompt.
            max_tokens: The room kept for the reply (``num_predict``).

        Returns:
            The reply, stripped; an empty string when the server sent no text (the caller
            decides what that means).

        Raises:
            LLMError: If the host is not a loopback address (nothing is sent), if the
                server can't be reached, doesn't have the model, rejects the request or
                doesn't answer within the timeout, or sends a reply that is not text.
            ContextWindowError: If the prompt and the reply's room can't fit in the window,
                or Ollama refuses it as too long.
        """
        if is_remote("ollama", self._host):
            raise LLMError(
                "Refused: the full list of capability bullets is only ever sent to Ollama "
                "on this machine, and this host is not this machine. Nothing was sent.",
                context={"host": self._host},
            )
        body, context = self._post(system_prompt, prompt, max_tokens)
        text = body.get("response")
        if text is None or text == "":
            return ""
        if not isinstance(text, str):
            raise LLMError("Ollama returned a response that is not text", context=context)
        return text.strip()

    def _post(
        self, system: str, prompt: str, max_tokens: int
    ) -> tuple[dict[str, Any], dict[str, object]]:
        """Send one ``/api/generate`` request and return the decoded reply.

        Args:
            system: The system prompt.
            prompt: The user prompt.
            max_tokens: The room kept for the reply (``num_predict``).

        Returns:
            The reply's JSON object and the diagnostic context for any error built from it.

        Raises:
            ContextWindowError: If the prompt can't fit, or Ollama refuses it as too long.
            LLMError: For every other failure, with the messages the summary has always had.
        """
        check_prompt_fits(system, prompt, reply_tokens=max_tokens)
        payload = json.dumps(
            {
                "model": self._model,
                "prompt": _ollama_prompt_text(system, prompt),
                "stream": False,
                "think": False,
                "options": {"num_ctx": OLLAMA_NUM_CTX, "num_predict": max_tokens},
            }
        ).encode("utf-8")
        # S310: the scheme is limited to http(s) in __init__ (tests/test_llm.py).
        request = urllib.request.Request(  # noqa: S310
            f"{self._host}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        context: dict[str, object] = {"model": self._model, "host": self._host}
        try:
            body = read_json(request, self._timeout)
        # HTTPError subclasses URLError, so it must be caught first: a 404
        # means the server answered, not that it's unreachable.
        except urllib.error.HTTPError as exc:
            detail = _ollama_error_detail(exc)
            context["ollama_error"] = detail
            if exc.code == 404:
                raise LLMError(
                    f"Model '{self._model}' isn't downloaded on the Ollama server at "
                    f"{self._host} -- run 'ollama pull {self._model}'",
                    context=context,
                ) from exc
            refusal = _context_refusal(detail, context)
            if refusal is not None:
                raise refusal from exc
            raise LLMError(
                f"Ollama rejected the request (HTTP {exc.code}): {detail}", context=context
            ) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise self._timeout_error(context) from exc
            raise LLMError(
                f"Could not reach the local Ollama server at {self._host} -- "
                "is it running? (see https://ollama.com)",
                context=context,
            ) from exc
        # A timeout while reading the response isn't wrapped in URLError.
        except TimeoutError as exc:
            raise self._timeout_error(context) from exc
        except (OSError, http.client.HTTPException) as exc:
            # A connection that fails while the reply is being read (a reset, an
            # IncompleteRead) is not wrapped in URLError. Timeouts, caught above, keep
            # their own message.
            raise LLMError(
                f"The connection to the Ollama server at {self._host} was lost while its "
                "reply was being read -- is it still running? Nothing was written.",
                context=context,
            ) from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise LLMError(
                "Ollama returned a response that could not be parsed", context=context
            ) from exc

        # An error can also come back in a reply that is not an HTTP error.
        refusal = _context_refusal(body.get("error"), context)
        if refusal is not None:
            raise refusal
        return body, context

    def _timeout_error(self, context: dict[str, object]) -> LLMError:
        """Build the error for a server that didn't answer in time.

        Args:
            context: Diagnostic details for the error.

        Returns:
            An :class:`LLMError` naming the timeout and how to raise it.
        """
        return LLMError(
            f"Ollama didn't finish within its {self._timeout:g}-second limit -- the model may be "
            "loading or too slow for this machine; raise the limit with "
            "'qv vault set-key --provider ollama --timeout SECONDS'",
            context={**context, "timeout": self._timeout},
        )


# An opener that ignores proxy settings (the http_proxy variables and the macOS system
# settings, which ``urlopen`` follows). It is used for a loopback host only, so a request to
# Ollama on this machine can never be handed to a proxy. ADR-0038.
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def read_json(request: urllib.request.Request, timeout: float) -> Any:
    """Send ``request`` and parse the JSON body of the answer.

    A request to a loopback host never goes through a proxy; any other host keeps the
    behaviour of :func:`urllib.request.urlopen`, which follows the proxy settings.

    Args:
        request: A request to an Ollama server, whose host the caller limits to http(s).
        timeout: Seconds to wait for the server.

    Returns:
        The decoded JSON body.
    """
    # The scheme is limited to http(s) by the callers (OllamaNarrativeGenerator.__init__).
    open_request = (
        _NO_PROXY_OPENER.open if _is_loopback_host(request.full_url) else urllib.request.urlopen
    )
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with open_request(request, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _context_refusal(detail: object, context: dict[str, object]) -> ContextWindowError | None:
    """Build the error for Ollama's own refusal of a prompt longer than the window.

    Ollama 0.40.25 answers a prompt that is too long for the model with an error ("the
    prompt is longer than the context length currently available to the model; ...")
    instead of cutting it. The window can be smaller than the one asked for when the model's
    own maximum is lower. See docs/decisions/0037-ollama-context-window.md.

    Args:
        detail: The error text from Ollama's reply, or anything else if it sent none.
        context: Diagnostic details for the error.

    Returns:
        A :class:`ContextWindowError` saying what to do, or ``None`` if ``detail`` is not that
        refusal.
    """
    if not isinstance(detail, str) or "longer than the context" not in detail.lower():
        return None
    return ContextWindowError(
        f"Ollama refused the request: the prompt is longer than the context length available "
        f"to the model (Ollama said: {detail}). No summary was made. Shorten the job posting, "
        "use a model with a larger context length, or export without the AI summary.",
        context={**context, "ollama_error": detail},
    )


def _ollama_error_detail(exc: urllib.error.HTTPError) -> str:
    """Extract Ollama's error message from an HTTP error response.

    Args:
        exc: The HTTP error raised by ``urlopen``.

    Returns:
        The ``error`` field of Ollama's JSON body, or the HTTP reason
        phrase if the body is missing or isn't Ollama's JSON shape.
    """
    try:
        detail = json.loads(exc.read().decode("utf-8")).get("error")
    except OSError, ValueError, AttributeError:
        detail = None
    return str(detail) if detail else str(exc.reason)


def create_narrative_generator(
    provider: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
    host: str | None = None,
    timeout: float | None = None,
) -> NarrativeGenerator:
    """Build a :class:`NarrativeGenerator` for the given provider id.

    This is the single dispatch point from a provider id (as stored in the
    vault, or passed on the CLI) to a concrete generator -- callers (the
    CLI, the desktop bridge) should use this instead of importing and
    instantiating a provider class directly, so provider selection logic
    lives in one place.

    Args:
        provider: One of the keys in :data:`PROVIDERS`
            (``"anthropic"``, ``"openai"``, ``"gemini"``, ``"ollama"``).
        api_key: The provider's API key. Required for every provider
            except ``"ollama"``, which needs none.
        model: Model override. Defaults to the provider's
            :attr:`ProviderSpec.default_model` when not given.
        host: Server override, used only by ``"ollama"`` to point at a
            non-default local server address.
        timeout: Seconds to wait for a response, used only by
            ``"ollama"``. Defaults to :data:`DEFAULT_OLLAMA_TIMEOUT`.

    Returns:
        A ready-to-use :class:`NarrativeGenerator`.

    Raises:
        LLMError: If ``provider`` is not a known provider id, or a
            provider that requires an API key was not given one.
    """
    spec = PROVIDERS.get(provider)
    if spec is None:
        known = ", ".join(sorted(PROVIDERS))
        raise LLMError(f"Unknown LLM provider '{provider}' (known providers: {known})")

    resolved_model = model or spec.default_model
    return spec.factory(api_key=api_key, model=resolved_model, host=host, timeout=timeout)


def build_narrative_prompt(
    dossier_context: str, job_description: str, *, tone_style: str | None = None
) -> str:
    """Assemble the user-turn prompt for narrative generation.

    Args:
        dossier_context: Relevant excerpts pulled from the candidate's
            dossier (kept short and factual -- never the whole document), one per
            line. They are sent labelled ``[E1]``, ``[E2]`` ... (:func:`label_excerpts`).
        job_description: The target job description's raw text.
        tone_style: Optional tone hint from a mission template's
            ``output_formatting.tone_style`` (e.g. "executive-tactical"),
            per the ``CONTRIBUTING_TEMPLATES.md`` schema. When set, it is
            passed through as a stylistic instruction; it never overrides
            the factual-accuracy constraint in the system prompt.

    Returns:
        A single string ready to pass to :meth:`NarrativeGenerator.generate`.
    """
    tone_instruction = f"Tone: {tone_style}. " if tone_style else ""
    return (
        "Dossier excerpts:\n"
        f"{label_excerpts(dossier_context)}\n\n"
        "Target job description:\n"
        f"{job_description.strip()}\n\n"
        f"{tone_instruction}Write a resume summary of 3 or 4 sentences, never more, tailored "
        "to this job: pick the facts most relevant to it and leave the rest out, using only "
        "facts present in the dossier excerpts above. Each claim must "
        "come from a single excerpt: do not join facts from different excerpts, do not say "
        "one thing caused or was part of another unless an excerpt says so, and do not "
        "mention the labels. Reply with the summary paragraph only."
    )


def _is_loopback_host(host: str | None) -> bool:
    """Return whether an Ollama host URL points at this machine.

    Only the literal host name counts: ``localhost`` (any case, optional
    trailing dot) or an IP address in 127.0.0.0/8 or ``::1``. No DNS lookup is
    made (that would be a new network call), so a name that merely resolves to
    a loopback address, or that only starts with "localhost" (for example
    ``localhost.example.com``), is not loopback.

    Args:
        host: The configured host URL, or ``None`` for the default.

    Returns:
        ``True`` for a loopback host; ``False`` for anything else, including a
        value that can't be parsed.
    """
    try:
        hostname = urllib.parse.urlsplit(host or DEFAULT_OLLAMA_HOST).hostname
    except ValueError:
        return False
    if not hostname:
        return False
    name = hostname.rstrip(".").lower()
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def is_remote(provider_id: str, host: str | None = None) -> bool:
    """Decide whether sending to a provider leaves this machine (PRD R13).

    The one place that decides this; the CLI and the desktop bridge both call it.

    Args:
        provider_id: A key of :data:`PROVIDERS`.
        host: The configured server host, used only by a provider whose
            :attr:`ProviderSpec.is_local` is ``True``.

    Returns:
        ``True`` for Anthropic, OpenAI and Gemini always, and for Ollama unless
        its host is a loopback address. An unknown provider counts as remote.
    """
    spec = PROVIDERS.get(provider_id)
    if spec is None or not spec.is_local:
        return True
    return not _is_loopback_host(host)


@dataclass(frozen=True, slots=True)
class NarrativeRequest:
    """Everything a narrative request sends, in one object (PRD R13, ADR-0034).

    The text the user is shown and the text that is sent both come from this
    object, so they cannot differ. It never holds the API key.

    Attributes:
        provider_id: Key of :data:`PROVIDERS`.
        display_name: The provider's human-readable name.
        model: The model id that will be used.
        destination: Where the request goes: the provider's default API host, or
            the configured Ollama host.
        remote: Whether sending leaves this machine (:func:`is_remote`).
        system_prompt: The system prompt.
        user_prompt: The user prompt (dossier excerpts and job description).
    """

    provider_id: str
    display_name: str
    model: str
    destination: str
    remote: bool
    system_prompt: str
    user_prompt: str

    def token(self) -> str:
        """Return a hash of the exact request content, for the desktop's two steps.

        Returns:
            A SHA-256 hex digest of the provider, model, destination and both
            prompts. It is a content hash, not a secret or a signature.
        """
        content = json.dumps(
            [
                self.provider_id,
                self.model,
                self.destination,
                self.system_prompt,
                self.user_prompt,
            ],
            ensure_ascii=False,
        )
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def preview_text(self) -> str:
        """Return the text shown to the user before a send.

        Returns:
            The provider, model and destination, then the system prompt and the
            user prompt exactly as they are sent.
        """
        return (
            f"Provider: {self.display_name} ({self.provider_id})\n"
            f"Model: {self.model}\n"
            f"Destination: {self.destination}\n\n"
            f"--- System prompt ---\n{self.system_prompt}\n\n"
            f"--- User prompt (dossier excerpts and job description) ---\n{self.user_prompt}"
        )

    def local_notice(self) -> str | None:
        """Return the one-line note for a request that stays on this machine.

        Returns:
            The sentence, or ``None`` for a remote request.
        """
        if self.remote:
            return None
        return f"{self.display_name} at {self.destination} is on this machine: nothing leaves it."

    def to_dict(self) -> dict[str, object]:
        """Return the request as plain data for the desktop bridge.

        Returns:
            The fields the window shows, plus the confirmation token.
        """
        return {
            "provider": self.provider_id,
            "display_name": self.display_name,
            "model": self.model,
            "destination": self.destination,
            "remote": self.remote,
            "system_prompt": self.system_prompt,
            "user_prompt": self.user_prompt,
            "notice": self.local_notice(),
            "token": self.token(),
        }


def prepare_narrative(
    provider: str,
    *,
    api_key: str | None,
    model: str | None,
    host: str | None,
    timeout: float | None,
    dossier_context: str,
    job_description: str,
    tone_style: str | None = None,
) -> tuple[NarrativeRequest, NarrativeGenerator]:
    """Build the request to show and the generator that will send it.

    Nothing is sent. The generator is created first, so a missing key or SDK
    fails before the user is asked to confirm a send that couldn't happen.

    Args:
        provider: A key of :data:`PROVIDERS`.
        api_key: The provider's API key; used only to build the generator.
        model: Model override; the provider's default when ``None``.
        host: Server override (Ollama).
        timeout: Response timeout in seconds (Ollama).
        dossier_context: The dossier text to send (:func:`dossier_context_for_prompt`).
        job_description: The posting's raw text.
        tone_style: Optional tone hint (see :func:`build_narrative_prompt`).

    Returns:
        The request and the generator; send only through :func:`send_narrative`.

    Raises:
        LLMError: If the provider is unknown or its generator can't be built, or, for
            Ollama, the prompt could not fit in the context window
            (:func:`check_prompt_fits`), so nobody is asked to confirm a request that
            can't be sent.
    """
    generator = create_narrative_generator(
        provider, api_key=api_key, model=model, host=host, timeout=timeout
    )
    spec = PROVIDERS[provider]
    destination = spec.endpoint or (host or DEFAULT_OLLAMA_HOST).rstrip("/")
    remote = is_remote(provider, host)
    # The catalog label of a local provider ("Ollama (local, ...)") would be false for a
    # host that is not this machine, so a remote one is labelled as such.
    display_name = (
        f"{spec.display_name.split(' (')[0]} (remote host)"
        if remote and spec.is_local
        else spec.display_name
    )
    request = NarrativeRequest(
        provider_id=provider,
        display_name=display_name,
        model=model or spec.default_model,
        destination=destination,
        remote=remote,
        system_prompt=_NARRATIVE_SYSTEM_PROMPT,
        user_prompt=build_narrative_prompt(dossier_context, job_description, tone_style=tone_style),
    )
    if provider == "ollama":
        check_prompt_fits(request.system_prompt, request.user_prompt)
    return request, generator


def send_narrative(generator: NarrativeGenerator, request: NarrativeRequest) -> str:
    """Send a request. The only way the CLI and the bridge call a generator.

    Args:
        generator: The generator built with ``request`` by :func:`prepare_narrative`.
        request: The request the user was shown.

    Returns:
        The generated narrative text.

    Raises:
        LLMError: If generation fails.
    """
    return generator.generate(request.user_prompt, system_prompt=request.system_prompt)
