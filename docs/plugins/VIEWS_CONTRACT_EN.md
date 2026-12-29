# Declarative View Contract (`views` contribution, v1)

A content pack uses a `views` contribution to present custom content, mechanics output and choices on the host's fixed component vocabulary and standard surfaces — **without changing the frontend and without running package code**. Authors submit declarative view-models only; the server trims visibility for the current viewer, checks actions and resolves text, and the V3 generic renderer draws them.

Out of scope for v1: arbitrary HTML/CSS/JS, external links/images, a visual view editor, ruleset-specific pages, and advanced isolated UI.

## 1. Manifest declaration

Add one `kind: "views"` entry to a `content-pack`'s `declared_contributions`:

```json
{
  "kind": "views",
  "contribution_id": "ui",
  "templates": {
    "relic_entry": {
      "component": "card",
      "title": { "$t": "view.relic.title" },
      "children": [
        { "component": "text", "text": { "$ref": "record.name" } },
        { "component": "badge", "label": { "$ref": "record.rarity" } },
        {
          "component": "button",
          "label": { "$t": "view.relic.activate" },
          "action": { "type": "mechanics.action", "action": "module:demo:demo-mechanics.activate" }
        }
      ]
    }
  },
  "views": [
    {
      "view_id": "demo.relic_entry",
      "surface": "compendium_entry",
      "target": { "kind": "pack:demo:relic" },
      "template": "relic_entry",
      "visibility": "player",
      "order": 0
    }
  ]
}
```

- Only `content-pack` may declare it; `static` trust tier, no execution permission, no sandbox confirmation; `plugin_risk_level` is unchanged.
- `templates`: non-empty object, at most 32 templates; keys match `^[a-z][a-z0-9_-]{1,63}$`.
- `views`: non-empty array, at most 64 bindings. Each entry is closed to `{view_id, surface, target, template, visibility, order}`.
  - `view_id`: `^[a-z][a-z0-9_.-]{1,63}$`, unique within the contribution.
  - `surface`: one of the 8 standard surfaces (see §3).
  - `target.kind`: a built-in `CONTENT_KINDS` value, or the qualified name `pack:<plugin_id>:<kind>` of a custom kind declared by this pack's own `content` contribution (cross-pack references are rejected).
  - `template`: a key of `templates`.
  - `visibility`: `owner` / `gm` / `player`, default `player`.
  - `order`: integer `-100..100`, display order for the same surface and target (ascending, then `view_id`).
- Unknown fields, unknown surfaces/target kinds, missing templates and out-of-range values fail validation with stable codes (see §8).

## 2. Component vocabulary (11)

A node is an object `{"component": "<name>", ...}`. Common optional keys: `id` (`^[a-zA-Z0-9_-]{1,64}$`) and `visibility` (`owner|gm|player`). Render-control keys such as `class`, `style`, `html`, `href`, `src` and `on*` are rejected.

| Component | Closed fields | Notes |
|---|---|---|
| `text` | `text`, `variant?` (`body`/`caption`/`label`) | Plain text; `text` is a literal or a binding |
| `rich_text` | `text` | Restricted Markdown subset (`**bold**`, `*italic*`, `` `code` ``, `- ` lists); `<`/`>`/`{{`/`}}`/`javascript:` are rejected |
| `number` | `value`, `label?`, `signed?` | `value` is an integer or a binding |
| `meter` | `value`, `min?`, `max?`, `label?` | `min < max`; value is clamped |
| `list` | `items`, `ordered?`, `label?` | Items are strings, bindings or nodes; at most 100 items |
| `table` | `columns`, `rows`, `label?` | At most 12 columns and 50 rows; each row matches the column count |
| `card` | `children`, `title?`, `badge?`, `footer?` | Container; `children` is a non-empty node array |
| `badge` | `label`, `tone?` (`neutral`/`info`/`success`/`warning`/`danger`) | Badge |
| `button` | `label`, `action`, `disabled?` | Action binding, see §5 |
| `select` | `options`, `action`, `label?` | Options `{value,label}`, at most 32; `value` matches `^[a-zA-Z0-9_.:-]{1,64}$` |
| `dice_roll` | `label?`, `value?`, `notation?` | `notation` like `1d6`; displays server results only, never rolls on the client |

Limits: at most 256 nodes, nesting depth 8, 2000 characters per text value, 64 KiB per serialized template.

Render-time re-checks: `$ref`-resolved text is still clamped to 2000 characters per value and to a 64 KiB per-surface text budget (truncated with `view_text_too_long`); `rich_text` re-checks the forbidden pattern after resolution (cleared with `view_text_forbidden`), and `table` cells obey the same bounds.

## 3. Standard surfaces (8)

`character_sheet_block`, `item_card`, `spell_card`, `monster_card`, `action_bar`, `ledger_card`, `choice_dialog`, `compendium_entry`.

Current availability: `character_sheet_block` (character sidebar), `ledger_card` and `choice_dialog` (inline in the chronicle) and `action_bar` (gameplay drawer) are mounted in game pages; `compendium_entry`, `item_card`, `spell_card` and `monster_card` are currently rendered only in the owner preview on the module page (all eight surface containers exist; page-level hosts for the four card surfaces land later).

The backend does not pretend all eight vocabulary entries are visible in games: each `surfaces[]` row from `/api/games/{game_key}/views` carries `in_game_mounted: bool` (computed from `IN_GAME_MOUNTED_VIEW_SURFACES`), `true` for the first four mounted surfaces and `false` for the four preview-only surfaces (`module_views` surface rows keep their existing fields). Static `views` `target` currently has only `kind`, no record `id`; when `target_id` is not passed, the first record in sorted order is used, so card surfaces must not be treated as bound to a specific equipped item instance.

Projection output (one surface, `game_views` row including `in_game_mounted`):

```json
{
  "surface": "compendium_entry",
  "view_id": "demo.relic_entry",
  "target": { "kind": "pack:demo:relic" },
  "in_game_mounted": false,
  "root": { "component": "card", "children": [] },
  "diagnostics": []
}
```

Multiple surfaces are returned in a `surfaces` array (ordered by `order`, then `view_id`); no matching view yields an empty array.

## 4. Visibility and data binding

- **Visibility is trimmed on the server**: a node's `visibility` defaults to `player`; `player` sees only `player`, `gm` sees `player+gm`, `owner` (workshop preview) sees everything. A whole binding with `visibility: "gm"` returns no content to `player` (diagnostic `view_hidden`).
- **Bindings**:
  - `{"$t": "<key>"}`: a text key from the pack's `locales/views/<lang>.json`.
  - `{"$ref": "<source>.<path>"}`: closed sources `record`, `derived`, `state`, `actor`, `i18n`; dot-separated identifier paths of at most 4 segments, each starting with an alphanumeric so private `_` keys are unreachable (`^[a-zA-Z0-9][a-zA-Z0-9_]*(\.[a-zA-Z0-9][a-zA-Z0-9_]*){0,3}$`); `i18n.<key>` is equivalent to `$t`.
- A failed resolution yields an empty value plus a `view_binding_invalid` diagnostic; it never throws and never leaks other fields. Expressions, function calls and template evaluation are not supported.
- In static content-library views `record` comes from the pack's custom kind records or content-library records (`lorebook` entries are filtered for players by entry visibility; a `player` viewer never receives `adventure`, `world`, `rule` or `npc` builtin records as `$ref` context); `derived`/`state`/`actor` are supplied by in-game projections.

## 5. Action bindings

`button.action` / `select.action` is closed to two shapes:

```json
{ "type": "mechanics.action", "action": "module:<plugin_id>:<mechanics_contribution_id>.<name>", "params": {} }
{ "type": "intent", "name": "<intent>", "arguments": {} }
```

- `mechanics.action` must target a `mechanics` contribution **declared by this pack** (`module:<plugin_id>:<contribution_id>.<name>`); `params`/`arguments` accept JSON-safe values only (integers, strings, booleans, `null`, arrays, objects; no floats).
- Ordinary `intent` `arguments` may not contain reserved envelope keys (`type`, `intent_id`, `action_id`, `expected_version`, `submitted_by`, `preview`, `entropy`, `entropy_source`). Template validation and rendering both reject them, and the client strips them and puts `type` last before submitting, closing intent-type smuggling.
- During projection the server re-authorizes each action for the current viewer: actions outside the viewer's legal action/intent set are removed from buttons/selects with diagnostic `view_action_unauthorized`. Without a game context only the `owner` preview keeps structurally valid actions.
- Clicking submits through the regular intent route, which authorizes again on the server; the client only triggers it.

## 6. Text (i18n)

View text lives in the pack's `locales/views/<lang>.json` (for example `en`, `zh-CN`):

```json
{
  "locale_schema_version": 1,
  "locale": "en",
  "strings": {
    "view.relic.title": "Relic"
  }
}
```

- Closed top-level keys `{locale_schema_version, locale, strings}`; `locale` must match the filename; keys match `^[a-z][a-z0-9_.-]{1,63}$`; values are plain strings of at most 300 characters without `<>{}[]|@$\` or control characters or `javascript:`; at most 500 keys and 64 KiB per file.
- The server resolves text before projection: requested language → base language → `en` → pack `default_locale` → the key itself (with diagnostic `view_i18n_missing`). Translation only replaces text; it never changes structure, actions or visibility.

## 7. Projection API and author tooling

- `GET /api/modules/{module_id}/views?surface=&target_kind=&target_id=&language=`: read-only projection of an installed module's views. The viewer role is derived by the server (a local passwordless host is `owner` preview, an authenticated owner is `owner`, otherwise `gm` / `player`); without `target_id` the first record of the kind is used as a preview.
- `GET /api/games/{game_key}/views?surface=&language=`: read-only in-game projection. It merges static `views` with the mechanics `derive` / `available_actions` / `actions[].view` views (`resolve` / `on_event` views are validated vocabulary reserved for later and are not projected here; the raw `resolve` view is no longer echoed in the submit response either). The viewer role is `gm` or `player`; a non-GM requester must hold a seat (`403 PLAYER_NOT_IN_GAME` otherwise) and a missing session yields `403 auth_required`; share links reach the endpoint through the `seat` allow-list. Static `views` come only from enabled, `status=active` content packs whose `requires` is empty, matches the bound ruleset runtime, or which are the game's bound adventure package. The server snapshots under the instance lock and runs mechanics hook WASM on a worker thread, skipping mechanics hooks for card surfaces (`compendium_entry`/`item_card`/`spell_card`/`monster_card`). Actions are re-authorized per viewer via `admit_action`, `available_actions` and `available_intents`; a GM without a seat proxies the current combat actor. The endpoint is read-only; button submissions still go through the regular intent route.
- Response: `{"ok": true, "module_id" | "game_key", "viewer_role", "language", "surfaces": [...], "diagnostics": [...]}` (each `game_views` surface row additionally includes `in_game_mounted`); an unknown module/game returns `404` (`ok: false`).
- Author tooling: `python scripts/content_contract.py describe-views` prints the vocabulary/surfaces/limits/diagnostic codes; `describe-views --module <dir>` prints the pack's declared view summary; `views-conformance [--json]` runs the conformance fixtures.

## 8. Diagnostic codes

**Manifest / locale (install-gate blockers)**: `views_field_unknown`, `views_template_missing`, `views_surface_unknown`, `views_target_kind_unknown`, `views_visibility_invalid`, `views_id_invalid`, `views_id_duplicate`, `views_order_invalid`, `views_limit_exceeded`, `views_locale_invalid`.

**Node templates**: `view_component_unknown`, `view_field_unknown`, `view_node_invalid`, `view_depth_exceeded`, `view_nodes_exceeded`, `view_text_too_long`, `view_text_forbidden`, `view_table_too_large`, `view_list_too_large`, `view_bytes_exceeded`, `view_visibility_invalid`, `view_binding_invalid`, `view_action_invalid`, `view_i18n_invalid`.

**Projection / render**: `view_action_unauthorized`, `view_i18n_missing`, `view_hidden`, `view_target_missing`, `view_template_invalid`, `view_render_fallback` (client-side fallback to a text card for an unknown component).

Codes are snake_case; a colon suffix carries the specific location (field name, key, view id, and so on).

## 9. Relation to the legacy ruleset declarative panel (transition)

- `frontend-v3/src/features/rulesets/GameplayDeclarativeNode.vue` and `GameplayProjectionPanel.vue` are the legacy 6-control renderer for ruleset `view.ui.surfaces`; `frontend-v3/src/features/views/ViewNode.vue` in this contract is the v1 declarative renderer (11 components, 8 surfaces) and already reads the legacy 6 controls compatibly.
- Both coexist during the transition but **do not evolve in parallel**: the legacy renderer keeps only its 6 controls and gains no new components or surfaces; every new capability (plugin `views`, mechanics views) goes through `features/views/`. The legacy panel in `RulesetPlayDrawer` and the `action_bar` surface added here do not replace each other until the ruleset runtime projects `view.ui` through the `views` contract.
- Convergence path: map `GameplayProjectionPanel` / `RulesetPlayDrawer` nodes to `views` templates (all 6 legacy controls are already readable by `ViewNode`), switch those call sites to `ViewNode`, then delete `GameplayDeclarativeNode.vue`. That migration is out of scope for v1 and will be done separately.
