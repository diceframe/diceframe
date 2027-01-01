# Building DiceFrame plugins

To make an adventure or package existing works in the app, follow the [authoring and packaging tutorial](https://diceframe.com/en/docs/guide#make-your-first-adventure). To work directly with files, [build your first pack](#build-your-first-pack).

For other plugins, jump to [tools](#b-tool-plugin), [providers](#c-provider-capability), [chat extensions](#d-bot-extension), [rules engines](#e-ruleset-runtime-external-rules-engine) or [themes](#g-themes).

Every plugin needs a `plugin.json` file. Give the plugin a stable `id` and a display `name`. Set `version` for the plugin, `schema_version` for the manifest format and `plugin_type` for the way DiceFrame loads it.

## A. Content Pack

A `.dfplugin` is an installable pack. A content pack can list one or more adventures in `adventure_packages` or provide resources such as worlds and lorebooks on their own. Players choose an adventure when starting a game. See the [Content Pack V2 format](https://diceframe.com/en/docs/content-pack-v2) for resource paths and locale overlays.

If you prefer working with files, pick a starting point.

| Goal | Where to start |
|---|---|
| Add a world, character or reference entry | Copy the [starter pack](../../plugins/examples/starter-content-v2/) and list file paths in `contributes` |
| Package a playable adventure | Copy [Lantern Harbor](../../plugins/examples/starter-adventure/README.md) and list adventures in `adventure_packages` |
| Assemble and validate content from a Plan | Use `doctor` and `package` in [`df_content`](../../tools/df_content/skill/SKILL.md) |
| Give a relic a rarity and charges | See `content` in the [relic example](../../plugins/examples/views-demo/plugin.json) |
| Show the relic on a character sheet | See `views` in the same example |
| Spend a charge when a player acts | Check ruleset support before trying the [sandbox example](../../plugins/examples/mechanics-demo/) |
| Keep the original wolf and add a stronger pack leader | [Variants and patches](#variants-and-patches) |

**Publishing to the store?** Check [registry compatibility](https://github.com/diceframe/diceframe-plugins/blob/main/CONTRIBUTING_EN.md#check-compatibility-before-submitting) first. This guide covers the host on `main`. The registry still rejects `variant`, `composition`, `definition_patch` and `requires.rulesets[].maximum_version`.

### Build your first pack

Run these commands from the root of the DiceFrame repository. They check the source directory, build the package and check the archive against the installer’s rules.

```bash
python scripts/validate_content_module.py plugins/examples/starter-content-v2 --json
python scripts/package_plugin.py plugins/examples/starter-content-v2
python scripts/validate_content_module.py dist/plugins/starter-content-v2-0.1.0.dfplugin --json
```

Look for `ok` in the report. If it is `false`, address the entries in `errors` before continuing. For example, the starter pack passes with a warning about missing `supported_locales`. The store cannot display a language badge for that pack.

The last command checks size, paths and whether the top directory matches the plugin ID. The `package` section lists the version, SHA-256 and presence of README and LICENSE files. Append `--extract-to destination` to inspect the extracted files.

For your own pack, replace the directory in the first two commands. Use the actual filename printed by the packaging command in the third.

### Fill in the manifest

Use `"plugin_type": "content-pack"`. For new packs, choose `"content_schema_version": 2`. Paths in `contributes` are relative to the pack root. The starter pack loads worlds with `"world_templates": ["content/worlds/*.json"]`.

- **Languages**. Set `default_locale` to the original language and `supported_locales` to the available translations, including the original. Use BCP-47 tags such as `["zh-CN", "en"]`. Authors can write in any language. Built-in semantic parsing covers Chinese, English, Japanese, German and Russian. Keep IDs and rules unchanged across translations. Test fallback and duplicate IDs.
- **Cover**. Set `"cover": "assets/cover.webp"`. Ship a WebP, PNG or JPG under `assets/`, at most 512 KB and at least 360 pixels on its shorter side. The app reads it locally.
- **License**. Flat (source repository) exports require an explicit `license` (such as `CC-BY-4.0`, `MIT`, or a `LicenseRef-...` identifier); the exporter no longer defaults to CC BY-NC 4.0 and never writes placeholder copyright lines. The value is written verbatim to `plugin.json.license`. Optional `license_text` (verbatim UTF-8, up to 256 KB) is written verbatim to the `LICENSE` file; when omitted, `LICENSE` only records the declared identifier and notes that full terms are not included. Package (non-flat) exports omit the license field by default and write `plugin.json.license` when `license` is supplied.
- **Currency**. Follow the [Moonlight example](../../plugins/examples/starter-content-v2/content/rules/moonlight.json). Use `currency_system` version 2. Store amounts in `base_unit` at rate 1 and display them in `display_unit`. All rates must be positive integers. Legacy rules with only `currency` use rate 1.
- **Adventures**. Set `"content_profile": "adventure-module"` and `"content_delivery_mode": "catalog"`. List adventures in `adventure_packages`. Catalog mode rejects `entrypoint`. Players choose the adventure when starting a game. Older packs without a delivery mode keep their existing behavior, including process checks.

### Find the fields for a monster

To add a monster, look up its fields first. Then validate the whole pack with the commands above.

```bash
python scripts/content_contract.py describe-schema monster
```

Replace `monster` with any of the following types to see its required fields, allowed keys and enum values.

| Content | Type |
|---|---|
| Monsters and NPC stat blocks | `monster`, `npc_statblock` |
| Items and spells | `item`, `spell` |
| Encounter profiles and event tables | `encounter_profile`, `event_table` |
| Classes, subclasses and class features | `class`, `subclass`, `class_feature` |
| Feats, species and backgrounds | `feat`, `species`, `background` |

A `declared_only` type such as `class_extension` reserves a name for future use. Importing an item or spell as a `lore-entry` adds text to the lorebook. Supply a ruleset catalog record for the engine to use it in play.

This command describes the **top-level shape** of a record. An empty `{}` in `properties` leaves nested values to runtime validation. Variants of monsters and NPCs have separate checks for `base` and `overrides`.

Maintainers can find the type index and schema files under [`docs/rulesets/dnd2024/content_pack/schema/`](../rulesets/dnd2024/content_pack/schema/). After changing a descriptor, regenerate the files and check the examples.

```bash
python scripts/content_contract.py describe-schema --write
python scripts/content_contract.py conformance
```

### Declare a capability

Use `contributes` for file paths. Put custom data types, views, mechanics and patches in the `declared_contributions` array.

Each entry needs a `kind` and a `contribution_id` unique within the pack. Use 2–64 characters, starting with a lowercase letter. Subsequent characters can be lowercase letters, digits, underscores or hyphens. The prefix `legacy-` is reserved.

If you see `manifest_key_typo_suspected`, check for a top-level key such as `contributions`, `contribution` or `mechanics`. This warning allows installation to continue.

The report lists detected capabilities in `contributions` and the required trust level in `trust_tier`. A `source` of `explicit` means the entry came from the array. An `implicit` entry comes from existing plugin, path or profile settings.

### Describe a relic · `kind: "content"`

Open the [manifest](../../plugins/examples/views-demo/plugin.json) and [Sun Relic record](../../plugins/examples/views-demo/content/relics/sun_relic.json). The manifest defines a type named `relic`. This shortened record describes a rare relic with two charges left.

```json
{
  "id": "sun_relic",
  "name": "Sun Relic",
  "rarity": "rare",
  "charges": 2
}
```

Change `charges` to 1 to show one remaining charge. A data declaration **executes no mechanics**. Spending a charge automatically requires game logic.

| Manifest field | How the example uses it |
|---|---|
| `content_kind`, `schema_version` | Names the type `relic` and uses format version 1 |
| `directory` | Stores one JSON file per relic under `content/relics` |
| `record_id_field` | Identifies each relic by `id` even when its name changes |
| `keys`, `required_keys` | Keeps declared fields only. Both `id` and `name` are required |
| `enums` | Restricts `rarity` to `common` or `rare` |
| `ref_fields` | Allows references to built-in types or custom types declared in this pack |

Inspect the actual fields with this command.

```bash
python scripts/content_contract.py describe-schema --module plugins/examples/views-demo relic
```

Each record can occupy up to 256 KiB. Each type allows up to 1,000 records, 64 keys and 8 reference fields. Each enum allows 32 values of up to 64 characters each. The names `base`, `overrides` and `kind` are reserved.

### Show the relic on a character sheet · `kind: "views"`

The [same example](../../plugins/examples/views-demo/README_EN.md) shows the relic in two places. The `templates` define the cards. The `views` bindings choose where to display them. Both cards read from `pack:views-demo:relic`.

- `compendium_entry` previews the card on the module detail page.
- `character_sheet_block` shows it on the character sheet during play.

**Does the card appear only in preview?** Check `in_game_mounted` in `game_views`. Only surfaces marked `true` appear during play. These are the character sheet, `action_bar`, `ledger_card` and `choice_dialog`.

Views use [built-in components](VIEWS_CONTRACT_EN.md) and need no execution permission. The browser never runs pack code.

### Let a player take an action · `kind: "mechanics"`

Only `core:dnd2024` currently runs sandbox mechanics in play. Other rulesets may pass file validation but will neither offer these actions nor apply their effects.

1. Follow the [mechanics example](../../plugins/examples/mechanics-demo/). Provide a `.wasm` file, its `entry` path and `sha256` digest. Declare `mechanics.execute`.
2. Enable the pack on a server with `wasmtime` installed. The user must confirm separately. The `notify` policy prompts users about updates.
3. Return available actions from `available_actions`. An action without its own view appears in the `action_bar` unless already displayed. Actions with no required parameters get buttons. An action that requires a target displays only its name until you provide an input view.

The server rechecks every action. `derive` and `available_actions` read data, `resolve` handles actions and `on_event` responds to events. The sandbox sees only a filtered snapshot and its own state, with no file, network or clock access. Random draws use `df.rng_i32` and are recorded. The host applies allowed effects as a batch.

For `mechanics_enable_confirmation_required`, check for `confirm_sandbox: true` in the enable request. For `mechanics_host_unavailable`, check the server’s `wasmtime` installation. See the [sandbox interface](MECHANICS_ABI_EN.md) for details.

### Variants and patches

Suppose you want a wolf with more hit points.

- **Keep the wolf and add a stronger pack leader.** Create a record with `base` pointing to the wolf and list differences in `overrides`. Custom types use `variant` to declare allowed keys and overrides.
- **Change the existing wolf.** Target its record with `definition_patch`. Disabling the patch restores the original definition. The source file stays intact.

The host expands variants first and applies patches in dependency and priority order. For each built-in type, its composition contract defines the permitted fields and operations. Custom types opt in through `composition` with `patch_fields`, `patch_operations` and an optional `target`.

#### What goes in a patch?

Set `target` and `patches` on the `definition_patch` entry. Each patch needs the following fields.

| Field | Purpose |
|---|---|
| `patch_id` | Identifies this patch |
| `target_ref` | Locates the record by `source_kind`, `source_id`, `kind` and `id` |
| `expected` | Checks the target’s `schema_version` or `digest` to avoid editing the wrong version |
| `operations` | Replace with `set`, delete with `unset`, add a unique value with `append_unique` or remove one with `remove_value` |

Only permitted top-level fields can change. Nested objects cannot be merged and required fields cannot be deleted.

#### Why does preview block installation?

1. For cross-pack edits, declare the target and its `minimum_version` in `requires.plugins`. Check that the target is enabled and meets the version requirement.
2. Check `target_ref` if a record is missing. Use `optional: true` only when a missing target is acceptable. Skipped patches appear in `definition_composition.excluded_optional_patches`. Explicit dependencies still have to match.
3. Check for missing `expected` or unsupported fields. Compare `definition_composition` in the preview and CLI report.

#### Why does the game differ from the file?

- **Custom records**. Module details and `/api/modules/{id}/resources` show raw data from one pack. In-game views targeting `pack:<id>:<kind>` can show the result after variants and patches.
- **Monsters**. Encounter pricing, scenes and combat share the updated values. Lookup checks adventure-local records, the owning module, other modules and finally `core:srd`.
- **Items**. To change a built-in item’s name or description, point `ruleset_item_ref` to existing equipment. A reward with the same ID cannot overwrite it by accident. Item patches cannot change armor class or weapon damage.
- **Spells**. Put a `"kind": "spell"` record in a `ruleset_catalogs` directory. Spells cannot use `base` or be declared as a custom type. Use `class:<id>` in `class_refs` and a pack-specific `source_ref`. Replace or remove `effect` as a whole. Removing it disables automatic resolution.

During character creation, spells are looked up in enabled modules by module ID, then in the built-in catalog. In a game the adventure’s module takes priority. Once selected, a third-party spell keeps its origin in `spell_sources`. If you see `spell_source_unavailable`, re-enable the original pack. A spell with the same ID cannot take its place.

If manual file edits break validation, the host logs a warning and falls back to the unpatched catalog. Check the logs and revalidate the edited pack.

### Set version requirements

Use `compatible_rulesets` to help players filter the store. Use `requires.rulesets` when the pack needs a particular runtime.

This `plugin.json` fragment requires exactly runtime version 1 and checks monsters against format version 1. The two versions are independent.

```json
{
  "requires": {
    "rulesets": [
      { "id": "core:dnd2024", "minimum_version": 1, "maximum_version": 1 }
    ]
  },
  "kind_schema_versions": { "monster": 1 }
}
```

- **Runtime version**. Bounds are positive integers and include both endpoints. The minimum defaults to 1. Omit the maximum for an open upper bound. These limits apply only to `requires.rulesets`. Plugin dependencies, adventure `required_runtime` and save bindings have separate rules.
- **Record format**. `kind_schema_versions` accepts up to 32 types with positive integer versions. Omitted entries use the current host format. Built-in types use the first required runtime or the default. Custom types must match their declared `schema_version`.

| Preview message | What to check |
|---|---|
| `ruleset_runtime_missing` | Check installation and minimum runtime version |
| `ruleset_runtime_version_above_maximum` | Test compatibility with the newer runtime before raising the ceiling |
| `kind_schema_version_kind_unknown` or `kind_schema_version_kind_unsupported` | Check spelling and runtime support |
| `kind_schema_version_unsupported` or `kind_schema_version_conflict` | Check the host or custom format version |
| `deprecated_implicit_ruleset_minimum_version` or `deprecated_implicit_content_schema_version` | Installation can continue. Specify the missing version explicitly |

### Why is my save read-only after a pack update?

If you can open the game but cannot advance a turn, check whether a pack used by the save was disabled, removed or updated. **Restore and enable the original version with its original content** to clear this lock automatically.

On the first write, the game records the version and digest of enabled packs relevant to the game's ruleset in `modules["content_pack_lock"]`. It omits this entry when no packs apply.

- Changes to pack versions, catalogs, `content` records, `definition_patch` or `mechanics` declarations can make the save read-only.
- Edits limited to README files, views or translations, host upgrades and enabling unrelated packs do not trigger this lock.

#### Adopt the new content as GM

1. If a write returns HTTP 409 `RUN_READ_ONLY`, inspect `content_pack_lock.diffs`. Use `GET /api/games/{game_key}/content-pack-lock` to review the changes.
2. To adopt the current content for this save, send `POST /api/games/{game_key}/content-pack-lock/restamp` with the header `X-TRPG-Confirm: true`. Set `expected_fingerprint` in the JSON body to the `stamp_fingerprint` returned by the previous request.
3. HTTP 409 `STALE_GUARD` means the record changed. Review the differences again. For HTTP 403, check GM access and the confirmation header.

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
