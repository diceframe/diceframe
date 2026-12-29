# Mechanics Demo (synthetic example pack)

`mechanics-demo` is a fully synthetic `content-pack` example showing the minimal way to ship a sandboxed mechanics contribution for the DiceFrame host ABI v1. Everything runs inside the host's fail-closed sandbox; the pack contains no real rules content.

## Layout

```text
mechanics-demo/
├── plugin.json            # content-pack manifest: explicit mechanics contribution + mechanics.execute permission
├── config.schema.json     # enabled switch (default off)
├── mechanics/
│   ├── demo.wasm          # committed build output (sha256 pinned in plugin.json)
│   ├── src/demo.wat       # readable WAT source
│   └── build.py           # rebuild from WAT with wasmtime and verify the digest
├── README_CN.md
└── README_EN.md
```

## What the four hooks do

| hook | input | result |
|---|---|---|
| `derive` | `{"entity": "<ref>"}` | `{"ok": true, "derived": {"strike_bonus": 2}}` → projected as `module:mechanics-demo:demo-mechanics.strike_bonus = 2` |
| `available_actions` | `{"scope": "actor"}` | offers action `strike` (the `intent_schema` requires a string `target`) → projected as `module:mechanics-demo:demo-mechanics.strike` |
| `resolve` | `{"intent": {"type": "mechanics.action", "action": "module:mechanics-demo:demo-mechanics.strike", "params": {"target": "<target ref>"}}}` | reads `params.target` as the target ref (for example `"enemy:<enemy id>"` in combat), draws one `df.rng_i32(1, 6)` (host records the receipt), returns one `deal_damage` effect (2 points to that target) and one `game` state write `{"strikes": 1}`; target existence and visibility are validated by the host and ruleset runtime |
| `on_event` | `{"event": {"type": "<event>", "payload": {...}}}` | writes `game` state `{"events": 1}` |

`derive` / `available_actions` are read-only projections: they never write saves or action records. `resolve` / `on_event` are write hooks committed atomically through a staged transaction; replaying the same `action_id` returns the recorded result without rerunning the guest.

## Enabling and trust assumptions

1. After installation the plugin is `enabled: false`.
2. Because the pack declares an explicit `mechanics` contribution its risk level is `sandbox` and its update policy is `notify` (never auto-update).
3. Saving `enabled: true` in the plugin config requires explicit confirmation: the server only accepts `"confirm_sandbox": true`, otherwise it returns `mechanics_enable_confirmation_required`.
4. If the optional `wasmtime` runtime is not installed, enabling and execution both fail with `mechanics_host_unavailable`.
5. **Author code only runs server-side in a sandbox**: the guest sees the trimmed snapshot passed by the host (`state.canonical`, `state.pack` and `input`), has no network, file system or clock access, cannot mutate game state directly, and may draw randomness only through `df.rng_i32`, which the host records and meters.

## Rebuild and validate

```bash
# requires the optional wasmtime==51.0.0 dependency
python plugins/examples/mechanics-demo/mechanics/build.py          # verify: WAT compiles to demo.wasm and sha256 matches
python plugins/examples/mechanics-demo/mechanics/build.py --write  # after editing the WAT: rewrite wasm and update plugin.json digest
python scripts/validate_content_module.py plugins/examples/mechanics-demo --json
```

For the complete contract (manifest fields, closed request/response envelopes, state and budget limits, the 18 diagnostic codes, effect targets and the enabled subset) see `docs/plugins/MECHANICS_ABI_EN.md`.
