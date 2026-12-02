# 0034. Show and confirm what is sent to a remote provider

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
Backlog item 1 ("LLM data flow") and PRD R13: before text leaves the machine, the user must see exactly what is sent and to whom, and nothing may be sent without a yes. Until now `qv export --narrative` and the desktop "Generate Narrative" button sent the dossier excerpts and the posting to Anthropic, OpenAI or Gemini with no preview and no question ([ADR-0001](0001-local-only-distribution.md) allows that call only on explicit request, which is not the same as showing what it contains). The system prompt was applied inside each provider's generator, so the full request was never one object that could be shown.

## Decision

### What is shown ("exactly")
- One frozen object, `NarrativeRequest` (`questvector/core/llm.py`): provider, model, destination, the **system prompt** and the **user prompt** as `build_narrative_prompt` and `dossier_context_for_prompt` build them (the first 20 capability bullets, the posting text, the tone line). The preview text, the confirmation token and the text handed to the generator all come from that object, so they cannot drift.
- Destination: the provider's default API host (`ProviderSpec.endpoint`: `api.anthropic.com`, `api.openai.com`, `generativelanguage.googleapis.com`), or the configured Ollama host.
- Never shown or hashed: the API key, the passphrase, Contact.md (it is never in the prompt, R9).
- `send_narrative(generator, request)` is the only way the CLI and the bridge call a generator. It passes `request.user_prompt` and `system_prompt=request.system_prompt`; `generate(prompt)` keeps working without the keyword (the live tests call it directly).

### What counts as remote
One function, `is_remote(provider_id, host)`: Anthropic, OpenAI and Gemini always. Ollama is local only when its host's name is `localhost` (any case, optional trailing dot) or an IP address that `ipaddress` calls loopback (127.0.0.0/8, `::1`, `::ffff:127.x`). Everything else is remote, failing closed: `localhost.example.com`, `localhost-box`, `0.0.0.0`, any other address, a host with no scheme or that doesn't parse, an unknown provider. No DNS lookup is made (it would be a new network call), so a name that resolves to loopback is treated as remote.

### CLI
`qv export --narrative` builds the request (a missing key or SDK fails first), then for a remote request prints the preview and `Send this to <provider> (<model>)? [y/N]` to **stderr** (so `--json` stdout stays JSON). Only `y` or `yes` (any case) sends. Anything else, an empty line or end of input: exit 1, "Nothing was sent", no file written. When stdin is not a terminal it refuses without reading, so it cannot hang. There is **no `--confirm-send` flag** (owner decision, 1 Dec 2026): a flag that skips the question would invite scripts that send without anyone looking; add one only if a real script needs it. Loopback Ollama is not asked about; one stderr line says nothing leaves the machine.

### Desktop
Two bridge calls. `preview_narrative(dir, jd, passphrase)` returns the request and a token and sends nothing. `generate_narrative(dir, jd, passphrase, token="")` rebuilds the request from the workspace files and the vault, and for a remote request sends only when the token equals the SHA-256 of the rebuilt content (`hmac.compare_digest`; a non-string token never matches). A changed dossier, posting, provider, model or host changes the hash, so it sends nothing and returns an error. The bridge keeps no state, so the passphrase is entered for both steps. The window shows the request in a panel with `textContent` only and Send and Cancel buttons; the CSP is unchanged ([ADR-0029](0029-desktop-text-only-csp-bundle-names.md)). A loopback Ollama request shows no panel: it sends directly and the window shows the one-line note. Bridge methods still return `{"ok", "data"|"error"}` and never raise.

## Consequences
- `qv export --narrative` now needs a terminal for a remote provider. A script that pipes the passphrase through stdin stops working; loopback Ollama is unchanged.
- The old three-argument `generate_narrative` call can no longer reach a remote provider; it returns an error.
- **Limits.** The preview is what QuestVector sends, not what the provider stores, logs or trains on. The provider SDKs may honor their own base-URL environment variables, so the destination shown is the default endpoint, not a check of where the SDK connects. A host name that resolves to loopback is treated as remote, and a name that `/etc/hosts` points elsewhere (for example `localhost`) is believed. The token is a content hash, not a secret or a signature: it stops the page changing what is sent after the preview, and it does not authenticate the user (the bundled page is trusted under the CSP). The user can still send something they should not have; the aim is that they see it first.
- Ollama on a LAN or remote host is now confirmed like the cloud providers. The README, PRD overview and [ADR-0005](0005-ollama-over-plain-http.md)'s "never leaves the machine" hold only for a loopback host.
