# Views Demo（合成示例包）

演示 `views` 贡献的最小内容包（全部为合成内容，不含任何规则书文本）：

- `declared_contributions` 声明一个自定义内容种类 `relic`（`content` 贡献）和一条 `views` 贡献；
- 视图模板 `relic_entry` 使用 `card` / `text` / `meter` / `rich_text` / `button` 组件；
- `views` 把 `demo.relic_entry` 绑定到 `compendium_entry` 表面，目标为本包的 `pack:views-demo:relic`；
- 文案在 `locales/views/en.json` 与 `locales/views/zh-CN.json`，由服务端按语言解析。

校验：

```bash
python scripts/validate_content_module.py plugins/examples/views-demo
python scripts/content_contract.py describe-views --module plugins/examples/views-demo
```

契约说明见 `docs/plugins/VIEWS_CONTRACT_CN.md`。
