# Adventure Bundle v1

An Adventure Bundle is an optional, data-only story package. It owns neither rules mechanics nor a Worldbook. When no adventure is selected, advanced play starts as standard free play.

## Layout and identity

```text
templates/adventures/<directory_id>/
├─ manifest.json
├─ adventure.json
├─ content/**/*.json
└─ locales/<locale>/**/*.json
```

The directory name is only a safe local lookup key. Authoritative identity comes from manifest `adventure_id`; the current format is `diceframe:adventure-graph-v1`. Canonical entities use stable `kind:id` references. Locale files may materialize allowlisted display fields only and cannot alter references, gates, encounters, or mechanics.

## Manifest and compatibility

The manifest declares schema, canonical ID, version, format, minimum runtime contract, world policy (`fixed`, `portable`, or `agnostic`), the recommended world required by a fixed package, supported locales, and an optional `context_recipe` (`legacy | structured`, default `legacy`). Only packages explicitly declaring `structured` use the structured main-narrative context recipe; old packages, old saves, Plan v1 and free play stay on `legacy`, and the two recipes never stack. Source-backed packages built by the importer write `structured`. The manifest may also declare optional `shared_dependencies` (`{library_id, version, digest}` entries, no duplicates) for the pack-scoped shared libraries this adventure actually uses. Owning content packs must explicitly declare those libraries in `plugin.json` `shared_libraries` (`{library_id, version, path, digest}`), where `path` stays inside the plugin without traversal or symlinks and `digest` is the canonical sha256 of `library.json` `entities`; directories on disk are never auto-loaded. Package validation is atomic. Invalid entities, references, locale targets, or executable-content keys reject the entire package.

## Persisted binding

Game creation validates format, runtime ID/version, and world policy before saving an immutable `adventure_id / version / format / content_digest / world_id` binding (plus paired optional `source_kind`/`source_id`, and optional `content_closure` when shared dependencies exist). The digest covers the manifest, canonical content, every locale, and relative paths. `content_closure` locks `{digest, adventure_digest, libraries: [{library_id, version, digest}]}`: local `kind:id` refs never fall back to shared libraries, and explicit shared ContentRefs (`source: "shared_library:<library_id>"`) must target a declared dependency with matching digest. Changed, missing or undeclared shared content fails closed with specific closure recovery reasons; legacy packages and saves without shared dependencies omit `content_closure`. Restart preserves the binding, and runtime loading fails closed if content changes or a fixed-world constraint no longer matches.

## Runtime boundary

An Adventure Bundle may provide a story graph and referenced scenes, NPCs, map locations, and encounter catalogs. It cannot execute code, mutate character or combat state directly, or change generic d20 behavior. D&D adapts story gates and encounters at an explicit runtime boundary; authoritative mutations still pass through Intents, EventBatches, and reducers.

Narration receives both the current adventure step and the actually selected Worldbook. Completion removes the story gate and returns to standard free play in the same world. Coach hints are local presentation state: they submit no Intent and never enter the shared timeline.

## Management lifecycle

The runtime catalogue is `data/templates/adventures/`. Bundled packages are synchronized from installation templates at startup and remain read-only; editing starts by copying one to a new canonical identity in the `user:` namespace. Custom packages support advanced JSON editing, ZIP import/export, and deletion, with every write fully revalidated in a staging directory.

As soon as any save references an `adventure_id`, that package becomes read-only. Further authoring should create a copy with a new identity or a new version package rather than mutating bound content in place. This preserves deterministic restart against the save's pinned digest.

## Optional investigation materials and puzzles

Add investigation to the root object in a v2 adventure.json. In this example, the person opening the cabinet receives the arrival stamp. Give players a way to infer the date from another clue or the scene.

```json
{
  "investigation": {
    "catalog": {
      "manifest": {
        "title": "Manifest",
        "visibility": "recipient_only",
        "facets": {
          "stamp": {
            "label": "Arrival stamp",
            "text": "Received one day before shipment."
          }
        }
      }
    },
    "puzzles": [
      {
        "puzzle_id": "archive",
        "kind": "code_lock",
        "title": "Records cabinet",
        "prompt": "Enter the arrival month and day.",
        "solution": "0816",
        "reward": {
          "grant_item_id": "manifest",
          "grant_facet_id": "stamp"
        }
      }
    ],
    "agendas": [
      {
        "npc_id": "clerk",
        "location": "Harbor",
        "start_minute": 480,
        "end_minute": 720,
        "action_label": "Check the manifest"
      }
    ]
  }
}
```

New runs and restarts load the bound package’s catalogue, public puzzles and NPC agendas. Existing saves keep their state. The puzzle prompt and options are visible from the start. Keep secrets out of both. Puzzle rewards cannot be claimed through a narrator reveal. A granted recipient_only item is visible to its recipient. A public item becomes visible to everyone after discovery. The package source itself contains the answers.

Use stable IDs for items and facets. The prerequisite_facets array contains "item_id:facet_id" references. For checked discoveries set requires_check to true and provide the stable required_skill ID. The optional required_difficulty can be regular, hard or extreme. The server requires a uniquely matching finalized check from the acting character this turn. When requires_action and required_action_tag are set, the action target_text must match the tag. Deadlines and agenda times count minutes from midnight on day one.

During play the narrator may use a DISCOVERY tag to propose an exact public excerpt, a catalogue reveal or a public code lock without rewards. Proposals cannot supply check outcomes or overwrite existing puzzles. Newly received key items also create records. Prose alone does not guarantee a card. Private notes stay out of companion prompts.
