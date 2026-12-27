# 0037. Ollama gets an explicit context window, and a prompt that won't fit is refused before it is sent

- **Status:** Accepted; extends [ADR-0012](0012-ollama-thinking-off.md) and [ADR-0005](0005-ollama-over-plain-http.md) (neither is edited)
- **Date:** 2026-12-26

## Context
`OllamaNarrativeGenerator` sent `options: {"num_predict": 600}` and nothing else, so the server's own default window applied. The owner's Ollama reports 4,096 tokens (Ollama's documentation says the default depends on memory: 4k below 24 GiB of VRAM, 32k from 24 to 48 GiB). The owner's longest real posting plus 20 bullets measured 3,074 tokens before the fixed instructions, which add roughly 500, and the reply keeps up to 600 more: about 4,200 tokens, over 4,096. Found while measuring backlog item 25 (the bullet choice test set `num_ctx` on its own requests and ran at 16384, confirmed by `/api/ps`). Backlog item 26 records the finding.

What Ollama does with a prompt longer than the window is not documented, and it differs by version.

**The test, 26 Dec 2026 (run by the owner, on Ollama 0.40.25).** About 9,000 words were sent to `/api/generate` with `num_ctx` 2048. The server returned an error and no text: "the prompt is longer than the context length currently available to the model; shorten the prompt, adjust the context length in settings, or use a model with a longer context length". So this version refuses a prompt that is too long; it does not cut it. The HTTP status was not recorded, and nothing here relies on it. Other versions were not tested and are reported to cut a long prompt silently, so a summary could be written from partial text.

Options considered:
- **A. Do nothing.** On 0.40.25 the server's refusal would at least be an error, but only after the request is made, with no advice, and a different version could cut silently.
- **B. A vault setting for the window.** Another setting and more tests for a choice nobody has needed yet.
- **C. One fixed window, a check before sending, and a clear message for the server's own refusal.** Chosen.
- **D. Also check the server's prompt count after the reply, and the window the model really loaded (`/api/ps`).** Both were built first, to catch a silent cut. The owner's test showed this version refuses instead, so both were dropped (below).

## Decision
1. **One window, no setting.** `OLLAMA_NUM_CTX = 16384` in `questvector/core/llm.py` is sent as `options.num_ctx` on every Ollama request. The bullet choice test ran at that size on the owner's Mac. Backlog item 25's stage 2 sends every bullet and needs the room. Ollama is expected to reload a model when two requests ask for different windows; its own documentation does not say so (only third-party guides do, and it was not verified here). One value for every request avoids the question.
2. **Refuse before sending.** One function, `check_prompt_fits`, estimates the tokens of the exact text sent (`system + "\n\n" + prompt`) and raises an `LLMError` if the estimate plus the reply's room (`OLLAMA_MAX_TOKENS`, 600) is over the window. It runs in `prepare_narrative`, before the preview and any confirmation, so nobody confirms a request that can't be sent, and again in `OllamaNarrativeGenerator.generate`, so no caller can skip it. Nothing is sent. The message gives the rough size and the limit, says to shorten the posting, and says the export works without the AI summary (worded to be right in the CLI and the desktop window). It holds numbers only, never the posting or the dossier text.
3. **The estimate.** Each ASCII digit counts as one token (tokenizers often split numbers digit by digit). Other ASCII counts at 2.5 characters per token, the figure `scripts/measure_bullet_choice.py` uses. Every other character counts as its UTF-8 length in bytes, the most a byte-level tokenizer can need, so accented, non-Latin and emoji text is covered. On the four prompts of the bullet choice test's main fixtures (not the holdout) the estimate was 1.80 to 1.87 times the server's own count, so it was an upper bound there. It is a heuristic, not a proof: text made of long unbroken strings (URLs, base64) can need more tokens than the estimate allows.
4. **Ollama's own refusal is shown clearly.** If the server answers with the error above (as an HTTP error or in the reply body), the user gets "Ollama refused the request: the prompt is longer than the context length available to the model (Ollama said: ...). No summary was made. Shorten the job posting, use a model with a larger context length, or export without the AI summary." This covers a model whose maximum window is smaller than the one asked for. In the CLI it is the usual `[QV] ERROR:` line with no file written; in the desktop window it is the `error` of the bridge response, shown with the status "NARRATIVE FAILED". Other Ollama errors keep their own message.

What a refused request does in both front ends: `qv export --narrative` stops with the error and writes no file, as for any narrative failure; the desktop window shows the error and exports nothing new. An export without a summary (`qv export` without `--narrative`, or the desktop window's other exports) is unchanged.

Not changed: the prompt's wording; what the preview shows and what is sent (ADR-0034; the window is not part of the prompt text or the confirmation token); remote providers; the bullet choice test's selection code, C's prompt and answer keys.

**The live checks of the built change, 26 Dec 2026 (run by the owner, synthetic data, local Ollama).** Both passed:
- A posting too long for the old 4,096-token window but inside the new one was prepared, sent with `num_ctx` 16384 and returned a summary.
- A posting far too long was refused before sending, with the "job posting is too long" message, and no request was made.

The counts, the Ollama version and the model of these two runs were not recorded.

## What was dropped, and why
Two checks were built first and removed after the 26 Dec 2026 test, on the owner's instruction:
- **A check of `prompt_eval_count` after the reply** (raise if the prompt tokens plus the reply's room reach the window). It assumed a too-long prompt is cut to fill the window, so the count would show it. On 0.40.25 the server refuses instead, and the assumption was never confirmed on a version that cuts.
- **A check of the window the model really loaded (`/api/ps`, `context_length`)**, to notice a model with a smaller maximum window. On 0.40.25 that case is the server's own refusal, which item 4 above already shows.

Found on the way and kept: `prompt_eval_count` already includes `prompt_eval_cached_count`. In the saved bullet-choice results a repeated prompt shows 2556 with 0 cached on its first run and 2556 with 2555 cached on its repeat, and the cached count is never above the total. `check_not_cut` in `scripts/measure_bullet_choice.py` added the cached tokens a second time, so it could stop a run that fit; it no longer does. The saved results do not change.

## Consequences
- A posting too long for the window now fails at once, before the preview, with advice, and nothing is sent. The comparison test's five postings fit in the old 4,096-token window, so its result stands, and the combined-claim measurements (ADR-0036) used prompts well inside it (estimated 1,656 to 1,728 tokens plus the reply).
- **What remains.** An older Ollama could still cut a prompt silently if our estimate is too low (the unbroken-string case above) or the model's own window is smaller than the one asked for. Those versions were not tested, and nothing in the app would notice. If the owner meets one, the after-reply count and `/api/ps` checks are the starting point, and they need a version that cuts to be tested on.
- **Memory.** A larger window costs memory for the model's context cache, which grows with the window. The cost was not measured here. On a machine with less memory, Ollama may run the model partly on the CPU (slower), or fail to load it; that failure reaches the user as "Ollama rejected the request (HTTP ...): <Ollama's text>". There is no setting to lower the window. If that becomes a real problem, a vault setting like the timeout is the follow-up, and the check would use that value.
- The refusal limit (about 39,000 ASCII characters of prompt, fewer for digits and non-ASCII text) is well above the owner's longest real posting (3,074 tokens with 20 bullets, before the fixed instructions).
- `OLLAMA_NUM_CTX` and the bullet choice script's `DEFAULT_NUM_CTX` are separate constants with the same value (16384); the script is not changed to import it.
