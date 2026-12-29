# Plugin Extension Paths

Use this page to decide where a new capability belongs. The full publishing, marketplace, and review contract remains in the [DiceFrame Content plugin development guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/plugin-development.md).

Every plugin starts with `plugin.json`. `schema_version`, `id`, `name`, `version`, and `plugin_type` form its core identity. The host validates the manifest, permissions, and runtime descriptors before application code consumes them. A TypedDict is not runtime validation.

## A. Content Pack

1. Use `plugin_type: "content-pack"`; new packages should prefer `content_schema_version: 2` and typed locales.
2. Declare relative paths for rules, world templates, characters, NPCs, items, spells, classes, or maps under `contributes`.
3. Keep canonical IDs separate from display names. Locales translate display fields and never change identity or mechanics.
4. Declare rule currency through `currency_system` (`schema_version: 2`): `base_unit` is what the canonical integer counts (its rate must be 1), `display_unit` is the default display unit, and unit rates are positive integers. Loading/installing validates through `RuleBundleLoader` -> `validate_currency_system` and fails closed on bad declarations; rules carrying only a `currency` label keep legacy rate=1 semantics and are never reinterpreted by name. See `plugins/examples/starter-content-v2/content/rules/moonlight.json` for an example.
5. Follow `plugins/examples/starter-content-v2/` and test content validation, locale fallback, and duplicate-ID rejection.
6. Cover (optional): declare `cover: "assets/cover.webp"` in the manifest. Only webp/png/jpg under the package's own `assets/` are accepted, up to 512 KB with the short side at least 360px; the validator uses Pillow to check decodability and dimensions. The cover ships inside the package and is served from the local install afterwards, so no third-party URL is involved.
7. The repository (flat) export ships its own `LICENSE` plus a manifest `license` field (CC BY-NC 4.0 by default): the index requires a license file at the repository root, and authors can replace that file to use another license.
8. Content languages (optional but recommended): declare `supported_locales: ["zh-CN", "en"]` with BCP-47 tags to say which languages the worlds, lorebooks and adventures in this package can actually be read in. The store shows a language badge and filters on it; without the field the store shows "not declared" instead of guessing. This is not the same as `default_locale`: `default_locale` is the primary language of the bundled text, `supported_locales` is the set of languages a reader can use. The engine only parses semantics for zh-CN/en/ja/de/ru, but content itself may be written in any language.
9. You can author, validate, playtest, and export `.dfplugin` packages directly in the WebUI under **Content → Creator Studio**; when authoring by hand in a repository, validate and package with:

```bash
python scripts/validate_content_module.py path/to/plugin --json
python scripts/package_plugin.py path/to/plugin
python scripts/validate_content_module.py dist/plugins/plugin-id-1.0.0.dfplugin --json
```

The last command unpacks the built package with the same rules as an install (size, paths, top-level directory matching the plugin ID) and validates it. The report's `package` field gives the sha256, the version, and whether the package has a LICENSE and a README. `--extract-to DIR` copies the module directory out once validation passes.

10. The machine-readable **top-level shape** index lives in `docs/rulesets/dnd2024/content_pack/schema/` (`index.json` plus five `<kind>.schema.json` files). Inspect it offline with `python scripts/content_contract.py describe-schema [kind]`, regenerate it with `describe-schema --write` after changing a descriptor, and run the contract cases with `python scripts/content_contract.py conformance`. It constrains top-level keys, required fields and enums only (`{}` under `properties` means the nested value is unconstrained here); it is not full record validation — nested mechanics are decided by the runtime validators and the conformance fixtures. Monster and npc_statblock `base`/`overrides` variants take a separate minimal-shape branch. Only monster, npc_statblock, item, encounter_profile and event_table are `supported` today; `declared_only` kinds such as spell and class are vocabulary placeholders not yet consumed by the engine, and are a different authority from the existing lore-entry routing.
11. Unified `declared_contributions` (additive): a `content-pack` may declare capability contributions explicitly with a `declared_contributions` array (the key is deliberately different from the legacy `contributes` content-path map; mistyping a near-miss top-level key such as `contributions` / `contribution` / `mechanics` emits a `manifest_key_typo_suspected:<key>` warning without blocking install). Each entry has a `kind` and a unique `contribution_id` (`^[a-z][a-z0-9_-]{1,63}$`, must not start with the reserved `legacy-` prefix). Only `kind: "mechanics"` is open today (author mechanics declaration: `entry`, `sha256`, `api_version: 1`, `hooks` (`derive`/`available_actions`/`resolve`/`on_event`), `capabilities` (`rng`/`state`), `state_schema_version`, optional `limits`) and it requires the effective `mechanics.execute` permission. Packs with an explicit `mechanics` contribution carry the `sandbox` trust tier and a `notify` update policy (never auto-update): once the declaration validates, the server-side WASM sandbox executes it (see item 13), enabling requires explicit confirmation, and the host needs the optional `wasmtime` runtime. `kind: "views"` is supported (declarative view contract, see `VIEWS_CONTRACT_EN.md`): `templates` and `views` bind to the fixed component vocabulary and standard surfaces; `static` trust tier, no execution permission, and package code never runs in the browser. Contribution `owner` values are singular domain nouns (`content_module`, `adventure`, `theme`, `voice`, `tool`, `provider`, `bot`, `channel`, `ruleset_runtime`, `mechanics`, `view`). Legacy `plugin_type` / `contributes` / `content_profile` fields keep working and are listed as implicit contributions (`source: "implicit"`; explicit entries use `source: "explicit"`); reports and plugin details gain additive `contributions` and `trust_tier` fields, and explicit ones appear in plugin detail under `declared_contributions`.
12. Custom content kinds (L2, additive): a `content-pack` may declare `kind: "content"` entries in `declared_contributions` to define its own kind name and top-level record shape (`content_kind`, `record_id_field`, `keys`, `required_keys`, `enums`, `ref_fields`, `directory`; `schema_version` defaults to 1; reserved keys `base`/`overrides`/`kind` cannot be field names). Each `content` contribution owns one pack-relative data directory where every `*.json` file is one JSON object record (id from `record_id_field`); records keep only the declared `keys`, and fields listed in `ref_fields` are validated as ContentRefs referencing built-in `CONTENT_KINDS` or custom kinds declared by **this pack** (unknown kinds from other packs are rejected). This version only validates declarations/records and exposes them read-only (`/api/modules/{id}/resources`); it **executes no mechanics, defines no variants/overrides, merges nothing across packs and renders no custom kind in the frontend**. `python scripts/content_contract.py describe-schema --module <dir> [kind]` prints the pack custom kind top-level shapes. Limits: one record ≤ 256 KiB, one kind ≤ 1000 records, `keys` ≤ 64, at most 32 values per enum (each ≤ 64 chars), `ref_fields` ≤ 8.
13. Sandboxed mechanics contributions (`kind: "mechanics"`, additive): a `content-pack` may declare a `mechanics` contribution in `declared_contributions` so the server-side WASM sandbox executes author mechanics at four hooks (`derive`, `available_actions`, `resolve`, `on_event`). It requires the `mechanics.execute` permission and a `.wasm` entry with a matching `sha256`; its risk level is `sandbox` and its update policy is `notify` (never auto-update). Enabling requires an explicit `"confirm_sandbox": true` (missing confirmation returns `mechanics_enable_confirmation_required`), and a host without the optional `wasmtime` runtime refuses both enabling and execution (`mechanics_host_unavailable`). The guest only sees a hook/viewer-trimmed snapshot plus its own pack state, has no network, file system or clock, and draws randomness solely through `df.rng_i32`, which is recorded for replay. Effects are validated against the owning ruleset enable matrix and applied atomically as one batch (v1 enables seven neutral ops for dnd2024). Read-only hooks only contribute additive `mechanics_derived` / `mechanics_actions` projections and never write saves. See `docs/plugins/MECHANICS_ABI_EN.md` for the contract, `plugins/examples/mechanics-demo/` for a fully synthetic example (WAT source plus `mechanics/build.py` rebuild/digest check), and `tests/test_plugin_mechanics_conformance.py` for conformance coverage.

Adventure content stays a `content-pack`: declare `content_profile: "adventure-module"`, `content_delivery_mode: "catalog"` and `adventure_packages`. Catalog mode rejects `entrypoint`; it registers data for deliberate use rather than starting a program or importing into every game. A legacy pack with no delivery fields retains its existing behavior and, if executable, its process risk. The deep validator checks declared adventures/catalogues and runtime requirements; packaging alone does not prove gameplay compatibility.

This path does not require a `PluginHost` edit.

## B. Tool Plugin

1. Use `plugin_type: "tool"` and a safe `entrypoint` array. The host requires the `tool.execute` permission.
2. Use `src.plugin_sdk.ToolRuntime` and register name, title, description, and an object `input_schema` through `runtime.tool(...)`.
3. A handler receives `arguments` and `context` JSON objects and returns a JSON object. Do not implement a second stdio protocol.
4. Follow `plugins/examples/echo-tool/` and test the initialize descriptor, `tool.call`, and invalid-input rejection.

## C. Provider Capability

1. Use `plugin_type: "provider"`. Declare network needs through the manifest/configuration and the host permission boundary.
2. Use `src.plugin_sdk.ProviderRuntime` and `runtime.capability(kind=..., version=...)`. The current public SDK method alias is `generate`.
3. `kind` is the stable capability namespace. The handler receives `arguments` / `context` and returns a JSON object.
4. Adding a valid capability kind does not modify `PluginHost`; add the SDK/plugin implementation and behavior tests.

## D. Bot Extension

1. Use `plugin_type: "bot-extension"` and `src.plugin_sdk.BridgeExtensionRuntime`.
2. `runtime.extension(...)` can declare `before_message`, `after_result`, and `render` stages plus priority, timeout, platforms, and kinds.
3. A handler returns a JSON object containing `handled`, a replacement `payload`, or `outputs`. Outputs use host-validated text/card/image shapes and remain subject to path, count, and length limits.
4. Follow `plugins/examples/bridge-customizer/` and test stage selection, priority, platform/kind filtering, and output validation.

## E. Ruleset Runtime (external rules engine)

1. Use `plugin_type: "ruleset-runtime"`; the host requires the `ruleset.execute` permission. The process speaks the RuntimeProbe JSON-lines stdio protocol (`protocol_version: 1`) — not the plugin JSON-RPC protocol.
2. The manifest must declare a `ruleset_runtime` block: `runtime_id` (globally unique, must not shadow a builtin runtime), `runtime_version` (positive integer), optional `contract_version` (positive integer, defaults to baseline `1`; a contract version newer than the host supports fails closed at install and registration — the host currently supports up to `1`), `capabilities` (valid `RulesetCapabilities` fields; unknown keys fail closed when the adapter is built), and `timeout_seconds` (0–30).
3. `entrypoint` is the stdio process command. The host's regular start/stop path does not spawn this process — the composition-root registry (`PluginRulesetRuntimeSource`) owns it: enabling registers the runtime and probes it, a failed probe leaves it unregistered, and disable/uninstall revokes the registration and terminates the child.
4. Ship rule templates through `contributes.rules`; each template's `runtime` block binds to `ruleset_runtime.runtime_id`. An insufficient version raises `IncompatibleRulesetRuntimeError` on resolve.
5. The runtime process must stay stateless: every settlement works on the instance state provided by the host, and `apply_event_batch` only appends to the ledger with per-batch dedup. Restart recovery relies on "host-persisted state + receipt idempotency".
6. `gameplay_view` may return `panels`: a list of declarative nodes the host renders directly on the play screen. A plugin **cannot ship frontend components** (`ruleset-runtime` only contributes `rules`), so rules-specific information such as clocks, opportunities and conflict steps has to be expressed here. There are six controls: `group` (optional `label` and `children`), `text`, `value`, `progress` (`value`/`min`/`max`), `list` (`value` is an array), and `button` (`label` + `action` + `arguments`). A button's `action` is submitted as an ordinary intent (`type: action`, with `arguments` merged into the body), so it can only use actions that already exist in the intent vocabulary. The host does not interpret node semantics; malformed nodes are dropped rather than raising.
7. See `tests/test_plugin_ruleset_runtimes.py` (real zip install + real stdio child process + restart recovery loop). Once packaged, self-check the contract behaviour with the standalone conformance runner: `python tools/ruleset_conformance/runner.py --manifest <your plugin.json>` (stdlib-only and does not import host code; the reference minimal runtime lives in `tools/ruleset_conformance/reference_pack/`, and the draft contract is in `docs/rulesets/CONTRACT_LEDGER.md`).

## F. A Genuinely New Plugin Type

First verify that the feature is not merely a new capability of content-pack, tool, provider, bot-extension, or ruleset-runtime. Add a plugin type only when its process mode, lifecycle, or security semantics are genuinely different.

Review each of these owners:

- the support/process/permission/contribution/cleanup descriptor in `src/plugin_host/support.py`;
- the initializer in `src/plugin_host/capabilities.py` for an RPC type;
- permission policy, package/lifecycle cleanup, and public support metadata;
- manifest, security, lifecycle, and SDK/descriptor behavior tests;
- frontend metadata and docs only when the type is user-visible.

## G. Themes

1. Use `plugin_type: "theme"`; it is a static plugin with no entrypoint. `contributes.theme` points at one or more theme JSON files; `contributes.themes` is an equivalent alias.
2. `schema_version: 2` allows `tokens` only (base / dark / light groups of `--df-*` variables) with color, radius, and length validation. Existing themes stay compatible.
3. `schema_version: 3` is the full theme contract: the manifest must declare the `theme.style` permission, and the theme JSON may additionally list `styles` (relative `.css` paths inside the package, at most 8 files, each no larger than 1 MB). Stylesheets are injected only while the user has the theme selected and may override any app surface.
4. Assets referenced by the stylesheet (textures, fonts) must be declared with `contributes.theme_assets` globs such as `theme/*.svg`, and may only be referenced by relative path from the same package. `@import`, external URLs, `data:`, absolute paths, parent traversal and backslash escapes are rejected at install time. Allowed formats are `.css`, `.svg`, common bitmaps, and fonts; each file must stay under 2 MB and each plugin's theme assets under 16 MB total. Only declared assets are served same-origin under `/api/plugins/assets/<plugin_id>/...`; SVGs must pass passive-graphics validation (no scripts, event attributes, external references or active embeds) and are returned with a CSP sandbox.
5. v3 also supports declarative extensions without running theme script: `copy` may only override the decorative overview keys the host opens up (currently `overviewTitle`, `overviewSubtitle`, `archiveStats`) with plain strings of at most 300 characters; interpolation, linked/plural syntax and HTML are rejected. Consent, privacy, security, confirmation, destructive, install and billing keys stay host-owned. `layout` may only declare `hide` and `order` for whitelisted host regions: hero and library carry new-game, join, retry and save management, so they may be reordered but never hidden; guide / featured / stats are hideable and reorderable. Invalid declarations fail closed at install time.
6. A full stylesheet shares the main app origin and is a high-trust capability that can overlay or disguise controls. The host never forwards credentials to undeclared resources; V3 updates use a notify policy instead of automatic updates. Start with `#/overview?df_theme=safe` to boot without plugin themes and recover. The theme capability never includes JavaScript; marketplace distribution still requires artifact-hash review.
7. See `plugins/examples/tactical-hud-theme/` (tactical HUD), `plugins/examples/pixel-quest-theme/` (pixel), `plugins/examples/comic-ink-theme/` (manga panels), and `plugins/examples/synthwave-theme/` (synthwave sunset), all v3 full stylesheet + copy/layout; `plugins/examples/paper-theme/` is the v2 token theme.

## Before Submission

Run the affected plugin pytest suite, `python -m ruff check src/`, `python -m mypy`, and `python scripts/package_plugin.py ...`. Tests should protect descriptors, RPC behavior, permissions, path safety, and compatibility—not helper names or file shape.
