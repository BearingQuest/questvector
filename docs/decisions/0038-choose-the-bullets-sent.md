# 0038. Choose the bullets sent for a summary: the local model on this machine, word match for any remote provider; Ollama on this machine ignores proxies

- **Status:** Accepted; builds on [ADR-0034](0034-show-and-confirm-what-is-sent.md), [ADR-0036](0036-combined-claim-guard.md) and [ADR-0037](0037-ollama-context-window.md) (none is edited)
- **Date:** 2026-12-27

## Context
The summary was built from the first 20 capability bullets in file order, whatever the posting asked for (backlog item 25, PRD R31). Stage 1 measured three rules on made-up dossiers of 120 bullets, with answer keys written first: the first 20 (the baseline), a word match (B) and a first model request that returns the numbers of the best 20 (C) ([results](../validation/2026-12-bullet-choice.md)). By the rule set in advance C won, with a small lead and the limits recorded there.

Decided by the owner on 26 Dec 2026, and built here:
- C only when the provider is local (`llm.is_remote` is false), with B as the fallback.
- B only, for every remote provider, including Ollama on another machine, so no more than 20 bullets ever leave the owner's Mac.
- The limit stays 20. The chosen bullets are sent in file order, as tested.

Found while building it: Python's `urllib` sends a request for `localhost` through a proxy when one is set (the `http_proxy` variables, or the macOS system settings), and a loopback address is not in its bypass list unless the user put it there (checked here with `http_proxy` set: `proxy_bypass("localhost")` and `proxy_bypass("127.0.0.1")` are both false). A first request that holds every bullet would then leave the machine although `is_remote` says it does not, and the summary request already had the same gap in released versions.

## Decision
1. **Ship what was tested.** The selection code and C's two prompts moved from `scripts/measure_bullet_choice.py` to `questvector/core/bullet_choice.py`, unchanged; the script imports them. `selection_version` is still `bfda9c224bae` and `prompt_version` `3d1aea68323c`, and a test pins both. `markdown_parser.py` and `normalize.py`, which the first hash covers, are not touched.
2. **20 bullets or fewer: nothing to choose.** All of them are sent in file order, with no first request, and the summary prompt is byte for byte what it was.
3. **One function for both front ends.** `choose_bullets` is called by `qv export --narrative` and by the desktop window's `generate_narrative`. Its `BulletChoice.context` is the text that goes into the summary request, into the preview and into `check_narrative`, so the three cannot differ. `select_without_model` is the part that needs no model, used by the window's preview.
4. **The first request.** One request to Ollama sends every numbered bullet and the posting and asks for numbers. It uses the same window (`OLLAMA_NUM_CTX`, 16384) as the summary request, `num_predict` 256 (the test's reply room), `"think": false`, and the same transport and error messages, because both go through one method (`OllamaNarrativeGenerator._post`). The reply is untrusted: only lines of whole numbers are read, only numbers in range count, and it can only pick bullets. No bullet text, posting text or reply goes into a message, an error or a log; the messages are built from fixed wording and counts.
5. **The guard is in the sending code.** `OllamaNarrativeGenerator.ask_on_this_machine`, the only method that sends the full list, raises `LLMError` before building or sending anything if `is_remote("ollama", host)` is true. A caller that forgot to check cannot send the list to a remote host. Providers other than Ollama never reach it (`choose_bullets` uses word match for them).
6. **When the model can't be used.**

   | Situation | How it is told apart | Result |
   |---|---|---|
   | Empty reply, including the reply limit hit with no text | the request succeeds and the text is empty | word match, reason `empty_reply` |
   | No usable numbers | `parse_choice` keeps none | word match, `no_usable_numbers` |
   | Too few numbers (1 to 19) | fewer than 20 kept | the model's numbers kept, topped up by word match, `too_few_numbers` |
   | List too long for the window | the size check before sending (no request), or Ollama's own refusal (`ContextWindowError`) | word match, `too_long_for_window` |
   | Ollama can't be reached, the model isn't downloaded (404), a timeout | `LLMError` from the request | **stop with today's error**; no file is written |
   | Any other server error, a reply that isn't parseable (including bytes that aren't UTF-8) or isn't text | `LLMError` from the request | **stop with today's error** |
   | A connection that fails while the reply is being read (a bare `OSError` such as a reset, or `http.client.HTTPException` such as `IncompleteRead`) | `LLMError` ("The connection to the Ollama server ... was lost while its reply was being read"), for the bullet choice and the summary alike | **stop**: no word-match fallback, no file |

   The last three rows stop because the summary request goes to the same server and would fail the same way, and falling back would mean waiting for a second timeout (the default is 300 seconds). A refusal for length is different: the summary prompt is shorter, so it can still work. `ContextWindowError` is a new subclass of `LLMError`, so existing handlers are unchanged.
7. **The desktop window's two steps.** The preview calls no model. For a remote provider the bullets are chosen by word match, which gives the same answer in both steps, so the preview, the token and what is sent still match exactly (ADR-0034), and a changed dossier or posting changes the prompt and sends nothing. For a local model choosing, the preview does not present a summary prompt that will not be sent: it shows the first request, which is what goes first, says that the choice and then the summary happen when the user presses Generate, and carries no token (a local request needs none). The choice happens once, in `generate_narrative`.
8. **The user is told which rule chose.** The CLI prints it on stderr (before the confirmation question for a remote provider), `qv export --json` has a `bullet_choice` object (`rule`, `total`, `chosen` numbers, `word_match_places`, `reason`, `message`; `null` without `--narrative`) and the window shows the message in a text-only line. It never goes into the exported file. Because the first request can take about a minute, the CLI says so on stderr and the window sets its status ("CHOOSING THE BEST 20 BULLETS (CAN TAKE ABOUT A MINUTE)") before it starts.
9. **Ollama on this machine ignores proxies.** `llm.read_json`, which every Ollama request in the app passes through, sends a request to a loopback host through an opener built with an empty proxy table, so no proxy setting can receive it. Any other host keeps `urlopen` and today's behaviour. `scripts/measure_bullet_choice.py` uses the same function. A test sets the proxy variables to a host that doesn't exist, makes the connection class a recorder, and shows the loopback request is addressed to the loopback host while a request to another host is addressed to the proxy. The macOS system-settings path is Python's documented behaviour; only the environment variables were exercised.
10. **What a remote provider receives.** At most 20 capability bullets, chosen by word match with the posting, shown in the preview and confirmed as before (ADR-0034), and the posting. It never receives the full list, and never Chronology, Impact or `Contact.md`. A dossier of 20 bullets or fewer sends all of them, as before.
11. **Measuring it.** `tests/fixtures/combined_claims` has exactly 20 bullets in each dossier, so its prompts are unchanged and rerunning the ADR-0036 measurement there would test nothing new. `scripts/measure_bullet_choice.py --app-path` runs the full new path (choose, then summarize, with the app's own functions) on the 120-bullet dossiers: 4 runs of each of 8 postings, 32 summaries, saved after every run with the chosen numbers, the rule, the text sent, the summary and the flags, the holdout in its own file with only counts on the terminal. The pass bar is in backlog item 25, written before any run.

## Consequences
- A local export of a long dossier waits for two model requests, and the first holds every bullet (about 2,300 to 2,800 tokens on the test fixtures), so it can take about a minute. A model with a smaller window than 16,384 falls back to word match.
- A remote provider's summary is built from word-matched bullets, which scored lower than C in stage 1 on the holdout (12.5 points) but above the baseline on every posting. This record makes no claim that summaries are better: PRD R31 is Partly built until the 32-summary measurement meets its bar and the comparison test passes again.
- Proxy users: a loopback Ollama no longer goes through the proxy. Anyone who relied on a proxy to reach an Ollama on `localhost` (for example a forwarded port the proxy owns) must use the host's real address. No known use.
- Security: this fixes a gap in released versions, where the summary request to a local Ollama could be handed to a configured proxy. The CHANGELOG says so.
- Tests that fake Ollama patch `urllib.request.OpenerDirector.open`, the one place `urlopen` and the no-proxy opener both end, instead of `urlopen`.
- A lost connection used to escape as a raw `OSError` (the desktop bridge catches only `QuestVectorError`); it is now an `LLMError` for the summary request as well as the choice. A timeout keeps its own message.
- Noticed and not changed: the desktop window sends no `tone_style` where `qv export` does, so the two build slightly different summary prompts.

## Not changed
The summary prompt's wording, remote providers' confirmation (ADR-0034), the combined-claim check (ADR-0036), the context window and its refusal (ADR-0037), the answer keys, and what is exported.
