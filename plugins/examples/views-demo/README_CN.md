# Views Demo（合成示例包）

演示 `views` 贡献的合成内容包（全部为合成内容，不含任何规则书文本）：

- `declared_contributions` 声明一个自定义内容种类 `relic`（`content` 贡献）和一条 `views` 贡献；
- 视图模板 `relic_entry`（`card` / `text` / `meter` / `rich_text` / `badge`）绑定到 `demo.relic_entry` → `compendium_entry` 表面：用于模组详情页只读预览（该表面目前**未**挂载到对局页面，因此 `game_views` 响应中 `in_game_mounted` 为 `false`）；
- 视图模板 `relic_sheet_card` 绑定到 `demo.relic_sheet` → `character_sheet_block` 表面：已挂载到对局侧边角色栏（`game_views` 响应中 `in_game_mounted` 为 `true`），在对局内直接可见；
- 示例模板均为纯展示卡片，不声明 `intent` / `mechanics.action` 按钮——尤其是没有伪造 `inspect` 这类不在规则集 intent 词表中的无效动作；
- 文案在 `locales/views/en.json` 与 `locales/views/zh-CN.json`，由服务端按语言解析。

校验：

```bash
python scripts/validate_content_module.py plugins/examples/views-demo
python scripts/content_contract.py describe-views --module plugins/examples/views-demo
```

契约说明见 `docs/plugins/VIEWS_CONTRACT_CN.md`。
