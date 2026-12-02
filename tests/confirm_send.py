"""Helpers for the R13 confirmation step (ADR-0034), shared by the CLI and bridge tests.

A remote narrative request is never sent without a confirmation, so every test that
reaches a remote provider (mocked) answers it here.
"""

from __future__ import annotations

import io
import sys
from typing import Any
from urllib.parse import urlsplit

import pytest

from questvector import cli
from questvector.desktop.app import Api


def answer_confirmation(
    monkeypatch: pytest.MonkeyPatch, answer: str = "y\n", *, tty: bool = True
) -> None:
    """Make ``qv export --narrative`` read ``answer`` as the reply to its question.

    Args:
        monkeypatch: Restores stdin and the terminal check after the test.
        answer: The text stdin holds; ``""`` is end of input.
        tty: What the CLI is told about stdin being a terminal.
    """
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: tty)
    monkeypatch.setattr(sys, "stdin", io.StringIO(answer))


def destination_hostname(preview: str) -> str | None:
    """Parse the ``Destination:`` line of a preview and return its host name, compared exactly.

    Args:
        preview: The preview text (``NarrativeRequest.preview_text()`` or the CLI's stderr).

    Returns:
        The host name, or ``None`` if there is no destination line.
    """
    for line in preview.splitlines():
        if line.startswith("Destination: "):
            destination = line.removeprefix("Destination: ").strip()
            return urlsplit(destination if "//" in destination else f"//{destination}").hostname
    return None


def generate_confirmed(api: Api, workspace_dir: object, jd_text: str, passphrase: str) -> Any:
    """Run the desktop's two steps the way the window does: preview, then send its token.

    Args:
        api: The bridge.
        workspace_dir: The workspace directory (anything ``str()`` turns into a path).
        jd_text: The job description text.
        passphrase: The vault passphrase.

    Returns:
        The ``generate_narrative`` response, or the failed preview response.
    """
    preview = api.preview_narrative(str(workspace_dir), jd_text, passphrase)
    if not preview["ok"]:
        return preview
    return api.generate_narrative(str(workspace_dir), jd_text, passphrase, preview["data"]["token"])
