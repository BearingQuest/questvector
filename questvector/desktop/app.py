"""pywebview desktop shell entry point and JS/Python bridge.

The :class:`Api` class is exposed to the front-end JavaScript
(``questvector/desktop/web/app.js``) via ``pywebview``'s ``js_api``
mechanism. Every method returns a plain, JSON-serializable dict shaped as
either ``{"ok": True, "data": ...}`` or ``{"ok": False, "error": "..."}`` —
deliberately never letting a :class:`~questvector.exceptions.QuestVectorError`
propagate as an unhandled JS-side exception, so the UI can always render a
clean error state (Lock-On Red) instead of a broken promise.

``Api`` methods are plain, dependency-injectable Python and are exercised
directly in tests without ever creating a real window — no display server,
GUI toolkit, or pywebview runtime is required to test the bridge logic.
"""

from __future__ import annotations

import hmac
from datetime import date
from pathlib import Path
from typing import Any

from questvector.config import CONTACT_FILENAME
from questvector.core import matcher, templates, workspace
from questvector.core.bullet_choice import (
    BulletChoice,
    choice_request,
    choose_bullets,
    select_without_model,
)
from questvector.core.contact import parse_contact
from questvector.core.export_check import check_docx
from questvector.core.exporter import export_bundle as _export_bundle
from questvector.core.exporter import export_resume, resolve_bundle_path
from questvector.core.guardrails import check_narrative
from questvector.core.llm import (
    PROVIDERS,
    NarrativeGenerator,
    NarrativeRequest,
    create_narrative_generator,
    prepare_narrative,
    send_narrative,
)
from questvector.core.markdown_parser import parse_dossier
from questvector.core.models import Dossier, MissionTemplate
from questvector.core.resume import build_resume, validate_cutoff_years
from questvector.core.vault import VaultData, load_vault, update_vault
from questvector.exceptions import ExportError, LLMError, QuestVectorError

_VAULT_FILENAME = ".questvector.vault"


def _template_search_dirs(workspace_dir: Path) -> list[Path]:
    """Return the ordered list of directories a workspace searches for templates.

    Args:
        workspace_dir: The workspace directory.

    Returns:
        ``templates/starter`` (built-in, R1 and ADR-0009), then
        ``templates/community`` (contributions per ``CONTRIBUTING_TEMPLATES.md``),
        then ``templates/`` itself as a final fallback.
    """
    return [
        workspace_dir / "templates" / "starter",
        workspace_dir / "templates" / "community",
        workspace_dir / "templates",
    ]


def _today() -> date:
    """Return today's date. The one place the bridge reads the clock; tests replace it."""
    return date.today()


def _ok(data: Any = None) -> dict[str, Any]:
    """Build a successful bridge response.

    Args:
        data: The JSON-serializable payload to return to the front-end.

    Returns:
        ``{"ok": True, "data": data}``.
    """
    return {"ok": True, "data": data}


def _err(exc: Exception) -> dict[str, Any]:
    """Build a failed bridge response from an exception.

    Args:
        exc: The exception raised while handling the request.

    Returns:
        ``{"ok": False, "error": "<message>"}``.
    """
    return {"ok": False, "error": str(exc)}


def _token_matches(token: object, request: NarrativeRequest) -> bool:
    """Return whether a page-supplied confirmation token is the hash of ``request``.

    Args:
        token: The value the page sent back; anything that is not a string never matches.
        request: The request rebuilt from the workspace.

    Returns:
        ``True`` only for an exact match.
    """
    if not isinstance(token, str):
        return False
    return hmac.compare_digest(token.encode("utf-8"), request.token().encode("utf-8"))


class Api:
    """JS-callable bridge exposing QuestVector's core engine to the UI."""

    def launch_workspace(self, dir_path: str) -> dict[str, Any]:
        """Initialize a workspace directory (``qv launch`` equivalent).

        Args:
            dir_path: Absolute path to the workspace directory.

        Returns:
            A bridge response wrapping a
            :class:`~questvector.core.workspace.WorkspaceInitResult` summary.
        """
        try:
            result = workspace.init_workspace(Path(dir_path))
            return _ok(
                {
                    "workspace_dir": str(result.workspace_dir),
                    "created_files": [str(p) for p in result.created_files],
                    "skipped_files": [str(p) for p in result.skipped_files],
                }
            )
        except QuestVectorError as exc:
            return _err(exc)

    def get_dossier(self, dir_path: str) -> dict[str, Any]:
        """Parse and return the workspace's dossier.

        Args:
            dir_path: Absolute path to the workspace directory.

        Returns:
            A bridge response wrapping the parsed dossier's capabilities,
            chronology, and impact sections.
        """
        try:
            dossier = parse_dossier(Path(dir_path))
            return _ok(
                {
                    "capabilities": [
                        {"domain": c.domain, "text": c.text} for c in dossier.capabilities
                    ],
                    "chronology": [
                        {"heading": e.heading, "bullets": list(e.bullets)}
                        for e in dossier.chronology
                    ],
                    "impact": [
                        {"heading": s.heading, "bullets": list(s.bullets)} for s in dossier.impact
                    ],
                }
            )
        except QuestVectorError as exc:
            return _err(exc)

    def list_templates(self, dir_path: str) -> dict[str, Any]:
        """List mission templates available in a workspace.

        Args:
            dir_path: Absolute path to the workspace directory.

        Returns:
            A bridge response wrapping a list of ``{id, title, weight_sum}``
            entries found under ``templates/starter/``, ``templates/community/``,
            and ``templates/``.
        """
        try:
            workspace_dir = Path(dir_path)
            found: list[dict[str, Any]] = []
            for directory in _template_search_dirs(workspace_dir):
                for path in templates.list_template_files(directory):
                    template = templates.load_template(path)
                    found.append(
                        {
                            "id": template.template_id,
                            "title": template.title,
                            "weight_sum": template.weight_sum(),
                            "path": str(path),
                        }
                    )
            return _ok(found)
        except QuestVectorError as exc:
            return _err(exc)

    def sync_ast(self, dir_path: str, jd_text: str, template_id: str) -> dict[str, Any]:
        """Run the Micro-Diff Matching Engine (``qv sync-ast`` equivalent).

        Args:
            dir_path: Absolute path to the workspace directory.
            jd_text: Raw job description text pasted/loaded in the UI.
            template_id: The mission template id to score against.

        Returns:
            A bridge response wrapping the G-Force match result.
        """
        try:
            workspace_dir = Path(dir_path)
            dossier = parse_dossier(workspace_dir)
            job_description = matcher.parse_job_description(jd_text, source="ui-paste")
            template = self._load_template_by_id(workspace_dir, template_id)
            result = matcher.run_match(dossier, job_description, template)
            return _ok(result.to_dict())
        except QuestVectorError as exc:
            return _err(exc)

    def validate_template(self, path: str, fix: bool) -> dict[str, Any]:
        """Validate (and optionally fix) a mission template file.

        Args:
            path: Absolute path to the mission template YAML file.
            fix: Whether to auto-rescale out-of-tolerance weights.

        Returns:
            A bridge response wrapping a
            :class:`~questvector.core.templates.TemplateValidationResult`.
        """
        try:
            result = templates.validate_template_file(Path(path), fix=fix)
            return _ok(result.to_dict())
        except QuestVectorError as exc:
            return _err(exc)

    def export_bundle(
        self,
        dir_path: str,
        bundle_name: str,
        fmt: str,
        jd_text: str | None = None,
        template_id: str | None = None,
        style: str = "report",
        cutoff_years: int | None = None,
    ) -> dict[str, Any]:
        """Export the dossier bundle to PDF/DOCX (``qv export`` equivalent).

        Args:
            dir_path: Absolute path to the workspace directory.
            bundle_name: Output file name, without extension; checked by
                :func:`~questvector.core.exporter.resolve_bundle_path`.
            fmt: ``"pdf"`` or ``"docx"``.
            jd_text: Optional job description text to include a match
                summary for (report style only).
            template_id: Mission template id (required if ``jd_text`` is
                given).
            style: ``"report"`` (match report plus the dossier) or ``"resume"`` (a
                one-column resume; needs ``Contact.md`` and role headings in the
                ``Title - Employer (Mon YYYY - Mon YYYY)`` form). The desktop resume has no
                summary yet (ADR-0032).
            cutoff_years: With the resume style, move roles that ended more than this many
                years ago to an Earlier Career line.

        Returns:
            A bridge response wrapping the written bundle's path (and, for a resume, the
            notes about what was left out, the PDF page count and, for a DOCX, the
            file check's result).
        """
        try:
            if style not in ("report", "resume"):
                raise ExportError(f"Unknown export style: {style!r}")
            if cutoff_years is not None:
                if style != "resume":
                    raise ExportError("The cutoff needs the resume style")
                validate_cutoff_years(cutoff_years)
            workspace_dir = Path(dir_path)
            output_dir = workspace_dir / "bundles"
            output_path = resolve_bundle_path(output_dir, bundle_name, fmt)
            dossier = parse_dossier(workspace_dir, require_roles=style == "resume")
            if style == "resume":
                contact = parse_contact(workspace_dir / CONTACT_FILENAME)
                today = _today()
                build_resume(
                    dossier, contact, narrative=None, cutoff_years=cutoff_years, today=today
                )
                output_dir.mkdir(parents=True, exist_ok=True)
                result = export_resume(
                    dossier,
                    contact,
                    output_path,
                    fmt=fmt,  # type: ignore[arg-type]
                    cutoff_years=cutoff_years,
                    today=today,
                )
                check = (
                    check_docx(output_path, contact=contact, cutoff_years=cutoff_years, today=today)
                    if fmt == "docx"
                    else None
                )
                return _ok(
                    {
                        "output_path": str(output_path),
                        "style": "resume",
                        "notes": list(result.notes),
                        "pdf_pages": result.pdf_pages,
                        "check": check.to_dict() if check else None,
                    }
                )
            match_result = None
            if jd_text and template_id:
                job_description = matcher.parse_job_description(jd_text, source="ui-paste")
                template = self._load_template_by_id(workspace_dir, template_id)
                match_result = matcher.run_match(dossier, job_description, template)

            output_dir.mkdir(parents=True, exist_ok=True)
            _export_bundle(dossier, output_path, fmt=fmt, match_result=match_result)  # type: ignore[arg-type]
            return _ok({"output_path": str(output_path)})
        except QuestVectorError as exc:
            return _err(exc)

    def list_llm_providers(self) -> dict[str, Any]:
        """List supported LLM providers for the vault/narrative-generation UI.

        Lets the front end render a provider picker with the correct
        API-key setup link and note for whichever provider the user
        selects, instead of hardcoding that copy in JavaScript.

        Returns:
            A bridge response wrapping a list of provider descriptors:
            ``id``, ``display_name``, ``is_local``, ``requires_api_key``,
            ``default_model``, ``api_key_setup_url``, and ``setup_note``.
        """
        providers = [
            {
                "id": spec.provider_id,
                "display_name": spec.display_name,
                "is_local": spec.is_local,
                "requires_api_key": spec.requires_api_key,
                "default_model": spec.default_model,
                "api_key_setup_url": spec.api_key_setup_url,
                "setup_note": spec.setup_note,
            }
            for spec in PROVIDERS.values()
        ]
        return _ok({"providers": providers})

    @staticmethod
    def _load_narrative_inputs(dir_path: str, passphrase: str) -> tuple[Dossier, VaultData]:
        """Read the dossier and the vault for a narrative request, sending nothing.

        Both steps of the desktop narrative flow call this, so the second step
        recomputes the request from the files instead of trusting the page.

        Args:
            dir_path: Absolute path to the workspace directory.
            passphrase: The vault passphrase (never persisted).

        Returns:
            The dossier and the vault's contents.

        Raises:
            QuestVectorError: If the dossier or vault can't be read or no provider is stored.
        """
        workspace_dir = Path(dir_path)
        dossier = parse_dossier(workspace_dir)
        vault_data = load_vault(workspace_dir / _VAULT_FILENAME, passphrase)
        if not vault_data.llm_provider:
            raise LLMError("No LLM provider configured yet -- store one in the Vault tab first")
        return dossier, vault_data

    @staticmethod
    def _build_narrative_request(
        vault_data: VaultData, choice: BulletChoice, jd_text: str
    ) -> tuple[NarrativeRequest, NarrativeGenerator]:
        """Build the summary request from the chosen bullets, sending nothing.

        Args:
            vault_data: The vault's contents, with a provider stored.
            choice: The bullets chosen for this posting.
            jd_text: Raw job description text.

        Returns:
            The request and its generator.

        Raises:
            QuestVectorError: If the provider's generator can't be built.
        """
        provider = vault_data.llm_provider or ""
        return prepare_narrative(
            provider,
            api_key=vault_data.api_key_for(provider),
            model=vault_data.llm_model,
            host=vault_data.llm_host,
            timeout=vault_data.llm_timeout,
            dossier_context=choice.context,
            job_description=jd_text,
        )

    def preview_narrative(self, dir_path: str, jd_text: str, passphrase: str) -> dict[str, Any]:
        """Step 1 of Generate Narrative: show what would be sent. Nothing is sent.

        The bullets are chosen here only when that needs no model: a dossier of 20 bullets
        or fewer, any remote provider (word match) and a local list too long for the window.
        When a local model has to choose, this step calls no model and shows the first
        request, the one that will really be sent first; the summary request is built after
        the answer, in :meth:`generate_narrative` (ADR-0038).

        Args:
            dir_path: Absolute path to the workspace directory.
            jd_text: Raw job description text.
            passphrase: The vault passphrase, entered by the user in the UI
                (never persisted).

        Returns:
            A bridge response wrapping the provider, model, destination, the system
            and user prompt exactly as they would be sent, ``remote`` (``True``
            when the window must ask before sending), ``notice`` (a sentence for a
            request that stays on this machine), ``token``, a hash of that exact
            content that :meth:`generate_narrative` must be given back,
            ``bullet_choice`` (which rule chose the bullets, or ``None`` while a local
            model still has to) and ``pending_choice``. The API key is never included.
        """
        try:
            dossier, vault_data = self._load_narrative_inputs(dir_path, passphrase)
            provider = vault_data.llm_provider or ""
            choice = select_without_model(
                dossier, jd_text, provider=provider, host=vault_data.llm_host
            )
            if choice is None:
                return _ok(self._pending_preview(dossier, vault_data, jd_text))
            request, _generator = self._build_narrative_request(vault_data, choice, jd_text)
            return _ok(
                {**request.to_dict(), "bullet_choice": choice.to_dict(), "pending_choice": False}
            )
        except QuestVectorError as exc:
            return _err(exc)

    @staticmethod
    def _pending_preview(dossier: Dossier, vault_data: VaultData, jd_text: str) -> dict[str, Any]:
        """Describe the first request of a local choice. Nothing is sent.

        Args:
            dossier: The parsed dossier.
            vault_data: The vault's contents, with the local Ollama provider stored.
            jd_text: Raw job description text.

        Returns:
            The same fields as a request, with the prompts of the first request (the only
            text that will be sent before the model answers), no token (a local request
            needs none), ``pending_choice`` true and no ``bullet_choice`` yet.

        Raises:
            LLMError: If the Ollama generator can't be built from the stored settings.
        """
        create_narrative_generator(
            "ollama",
            api_key=None,
            model=vault_data.llm_model,
            host=vault_data.llm_host,
            timeout=vault_data.llm_timeout,
        )
        model, destination, system, user = choice_request(
            dossier, jd_text, model=vault_data.llm_model, host=vault_data.llm_host
        )
        return {
            "provider": "ollama",
            "display_name": PROVIDERS["ollama"].display_name,
            "model": model,
            "destination": destination,
            "remote": False,
            "system_prompt": system,
            "user_prompt": user,
            "notice": (
                f"Ollama at {destination} is on this machine: nothing leaves it. Your "
                f"{len(dossier.capabilities)} capability bullets go to it first, to choose "
                "the best 20, then the summary is written from them; together they can take "
                "several minutes on a local model. The summary request is built from "
                "that answer."
            ),
            "token": "",
            "pending_choice": True,
            "bullet_choice": None,
        }

    def generate_narrative(
        self, dir_path: str, jd_text: str, passphrase: str, token: str = ""
    ) -> dict[str, Any]:
        """Step 2 of Generate Narrative: choose the bullets, send the request, check the summary.

        This is an explicit, user-triggered UI action rather than an automatic
        background call. The request is rebuilt from the workspace here, and a
        request that leaves this machine (:func:`questvector.core.llm.is_remote`)
        is sent only if ``token`` equals the hash of what was rebuilt, so the page
        cannot change what is sent, and a dossier, posting, provider or model
        changed since the preview sends nothing. A remote provider's bullets come from word
        match, which gives the same answer both times, so the token still matches. A request
        that stays on this machine (Ollama on a loopback host) needs no token, and is where a
        model chooses the bullets, once, here. See :mod:`questvector.core.llm` and ADR-0034
        and ADR-0038.

        Args:
            dir_path: Absolute path to the workspace directory.
            jd_text: Raw job description text.
            passphrase: The vault passphrase, entered by the user in the UI
                (never persisted).
            token: The ``token`` from :meth:`preview_narrative`.

        Returns:
            A bridge response wrapping the cleaned narrative text (``narrative``), what the
            output check removed (``removed``), the sentences to review (``flags``) and which
            rule chose the bullets (``bullet_choice``). A missing or non-matching token for a
            remote request returns an error and sends nothing.
        """
        try:
            dossier, vault_data = self._load_narrative_inputs(dir_path, passphrase)
            choice = choose_bullets(
                dossier,
                jd_text,
                provider=vault_data.llm_provider or "",
                model=vault_data.llm_model,
                host=vault_data.llm_host,
                timeout=vault_data.llm_timeout,
            )
            request, generator = self._build_narrative_request(vault_data, choice, jd_text)
            if request.remote and not _token_matches(token, request):
                raise LLMError(
                    "Nothing was sent: what would be sent no longer matches what was shown "
                    "(or it was never confirmed). Press Generate Narrative again."
                )
            checked = check_narrative(send_narrative(generator, request), choice.context)
            return _ok(
                {
                    "narrative": checked.text,
                    "removed": list(checked.removed),
                    "flags": [flag.to_dict() for flag in checked.flags],
                    "bullet_choice": choice.to_dict(),
                }
            )
        except QuestVectorError as exc:
            return _err(exc)

    def set_llm_key(
        self,
        dir_path: str,
        passphrase: str,
        provider: str,
        api_key: str = "",
        model: str = "",
        host: str = "",
    ) -> dict[str, Any]:
        """Store an LLM provider selection (and API key, if any) in the vault.

        Args:
            dir_path: Absolute path to the workspace directory.
            passphrase: The vault passphrase (used to derive the
                encryption key — never stored itself).
            provider: Provider id from :data:`questvector.core.llm.PROVIDERS`
                (e.g. ``"anthropic"``, ``"openai"``, ``"gemini"``,
                ``"ollama"``).
            api_key: The provider's API key. Ignored (may be empty) for the
                local ``"ollama"`` provider, which needs none.
            model: Optional model override; empty string means "use the
                provider's default".
            host: Optional server override, used only by ``"ollama"``.

        Returns:
            A bridge response indicating success.

        Raises:
            LLMError: If ``provider`` isn't a known provider id.
        """
        try:
            spec = PROVIDERS.get(provider)
            if spec is None:
                known = ", ".join(sorted(PROVIDERS))
                raise LLMError(f"Unknown LLM provider '{provider}' (known providers: {known})")

            vault_path = Path(dir_path) / _VAULT_FILENAME

            def _set_key(data: VaultData) -> None:
                data.llm_provider = provider
                data.llm_model = model or spec.default_model
                data.llm_host = host or None
                if api_key:
                    data.llm_api_keys[provider] = api_key

            update_vault(vault_path, passphrase, _set_key)
            return _ok({"vault_path": str(vault_path)})
        except QuestVectorError as exc:
            return _err(exc)

    @staticmethod
    def _load_template_by_id(workspace_dir: Path, template_id: str) -> MissionTemplate:
        """Load a mission template by id, searching the workspace's template dirs.

        Args:
            workspace_dir: The workspace directory to search.
            template_id: The template's mission id (filename stem, minus
                any ``.qv-mission`` extension).

        Returns:
            The loaded :class:`~questvector.core.models.MissionTemplate`.

        Raises:
            QuestVectorError: If no matching template file is found.
        """
        match = templates.find_template_file(_template_search_dirs(workspace_dir), template_id)
        if match is not None:
            return templates.load_template(match)
        raise QuestVectorError(f"No mission template found with id '{template_id}'")


def run() -> None:  # pragma: no cover - requires a real display/GUI runtime
    """Launch the QuestVector desktop window.

    Creates a pywebview window hosting ``questvector/desktop/web/index.html``
    with an :class:`Api` instance bridged in as ``window.pywebview.api``.
    Not exercised by the automated test suite, since it requires a real
    display server / native GUI runtime; the bridge logic it depends on
    (:class:`Api`) is fully covered independently.
    """
    import webview  # Imported lazily so headless test/CI environments never
    # need the native GUI runtime installed just to import this module.

    web_dir = Path(__file__).parent / "web"
    api = Api()
    webview.create_window(
        "QuestVector — Tactical Flight Deck",
        url=str(web_dir / "index.html"),
        js_api=api,
        width=1280,
        height=860,
        min_size=(960, 640),
        background_color="#0b0f19",
    )
    webview.start()


if __name__ == "__main__":  # pragma: no cover
    run()
