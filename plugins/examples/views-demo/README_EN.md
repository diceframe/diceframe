# Views Demo (synthetic example pack)

A minimal content pack demonstrating the `views` contribution (all content is synthetic; no rulebook text):

- `declared_contributions` declares one custom content kind `relic` (a `content` contribution) and one `views` contribution;
- the `relic_entry` template uses the `card` / `text` / `meter` / `rich_text` / `button` components;
- `views` binds `demo.relic_entry` to the `compendium_entry` surface for this pack's `pack:views-demo:relic`;
- text lives in `locales/views/en.json` and `locales/views/zh-CN.json` and is resolved by the server per language.

Validate:

```bash
python scripts/validate_content_module.py plugins/examples/views-demo
python scripts/content_contract.py describe-views --module plugins/examples/views-demo
```

See `docs/plugins/VIEWS_CONTRACT_EN.md` for the contract.
