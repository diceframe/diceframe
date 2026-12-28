# Mechanics Sandbox Host ABI v1 (Author Guide)

A `content-pack` can ship author-written WebAssembly that the server runs in a sandbox at fixed hook points. This document is the contract between the host and a `mechanics` contribution. It is ruleset-neutral: nothing here describes any specific rules book, and every example is synthetic.

> Status: ABI **v1**. The hook set, capabilities, state scopes, import whitelist and diagnostic codes are closed. Adding any of them is a new `api_version`.

## 1. Concepts and principles

- **Contribution**: one capability declaration inside a `.dfplugin`; a `mechanics` contribution is identified by its `contribution_id`.
- **Hook**: a fixed lifecycle point where the host calls the guest (four hooks in v1).
- **Canonical state**: authoritative game state owned by the host; the guest only sees a trimmed read-only snapshot.
- **Pack state**: opaque JSON owned by the guest, partitioned by scope and replaced as a whole value.
- **Effect envelope**: a list of standard effects proposed by the guest and validated/applied atomically by the host.
- **RNG receipt**: the host records every `df.rng_i32` draw (parameters, result, counter) for replay and verification.

The guest never mutates host state directly. Every change goes through the effect envelope and the host's staged transaction. All randomness comes from the host and is metered. The host clamps every resource limit. Anything unknown fails closed.

## 2. Manifest declaration

Declare one entry in the manifest's `declared_contributions` array (the legacy `contributes` map is unrelated):

```json
{
  "schema_version": 1,
  "id": "mechanics-demo",
  "name": "Mechanics Demo",
  "version": "1.0.0",
  "plugin_type": "content-pack",
  "permissions": ["mechanics.execute"],
  "declared_contributions": [
    {
      "kind": "mechanics",
      "contribution_id": "demo-mechanics",
      "entry": "mechanics/demo.wasm",
      "sha256": "sha256:<64 hex>",
      "api_version": 1,
      "hooks": ["derive", "available_actions", "resolve", "on_event"],
      "capabilities": ["rng", "state"],
      "state_schema_version": 1,
      "limits": {"fuel_per_call": 1000000, "timeout_ms": 250}
    }
  ]
}
```

| Field | Rule |
|---|---|
| `kind` | Must be `"mechanics"`. Unknown fields inside the entry are rejected. |
| `contribution_id` | `^[a-z][a-z0-9_-]{1,63}$`; unique inside the package. |
| `entry` | Package-relative `.wasm` path; no absolute paths, `..`, symlinks or case mismatches. Must exist (`mechanics_entry_missing`). |
| `sha256` | `sha256:<64 lowercase hex>`; must match the file bytes; verified again before execution. |
| `api_version` | Integer `1`; any other value fails with `mechanics_unsupported_api_version`. |
| `hooks` | Non-empty array of distinct names from the closed set `derive`, `available_actions`, `resolve`, `on_event`. |
| `capabilities` | Array of distinct names from `rng`, `state`. `rng` is required to import `df.rng_i32`; pack state is injected and persisted only when `state` is declared (otherwise the request's `pack` is always `{}` and a response containing `state` fails with `mechanics_payload_invalid`). |
| `state_schema_version` | Positive integer; an existing save whose stored version differs fails closed with `mechanics_state_version_mismatch`. |
| `limits` | Optional object with `fuel_per_call` in `[10000, 10000000]` and `timeout_ms` in `[10, 250]`. Values may only lower the host defaults. |

The package also needs the effective `mechanics.execute` permission (usually listed in `permissions`). A `content-pack` with an explicit `mechanics` contribution has the `sandbox` risk level and an update policy of `notify` (it is never auto-updated).

## 3. Enabling and trust model

- Structure validation (installation, offline validation, package checks) works **without** the optional `wasmtime` runtime and never executes guest code.
- Enabling a sandbox plugin requires explicit confirmation. Saving `{"enabled": true}` through the plugin config API must include `"confirm_sandbox": true` (literal boolean). Without it the host returns `mechanics_enable_confirmation_required` and changes nothing. The confirmation field is stripped before the config is stored.
- If `wasmtime` is not installed, enabling, starting, restarting and executing fail with `mechanics_host_unavailable`. Disabling needs no confirmation and always works.
- Plugin details expose an additive `risk_level` field (`sandbox` for these packs) so clients can show the confirmation dialog.
- **What the guest can see**: only the trimmed snapshot passed in `state.canonical`, its own `state.pack`, and the hook `input`. No network, file system, clock, environment variables or host functions exist. `df.rng_i32` is the only allowed import.
- **What the guest can do**: return effects and pack-state updates that the host validates against its own state and budgets. A rejection rolls back the whole staged transaction.
- Guest code runs only on the server. It is never shipped to or executed in a browser.

## 4. Data encoding

1. **Canonical JSON**: UTF-8, object keys sorted by Unicode code point, separators `(",", ":")`, `ensure_ascii=false`, no trailing newline, no duplicate keys.
2. **Numbers**: integers only, within `±(2^53 − 1)`. Floating point literals (`1.0`, `1e3`) and `NaN`/`Infinity` are rejected (`mechanics_payload_float_forbidden`).
3. **Strings**: valid UTF-8 without lone surrogates; treated as plain text.
4. **Depth**: at most 64 nesting levels.
5. **Size limits**: module ≤ 4 MiB; request ≤ 256 KiB; response ≤ 1 MiB; linear memory ≤ 16 MiB (256 WASM pages); wasm stack ≤ 512 KiB; at most 1 memory, 4 tables, 10,000 table elements, 1 instance.

## 5. Guest binary and memory contract

- Module type: core WASM module (not a component). WASI, threads, memory64 and relaxed SIMD are disabled; NaN canonicalization is enabled.
- Exports:
  - `memory` (required): linear memory; declare at most 256 pages.
  - `df_alloc(size: i32) -> i32` (required): returns the input buffer address; `0` or out-of-bounds fails with `mechanics_payload_invalid`.
  - `df_dispatch(ptr: i32, len: i32) -> i64` (required): returns `(response_ptr << 32) | response_len`; `0` (empty response) fails with `mechanics_payload_invalid`.
  - `df_free(ptr: i32, len: i32)` (**optional**): when present it must have exactly this signature; after `df_dispatch` returns and the host has read the response bytes, the host calls it with `(req_ptr, req_len)` to free the **host-allocated input buffer for this request**, not the response buffer. A missing `df_free` is valid; a wrong signature fails with `mechanics_guest_error`.
- Call flow: validate the request → `df_alloc` → write canonical request bytes → `df_dispatch` → check response bounds/size → read response bytes → `df_free(req_ptr, req_len)` → validate canonical JSON and the envelope.
- Trap mapping: out of fuel → `mechanics_fuel_exhausted`; epoch interrupt (wall clock) → `mechanics_timeout`; any other trap, missing/incompatible export, invalid module or a guest `{"ok": false}` envelope → `mechanics_guest_error`.

## 6. Request envelope and hooks

Every call receives one closed request object:

```json
{
  "api_version": 1,
  "hook": "resolve",
  "pack": {"id": "mechanics-demo", "contribution": "demo-mechanics", "version": "1.0.0", "digest": "sha256:..."},
  "context": {
    "action_id": "act-0001",
    "actor": {"ref": "player:hero-1"},
    "round": 1,
    "turn_index": 0,
    "locale": "en"
  },
  "state": {"canonical": {}, "pack": {}},
  "input": {}
}
```

Unknown top-level keys or missing keys fail with `mechanics_payload_invalid`. `round` and `turn_index` are integers (0 when not in combat); `locale` only selects text and never changes mechanics.

A response is either `{"ok": true, ...}` or `{"ok": false, "error": {"code": "<author_code>", "message_key": "<pack locale key>"}}` (`code` matches `^[a-z][a-z0-9_]{2,63}$`, `message_key` matches `^[a-z0-9][a-z0-9._:-]{0,127}$`). A guest error envelope surfaces to the host as `mechanics_guest_error` with `guest_code` and `guest_message_key`. Each hook additionally enforces its own closed field set; fields outside it fail with `mechanics_payload_invalid`.

### 6.1 `derive` (read-only)

- Input: `{"entity": "<entity_ref>"}` (the subject reference when omitted).
- Response fields: `ok`, `derived`, optional `view`.
- `derived` maps snake_case names (`^[a-z][a-z0-9_]{1,63}$`) to JSON values. The host exposes them as `<pack_ns>.<name>`. A `derived` value that is not an object, or an invalid key, rejects the contribution for that call.
- Pure projection: results never enter canonical state, never affect checks, and the call writes no state, action record or budget slot. To affect settlement, offer an action and use `resolve`.

### 6.2 `available_actions` (read-only)

- Input: `{"scope": "actor" | "game"}` (default `actor`; any other scope fails with `mechanics_payload_invalid`).
- Response fields: `ok`, `actions`, optional `view`.
- `actions` has at most 32 entries shaped `{"id": "<name>", "intent_schema": {...}, "view": {...}?}`; `id` is snake_case and must be unique inside one response. The host exposes each action as `{"id": "<pack_ns>.<name>", "intent_schema": {...}, "source": "<pack_ns>", "view": ...?}`.
- `intent_schema` is a restricted JSON Schema subset used to validate submitted `params`: `type` (`object`, `array`, `string`, `integer`, `boolean`, `null`), `properties`, `required`, `additionalProperties` (boolean), `enum`, `items`, `minimum`, `maximum`, `minLength`, `maxLength`, `minItems`, `maxItems`. Nesting is supported up to depth 8; `properties` and `required` allow at most 32 entries each, `enum` at most 32 scalar values, and property names at most 64 characters. Unsupported keywords or out-of-bounds shapes are rejected when the action list is validated.

### 6.3 `resolve` (write, idempotent)

- Input: `{"intent": {"type": "mechanics.action", "action": "<pack_ns>.<name>", "params": {...}}}`.
- Response fields: `ok`, `effects` (≤ 64), `state` (≤ 32), optional `view`.
- The host first verifies the action is currently offered by that contribution and validates `params` against its `intent_schema`; unknown actions or mismatched params fail with `mechanics_payload_invalid`.
- Execution is idempotent on `action_id` and commits atomically; see §11.

### 6.4 `on_event` (write, no cascade)

- Input: `{"event": {"type": "<event>", "payload": {...}}}`.
- Response fields: `ok`, `effects`, `state`, optional `view`.
- Event types in v1: `turn_started`, `turn_ended`, `damage_applied`, `condition_applied`, `entity_zero_hp`, `rest_completed`.
- The host currently dispatches four of them after an authoritative settlement commits; payload shapes are listed below (entity references keep their original kind prefix -- `player:` / `companion:` / `summon:` / `enemy:` / `npc:` -- and can be used directly as an effect `target`):
  - `turn_started`: `{"actor": "<entity_ref>", "round": <int>, "turn_index": <int>}`; combat start also dispatches the first round's `turn_started` for the first actor in `combat.started`;
  - `turn_ended`: `{"actor": "<entity_ref>"}`;
  - `damage_applied`: `{"target": "<entity_ref>", "amount": <int>, "damage_type": "<str>"?}` (`amount` is the damage after resistance);
  - `condition_applied`: `{"target": "<entity_ref>", "condition": "<id>", "duration": "<str>"?, "rounds": <int>?}`.
- Each callback's `context.round` / `context.turn_index` come from that event's turn slot (an in-batch `combat.started` / `turn.advanced` advances later events; a finished combat keeps its final round numbering).
- `on_event` is a game-level deterministic hook: the guest always receives a non-GM view, and the event subject never depends on who triggered the settlement (an unresolvable event actor falls back deterministically to the first player sorted by uid).
- `entity_zero_hp` and `rest_completed` are reserved event types and are not dispatched by the current host: the former has no stable signal decoupled from the reducer zero-HP path yet, and the latter is settled directly by the rest service rather than an event-batch settlement.
- Each event is dispatched at most once per contributing pack, in `(plugin_id, contribution_id)` order. The derived `action_id` is `on_event:<event_id>:<plugin_id>:<contribution_id>`.
- **No cascade**: an event whose payload has `"source": "mechanics"` is ignored by the hook, so effects created by mechanics never re-enter `on_event`.
- Each contribution commits in its own transaction; one failure is isolated and does not block other contributions or the original settlement.

### 6.5 `view` presentation constraints (v1 vocabulary)

All four hooks may return an optional `view`. A `view` must be a declarative view node tree (the root node carries `component`; fields and limits are defined by the 11-component vocabulary in `VIEWS_CONTRACT_EN.md`) and may carry a top-level `"surface"` naming a standard surface. When `surface` is omitted the hook's default applies:

| hook | default surface | projected this phase |
|---|---|---|
| `derive` | `character_sheet_block` | into `GET /api/games/{game_key}/views` |
| `available_actions` (hook-level `view` and `actions[].view`) | `action_bar` | into `GET /api/games/{game_key}/views` |
| `resolve` | `ledger_card` (reserved) | not in `/views`; `mechanics.view` in the submit response is always `null` (the raw view is stripped at the boundary) |
| `on_event` | `ledger_card` (reserved) | not in `/views` (dispatch results are server-side diagnostics only) |

- An invalid `view` (unknown component, out-of-range value, unknown field, invalid action binding, unknown `surface`) is dropped with a `view_template_invalid` diagnostic and **never affects the settlement result or other contributions**; it never fails the hook call itself. `resolve` / `on_event` views are reserved for later vocabulary validation only: raw guest structures without viewer visibility trimming and action re-authorization are never returned to the client.
- Inside a view, `$ref` may use `derived.<key>` for **this contribution's** `derive` output keys (the bare key after stripping the `<pack_ns>.` prefix, e.g. `{"$ref": "derived.bonus"}`); `record` is not available in in-game mechanics views (static content-library views are described in `VIEWS_CONTRACT_EN.md`).
- Buttons/selects may only bind this contribution's `mechanics.action` (`module:<plugin_id>:<contribution_id>.<name>`) or an ordinary intent offered by the current ruleset; during projection the host re-authorizes for the current viewer (`admit_action` plus `available_actions` / `available_intents`) and drops unauthorized actions with `view_action_unauthorized`.
- Text keys live in the pack's `locales/views/<lang>.json` and are resolved server-side for the requested language; a missing key falls back to the key itself with `view_i18n_missing`.
- A node's `visibility` defaults to `player`; a `gm` viewer sees `player` and `gm` nodes, a `player` only `player` nodes (trimmed on the server; the response never contains invisible nodes).

## 7. State

### 7.1 Canonical snapshot (`state.canonical`)

The snapshot is trimmed by hook and by the caller's visibility:

| Hook | Snapshot parts |
|---|---|
| `derive` | `subject` |
| `available_actions`, `on_event` | `game`, `subject` |
| `resolve` | `game`, `subject`, `targets` (declared target refs, deduplicated, order preserved) |

`subject` and each target are `{"ref": "<entity_ref>", "entity": {...}}`. A GM viewer (or the subject itself) receives the full entity; other viewers only receive `{"ref", "name"}` for targets. `game` contains `rule_id`, `state`, `world_id` and, when in combat, `round` and `turn`. Snapshots never include module slots, dialogue logs or wall-clock values.

Entity references use `<kind>:<id>` with kind in the closed set `player`, `npc`, `actor`, `companion`, `summon`, `enemy`, `monster`. The generic layer resolves `players` / `npcs` by default; ruleset bindings may expose an `entity_resolver` port to project combat entities into the same snapshot shape (`name`, `health`, `conditions`).

### 7.2 Pack state (`state.pack`)

- Stored in the save's module slot `modules["mechanics"][plugin_id][contribution_id]` with `schema_version: 1`, `state_schema_version`, a `digest` and `scopes`. No top-level save schema change is needed; older saves without the slot read as empty state (the slot stays lazy and is never materialized just because a game is created).
- Two reserved keys live at the root of `modules["mechanics"]`: `__round_budget__` (cross-contribution round metering) and the transient `__round_before__` (round-start before-image, moved onto the log entry as `mechanics_state` on commit). `INSTANCE_RESET` drops the whole slot; `ROUND_ABORT` / `ROUND_REWIND_RESTORE` restore the round-start state so resets/rollbacks leave no ghost state or replays.
- Scopes in v1: `game` and `actor:<canonical_id>`.
- Response `state` is an array of `{"scope": "<scope>", "value": <json>}`; each entry **replaces** that scope's whole value. `"value": null` clears the scope. A scope may appear at most once per response.
- Caps: ≤ 64 KiB canonical JSON per scope, ≤ 256 KiB per contribution per game. Exceeding them raises `mechanics_state_too_large`.
- The host recomputes the digest from the scopes; a mismatched/corrupt slot fails closed. `state_schema_version` mismatch with the manifest raises `mechanics_state_version_mismatch` — v1 has no migration hook, so keep the version stable for existing saves.
- Read-only hooks never write pack state.

## 8. Effect envelope

Effects are validated against the owning ruleset's enabled matrix before anything is applied; the whole batch is rejected if any entry fails (`mechanics_effect_rejected`) and a disabled or unknown op raises `mechanics_effect_unsupported`. Each effect has `op`, `target` (ContentRef syntax: bare `kind:id` or `{"source", "kind", "id"}`) and op-specific fields; unknown fields are rejected.

The 17-name effect vocabulary is ruleset-neutral. For `core:dnd2024` the enabled subset in v1 is:

| `op` | Fields | Semantics |
|---|---|---|
| `deal_damage` | `amount` (1..1000000), optional `damage_type` (snake_case) | When `damage_type` is given and the target is an enemy record carrying defense lists, the amount is adjusted by immunity → resistance (half, rounded down) → vulnerability (double); then `temp_hp` absorbs first, HP floors at 0, and reaching 0 adds `unconscious` (players/companions) or `defeated` (other actors). |
| `heal` | `amount` (1..1000000) | HP capped at `max_hp`; healing from 0 clears `unconscious`/`stable` and resets death saves. |
| `apply_condition` | `condition` (known dnd2024 condition), optional `duration_rounds` (1..1000) | Writes the condition entry (`turns_remaining` set from `duration_rounds`). |
| `remove_condition` | `condition` | Removes the condition entry. |
| `add_resource` | `resource`, `amount` (1..1000000) | Adds to a class/species pool, clamped to `maximum`. |
| `consume_resource` | `resource`, `amount` | Subtracts from a class/species pool, clamped at 0. |
| `restore_resource` | `resource`, `amount` (shape-checked) | Restores the pool to `maximum`. |

The five ruleset-bound ops (`force_save`, `make_attack`, `set_concentration`, `grant_action`, `grant_reaction`) are not enabled in v1. The remaining neutral ops (`grant_proficiency`, `grant_language`, `grant_item`, `modify_ability`, `modify_derived_stat`) are not enabled either. Targets must resolve to a writable actor (`player`, `companion`, `summon`, `npc`, `monster`, `enemy`); for a non-GM request the target must also be visible to the acting actor (party-side actors, or enemies in an active combat); unknown targets, invisible targets or unknown resource pools reject the whole batch. Condition metadata records `source: "mechanics"`; effect provenance is kept in the persisted action record. The applier currently writes dnd2024's authoritative canonical containers (HP/conditions/resource pools) directly and does **not** run the full combat reducer pipeline (concentration checks, death saves, massive damage, species survival traits, the combat event ledger are not triggered yet) — a known L3 gap, never silently faked.

## 9. RNG

- Only import allowed: `(import "df" "rng_i32" (func (param i32 i32) (result i32)))`, and only when `rng` is in `capabilities`. Any other import fails at link time with `mechanics_import_forbidden`.
- Arguments: `stream` in `[1, 16]`, `sides` in `[2, 1000]`; result in `[1, sides]`. Invalid arguments fail with `mechanics_guest_error`. At most 1024 draws per call.
- Each draw is recorded as `{"stream", "sides", "value", "counter"}` (counter is the per-call sequence). Receipts are persisted with the action record.
- Seeds: write hooks derive values from the game's run seed (`dice.seed`, created/persisted on first use); read-only hooks never write state and derive from the existing seed, else the game config's seed code, else the run id. The supplier is HMAC-SHA256 with rejection sampling, so the same seed, scope and parameters yield the same values across processes.
- Replay never re-draws: a replayed action returns the recorded values; if the guest asks for different parameters or counts than the receipts, the call fails with `mechanics_rng_mismatch`.

## 10. Budgets and limits

- **Per call** (host constants, manifest may lower): default `fuel_per_call = 10,000,000`, `timeout_ms = 250`. Fuel is consumed by execution; wall-clock time is enforced by epoch interruption.
- **Aggregate** (enforced by the host, tuned by the scene benchmark):

| Level | Max budgeted calls | Max fuel | Max wall time |
|---|---|---|---|
| one action (`resolve` / `on_event`) | 8 | 10,000,000 | 500 ms |
| one round (reset when the round number changes) | 64 | 40,000,000 | 4000 ms |

- Round counters are aggregated across contributions (`modules["mechanics"]["__round_budget__"]`); per-action counters are kept per contribution + `action_id`. A pre-check runs before the guest starts: an exhausted budget rejects without starting WASM and the call's fuel/wall-clock limits are clamped to the remaining allowance. Exceeding calls or fuel maps to `mechanics_fuel_exhausted`; exceeding wall time maps to `mechanics_timeout`.
- Failed calls roll back game state but the host still charges the consumed fuel/wall time to the round budget (budget counters only; no pack state or action record), closing the "burn the full fuel then return an invalid effect" bypass.
- Read-only hooks (`derive`, `available_actions`) are bounded by the per-call limits but write no budget counters and no action records.

## 11. Idempotency, replay and transactions

- `action_id` matches `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$` and is required for `resolve` and `on_event` (derived for events as above).
- The request digest covers hook, plugin/contribution ids, actor ref, action id, round, turn index and the `input` payload — not mutable game state. Reusing the same `action_id` with a different request fails with `mechanics_payload_invalid`.
- A repeating request with the same digest returns the recorded `response`, `effects`, `rng_receipts` and `state_digest` without running the guest again. Confirmed results are stored in the slot under `actions` (up to 256 records and ≤ 4 MiB of canonical JSON in total; FIFO evicts the oldest beyond the cap, and a single oversized record raises `mechanics_payload_too_large`).
- Every write hook runs inside a staged transaction: guest call → envelope/effect/state validation → aggregate budget check → effects applied to the staged copy, pack state/record/budget written → fenced publish. Any failure rolls back the whole call; the live instance and the save keep their previous state.

## 12. Diagnostic codes

All 18 runtime codes (closed set):

| Code | Trigger |
|---|---|
| `mechanics_unsupported_api_version` | `api_version != 1` |
| `mechanics_unknown_hook` | Hook name outside the closed set or duplicated |
| `mechanics_unknown_capability` | Capability outside `{rng, state}` |
| `mechanics_entry_missing` | Entry missing, escaping the package or not `.wasm` |
| `mechanics_digest_mismatch` | Guest bytes do not match `sha256` |
| `mechanics_host_unavailable` | Optional `wasmtime` runtime not installed |
| `mechanics_import_forbidden` | Link-time import outside the whitelist |
| `mechanics_payload_invalid` | Invalid canonical JSON, envelope, hook fields or request conflict |
| `mechanics_payload_too_large` | Input, output, module or memory exceeds limits |
| `mechanics_payload_float_forbidden` | Floating-point literal in payload |
| `mechanics_fuel_exhausted` | Per-call or aggregate fuel/call ceiling exceeded |
| `mechanics_timeout` | Per-call or aggregate wall-clock ceiling exceeded |
| `mechanics_guest_error` | Trap, invalid module/exports or guest error envelope |
| `mechanics_rng_mismatch` | Replay parameters/counts differ from recorded receipts |
| `mechanics_effect_unsupported` | Effect op outside the enabled subset |
| `mechanics_effect_rejected` | Effect fields, target or invariant rejected |
| `mechanics_state_too_large` | Pack state exceeds 64 KiB/scope or 256 KiB/contribution |
| `mechanics_state_version_mismatch` | Stored state version differs from the manifest |

The two enable-gate codes (`mechanics_enable_confirmation_required`, `mechanics_host_unavailable`) belong to the plugin configuration flow, not to this runtime table.

## 13. How the host surfaces results

- Gameplay and action-list responses gain two additive fields (legacy fields are unchanged): `mechanics_derived` (map of `<pack_ns>.<key>` to values) and `mechanics_actions` (list of action entries as in §6.2).
- A player submits a mechanics action as a normal intent body: `{"type": "mechanics.action", "action": "<pack_ns>.<name>", "action_id": "...", "params": {...}}`. It goes through the same authoritative write path and response envelope as other intents; the result carries `action_id` and a `mechanics` object with `pack_ns`, `state_digest`, `effects`, `view` and `replayed`; `view` is currently always `null` — raw guest views lack viewer visibility trimming and action re-authorization, so only validated declarative views projected by `GET /api/games/{game_key}/views` reach clients.
- Diagnostics are logged server-side as structured records (`code`, `hook`, `plugin_id`, `contribution_id`, `action_id`, `detail`). Failures never alter the legacy settlement result; each contribution is isolated.
- In-game declarative view projection: `GET /api/games/{game_key}/views?surface=&language=` returns the current viewer's `surfaces` (static `views` contributions of active enabled modules that apply to the bound ruleset/adventure plus the mechanics `derive` / `available_actions` / `actions[].view` output from §6.5; `resolve` / `on_event` views stay reserved, ordered by surface and `view_id`) and `diagnostics`; each surface carries `surface`, `view_id`, `target`, `root` and `diagnostics`. The endpoint is read-only and never writes state; button submissions still go through the regular intent route and are authorized again.

## 14. Example package and tooling

`plugins/examples/mechanics-demo/` is a fully synthetic example covering all four hooks: `derive` returns one key, `available_actions` offers one action, `resolve` draws RNG and returns one effect plus one state write, `on_event` writes state. It contains `plugin.json`, `config.schema.json`, `mechanics/demo.wasm`, `mechanics/src/demo.wat`, `mechanics/build.py` and bilingual READMEs.

```bash
python scripts/validate_content_module.py plugins/examples/mechanics-demo --json
python plugins/examples/mechanics-demo/mechanics/build.py          # rebuild check (needs wasmtime)
python scripts/bench_mechanics_scene.py                            # informational scene benchmark (needs wasmtime)
```

The benchmark runs three synthetic scenes (a 3-round, 4-player combat; a 4-character creation preview; a single turn) over the example pack and reports hook calls, fuel and wall time, which back the aggregate defaults in §10.

## 15. Not in v1

- No `migrate` hook, state migration, extra hooks, extra capabilities, extra scopes or extra imports.
- No presentation rendering contract: `view` values are additive data for a future declarative presentation layer. No package code runs in the browser.
- No marketplace signing/review workflow, no cross-pack mechanics calls, no per-item or per-scene state scopes.
