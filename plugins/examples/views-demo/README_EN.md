# Views Demo (synthetic example pack)

A minimal `views` contribution pack (all content is synthetic; no rulebook text):

- `declared_contributions` declares one custom content kind `relic` (a `content` contribution) and one `views` contribution;
- template `relic_entry` (`card` / `text` / `meter` / `rich_text` / `badge`) is bound as `demo.relic_entry` to `compendium_entry`: it renders in the read-only module-detail preview (`game_views` reports `in_game_mounted: false`, because that surface is not yet mounted on in-game pages);
- template `relic_sheet_card` is bound as `demo.relic_sheet` to `character_sheet_block`, which is mounted on the in-game character sidebar (`game_views` reports `in_game_mounted: true`), so it is directly reachable inside a game;
- both templates are pure display cards with no `intent` or `mechanics.action` buttons — in particular they do not declare a dead `inspect` intent that no ruleset intent vocabulary serves;
- text lives in `locales/views/en.json` and `locales/views/zh-CN.json` and is resolved by the server per language.

Validate:

```bash
python scripts/validate_content_module.py plugins/examples/views-demo
python scripts/content_contract.py describe-views --module plugins/examples/views-demo
```

See `docs/plugins/VIEWS_CONTRACT_EN.md` for the contract.
