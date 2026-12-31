# AI and interface settings

English | [简体中文](../zh/ai-settings.md)

The default V3 settings sidebar is organized into **Models & AI, General, Network & Security, and System** across **10 flat sections**.
Search sits at the top of the sidebar on desktop and phone, locating matching cards by name or synonym without indexing credentials or prompt text. Editing any section displays a floating save/discard bar, and leaving a dirty section or route prompts for confirmation so edits are never silently lost.
Legacy deep links (such as `?section=voice`, `?section=agent`, `?section=system`, and `?section=honors`) remain mapped to their V3 sections.

Open **System → Settings**, then choose a section in the sidebar:

| Group | Sections and common tasks |
| --- | --- |
| Models & AI | **Model API** (`api`): save providers and credentials (with built-in presets for DeepSeek, OpenAI, Anthropic, SiliconFlow, Zhipu AI, and Ollama). **Model Routing** (`models`): assign providers/models to capabilities, manage local embedding/Kokoro downloads with optional custom mirrors, and expand Advanced generation settings for sampling, context, and reasoning effort. |
| General | **Gameplay & Assistant** (`game`): defaults for new games and DF Agent budgets. **Voice & Narration** (`general`): TTS voices, voice profiles, offline Kokoro, and ASR recording tests. **Appearance & Language** (`appearance`): UI language, light/dark mode, built-in skins, plugin themes, and main/login custom backgrounds. |
| Network & Security | **Network & Mirrors** (`network`): proxy and GitHub/plugin mirror latency checks. **Online & Integrations** (`sharing`): share URL, standalone frontend CORS allowlist, Bot API, and tunnel status. **Security & Privacy** (`security`): access password, HTTPS/TLS, device QR pairing, DiceFrame Hub & privacy, and login history. |
| System | **Honors** (`honors`): community badges. **About & Maintenance** (`about`): version updates, rollback, restart, test timeout, runtime log export/cleanup, **Frontend UI Bundle (Hot Update)**, and the temporary fallback link to the frozen legacy V2 interface (`/legacy/`). |

The interface language stays synchronized with the top-bar language switcher and is stored in the current browser. Sidebar navigation and the active editor scroll independently on desktop and fold cleanly on phones. **System → Dialogue Archive** provides dedicated views for game, dialogue, and processing logs.

## Providers and check planning

Save providers in the shared directory, then assign each capability a provider
reference and model. There are no per-capability inline endpoint/key fallbacks.
Deleting a provider removes its credentials and clears dependent references.

**Model Routing → Dedicated check model** follows the main model when disabled.
When enabled, `check_provider_ref` and `check_model` select a separate client for
check/world-intent planning; dice and settlement remain server-authoritative.
An enabled but unconfigured route cannot silently use old credentials or the main
model. Configure it or disable the dedicated route. Ordinary offline/manual check
resolution does not require an AI model. In a round with a dedicated model, an explicit
empty `checks` array is a valid proposal. If the tool call is missing or its checks
fail validation, the round returns to the action phase for a retry. The shared
model route retains deterministic offline recovery.

## Context and sampling

Expand **Model Routing → Advanced generation settings** for sampling, context,
generation budgets and request timeout. This group follows the model card layout
and starts folded. One save applies the advanced generation fields together,
excluding the independent DF Agent budget. Searching a parameter opens the group
and focuses the field; existing deep links remain supported.

`context_recent_rounds` defaults to `0`, retaining automatic context budgeting.
Values `1`–`100` cap directly supplied recent GM/player log rounds. This does not
delete saved history, disable long-term memory, exceed the context budget or
expand a viewer's visibility. Regeneration applies the same limit to its historical
branch, excluding later rounds.

`llm_generation_options` is an optional object. Missing keys retain feature defaults:

| Key | Range |
| --- | --- |
| `temperature` | 0–2 |
| `top_p` | 0–1 |
| `frequency_penalty` | −2–2 |
| `presence_penalty` | −2–2 |

Overrides apply to the main and fallback model clients, including text and Agent
requests. The independent check client keeps check-specific defaults. Clear an
input to remove its override. Provider/model support varies; explicit unsupported
values produce an error rather than being dropped. Native Anthropic Messages has
no frequency/presence-penalty equivalent in this client. Consult the provider's
current API contract before setting overrides.

Chat parameter compatibility is negotiated only from explicit API errors: a
rejected `max_tokens` can become `max_completion_tokens` without changing its
number, and an unsupported feature-default temperature can be omitted. User
overrides are protected. Existing output-truncation retry policy is separate.

## Reasoning effort

In **Model Routing**, the main model, both fallback models and the dedicated check
model each have a **Reasoning effort** selector. The level is sent with every
request through that model: GM narration, summaries, character generation, DF Agent
and check planning. Choosing another provider, or assigning a different model to
that role from the provider catalog, resets the level to default.

| Level | OpenAI-compatible provider | Anthropic-format provider |
| --- | --- | --- |
| Default (not sent) | Existing behavior: nothing on narration; `reasoning_effort: none` on tool calls; `medium` on Responses requests to official GPT-6.2 | Nothing sent |
| `none`, `minimal` | `reasoning_effort` | Unsupported; saving is rejected |
| `low`, `medium`, `high`, `xhigh`, `max` | `reasoning_effort` (`reasoning.effort` on Responses) | `output_config.effort`; the thinking switch is left alone |
| Custom… | An identifier from your provider's docs, sent as-is in `reasoning_effort` | Sent as-is in `output_config.effort` |

Which levels a model accepts is up to the model. The `none` sent automatically on
tool calls while unset is dropped and retried when a provider explicitly rejects it;
**a level you choose is sent as-is, and a model or provider that does not support it
raises an error instead of silently dropping it**. When the presets do not cover an
identifier your provider documents, choose **Custom…** and enter it (1–64 letters,
digits, dots, hyphens or underscores). It is sent the same way; the provider decides
whether it is valid.

Thinking counts toward the output token limit (`max_tokens` on Anthropic,
`max_completion_tokens` / `max_output_tokens` on OpenAI). Higher levels hit that
limit sooner and trigger truncation retries; raise the output budgets in
**Advanced generation settings** if that happens. The official DeepSeek endpoint
is sent with thinking disabled while unset; an explicit level goes out as
`reasoning_effort` instead (that endpoint accepts `low`, `high` and `max`; other
levels are collapsed or rejected by the provider).

## External AI Access

If your build includes **System → Settings → External AI Access**, you can let another tool inspect or edit selected modules. To have it review a draft, start with read-only access.

1. Create a token for that tool, set an expiry and select only the creator module (`creator`). **An empty module selection allows access to all general domains.**
2. Save the token when issued. Its full value appears only once. Use the setup example for CLI with `SKILL.md`, HTTP/MCP or the local stdio bridge. Keep configurations containing the token out of source control.
3. Grant write access only if the tool needs to edit the draft. Revoke the token in the token list when the task is complete.

## DF Agent budget

**System → Settings → Gameplay & Assistant** contains DF Agent visibility, launcher-position recovery and its independent
per-request output budget (`assistant_agent_max_tokens`, default 8192). This is
not a total task spending limit. Generation tools retain their own output budgets.
Provider context and account limits still apply. Reasoning models share this one
cap between thinking and final text; too small a cap makes every tool round-trip
re-send the whole input after truncation.

## What the model controls

The main model receives game instructions, visible game state, selected reference
material and recent history within the configured budget. The check planner
receives current rules, authoritative character skills and actions. Its output
proposes a check; the server validates the subject and calculates modifiers and
dice. A separate planner model changes that request's provider, not the rules.

Models differ in how often they propose scene and memory changes. Those are
structured proposals parsed by the application, not required prose headings.
Printing `SCENE:` or `MEMORY:` every round does not authorize a change, disclose
hidden material or override an adventure's active scene. Protocol and repair
behavior live in `prompts/check_planner_en.md`, `src/llm/protocol.py` and
`src/commands/protocol_repair.py`; installed code defines supported tags. Keep
campaign instructions in world style settings and use the dedicated check route
to change planner models.

<details>
<summary>Model-specific protocol note: Official OpenAI Responses API (GPT-6.2)</summary>

When using the OpenAI format with the official endpoint `https://api.openai.com/v1` and selecting `gpt-6.2-astra` or `gpt-6.2-sol`:

- Connection tests, streaming narration, and native function calls automatically route through `/v1/responses` (mirrors and other models continue using the standard path).
- Leave `Temperature` empty or set it to `1`; other explicit sampling overrides raise an error.
- DiceFrame supplies the required context on every request and explicitly sets `store: false` so no remote conversation state is retained.

</details>
