"""A fake Ollama server for tests of the bullet choice (ADR-0038).

It replaces ``urllib.request.OpenerDirector.open``, the one place every Ollama request passes
through (``urlopen`` calls it, and so does the no-proxy opener a loopback host uses), so no
test needs a network, a port or a running server. It answers the first request (the one that
holds every numbered bullet) and the summary request separately and records each one.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import Message
from types import TracebackType
from typing import Any

import pytest

# The first request is the only one whose prompt starts the bullets with this heading.
CHOICE_MARKER = "Capability bullets:\n"


class FakeResponse:
    """What ``open`` returns: a context manager with a JSON body."""

    def __init__(self, body: dict[str, Any]) -> None:
        self._body = json.dumps(body).encode("utf-8")

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    def read(self) -> bytes:
        return self._body


@dataclass
class FakeOllama:
    """Answers the two kinds of request an export can make.

    Attributes:
        choice: What the first request gets: text (the reply), a dict (the whole JSON body)
            or an exception to raise.
        summary: What the summary request gets, in the same forms.
        requests: Every request seen, as ``{"url", "payload", "timeout", "kind"}``.
        on_request: Called with the kind just before a request is answered, to see what the
            user had been told by then.
    """

    choice: str | dict[str, Any] | BaseException = ""
    summary: str | dict[str, Any] | BaseException = "I run field service teams."
    requests: list[dict[str, Any]] = field(default_factory=list)
    on_request: Callable[[str], object] | None = None

    def install(self, monkeypatch: pytest.MonkeyPatch) -> FakeOllama:
        """Route every request through this fake, for the rest of the test."""
        fake = self

        def open_(
            _opener: object,
            request: urllib.request.Request,
            data: object = None,
            timeout: float = 0,
        ) -> FakeResponse:
            payload = json.loads(request.data or b"{}")
            kind = "choice" if CHOICE_MARKER in payload.get("prompt", "") else "summary"
            fake.requests.append(
                {"url": request.full_url, "payload": payload, "timeout": timeout, "kind": kind}
            )
            if fake.on_request is not None:
                fake.on_request(kind)
            answer = fake.choice if kind == "choice" else fake.summary
            if isinstance(answer, BaseException):
                raise answer
            body = answer if isinstance(answer, dict) else {"response": answer}
            return FakeResponse(body)

        monkeypatch.setattr(urllib.request.OpenerDirector, "open", open_)
        return self

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        """Return the requests of one kind, ``"choice"`` or ``"summary"``."""
        return [request for request in self.requests if request["kind"] == kind]


def http_error(code: int, body: dict[str, Any] | None = None) -> Exception:
    """Return the ``HTTPError`` urllib raises for a non-2xx Ollama reply."""
    return urllib.error.HTTPError(
        "http://localhost:11434/api/generate",
        code,
        "Error",
        Message(),
        io.BytesIO(json.dumps(body or {}).encode()),
    )
