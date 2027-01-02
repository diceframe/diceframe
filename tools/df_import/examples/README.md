# df-import canonical original samples

Both samples are copyright-free Plan v2 (`profile: "tactical"`) inputs.  They are
the single source of narrative test data for R2-R5: tests compare them against
`tests/df_import_lighthouse_fixture.py`, build them deterministically and drive
the same `turn_script.json` (no per-consumer fake story data).

## `tavern_short/plan.json`

Minimal authored-only narrative Plan: no PDF, no `source`, no pages, no
evidence, no media, no scenes or encounters.  Exercises the ordinary
`plan-check -> build -> doctor -> package` path and a normal player install /
create-game run.  `source_library` contains three `authored` blocks.

## `lost_lighthouse/`

The canonical 20-30 minute narrative sample: one authored commission / scene /
dialogue layer, a two-page extracted maintenance record (cross-page evidence), a
short adapted harbor notice, resource-level `source_refs` on scenes and NPCs,
condition-gated keeper dialogue, a `see_also` link to the lamp-oil source and
four deterministic endings (confession, physical evidence, quiet restoration,
smuggler deal).  It declares no encounters (`forced_opening: false`,
`smoke_encounters: []`) and emits no lorebook artifacts.

- `plan.json` - normalized Plan v2.
- `source/` - synthetic run-dir materials: `source_index.json`, `pages/` and
  `media/` (three byte-deterministic solid-colour PNGs).
- `turn_script.json` - deterministic turn script (`schema_version: 1`) with
  actions `set_scene_anchor`, `complete_node`, `mark_presented`, `expect_only`
  and expectations such as `active_nodes`, `ending_node_id`, `facts`,
  `pending_reward_total` and scene `projection` checks.

Build artifacts are not checked in: they are regenerated deterministically from
`plan.json` + `source/` by `build` and asserted by the tests in
`tests/test_df_import_lighthouse_contract.py` and
`tests/test_df_import_lighthouse_playthrough.py`.

### Running the CLI on the sample

```bash
RUN=<temp run directory outside the repo>
cp -r tools/df_import/examples/lost_lighthouse/source/. "$RUN"/
cp tools/df_import/examples/lost_lighthouse/plan.json "$RUN"/
python scripts/df_import.py plan-check "$RUN/plan.json"
python scripts/df_import.py build "$RUN/plan.json" --out "$RUN/build/lost-lighthouse"
python scripts/df_import.py doctor "$RUN"
python scripts/df_import.py package "$RUN/build/lost-lighthouse" --out "$RUN/dist"
python scripts/df_import.py report "$RUN"
```

For `tavern_short`, copy `plan.json` into an empty run directory and run the
same commands (`--out "$RUN/build/tavern-short"`); it needs no `source/`.
