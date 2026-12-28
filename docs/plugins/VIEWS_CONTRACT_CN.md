# 声明式视图契约（`views` 贡献，v1）

内容包可以用 `views` 贡献把自定义内容、机制输出与选择呈现到宿主固定组件词表与标准表面，**不改前端、不运行包代码**。作者只提交声明式 view-model；服务端按当前查看者裁剪可见性、校验动作并解析文案，V3 通用渲染器负责绘制。

本契约不包含：任意 HTML/CSS/JS、外链/图片、可视化视图编辑器、按规则集分支的专属页面。高级隔离 UI 不在 v1 范围内。

## 1. manifest 声明

在 `content-pack` 的 `declared_contributions` 中加入一条 `kind: "views"`：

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

- 仅 `content-pack` 可声明；`static` 信任档、无执行权限、不触发沙箱确认；`plugin_risk_level` 不变。
- `templates`：非空对象，最多 32 个模板；键匹配 `^[a-z][a-z0-9_-]{1,63}$`。
- `views`：非空数组，最多 64 条绑定。每条字段闭集 `{view_id, surface, target, template, visibility, order}`。
  - `view_id`：`^[a-z][a-z0-9_.-]{1,63}$`，同贡献内唯一。
  - `surface`：8 个标准表面之一（见 §3）。
  - `target.kind`：内置 `CONTENT_KINDS` 之一，或本包 `content` 贡献声明的自定义 kind 的限定名 `pack:<plugin_id>:<kind>`（跨包引用拒绝）。
  - `template`：`templates` 中的键。
  - `visibility`：`owner` / `gm` / `player`，默认 `player`。
  - `order`：整数 `-100..100`，同表面同目标的展示顺序（升序，再按 `view_id`）。
- 未知字段、未知表面/目标 kind、缺失模板、越界一律校验期拒绝（稳定码见 §8）。

## 2. 组件词表（11 个）

节点是对象：`{"component": "<name>", ...}`。通用可选键：`id`（`^[a-zA-Z0-9_-]{1,64}$`）、`visibility`（`owner|gm|player`）。禁止 `class`、`style`、`html`、`href`、`src`、`on*` 等渲染控制键。

| 组件 | 字段（闭集） | 说明 |
|---|---|---|
| `text` | `text`、`variant?`（`body`/`caption`/`label`） | 纯文本；`text` 可为字面量或绑定 |
| `rich_text` | `text` | 受限 Markdown 子集（`**粗体**`、`*斜体*`、`` `行内代码` ``、`- ` 列表）；禁止 `<`/`>`/`{{`/`}}`/`javascript:` |
| `number` | `value`、`label?`、`signed?` | `value` 为整数或绑定 |
| `meter` | `value`、`min?`、`max?`、`label?` | `min < max`；值夹取到范围 |
| `list` | `items`、`ordered?`、`label?` | 项为字符串、绑定或节点；最多 100 项 |
| `table` | `columns`、`rows`、`label?` | 列最多 12、行最多 50；每行长度等于列数 |
| `card` | `children`、`title?`、`badge?`、`footer?` | 容器；`children` 非空节点数组 |
| `badge` | `label`、`tone?`（`neutral`/`info`/`success`/`warning`/`danger`） | 徽章 |
| `button` | `label`、`action`、`disabled?` | 动作绑定见 §5 |
| `select` | `options`、`action`、`label?` | 选项 `{value,label}`，最多 32；`value` 匹配 `^[a-zA-Z0-9_.:-]{1,64}$` |
| `dice_roll` | `label?`、`value?`、`notation?` | `notation` 形如 `1d6`；只展示服务端结果，不在客户端掷骰 |

上限：节点 ≤ 256、嵌套深度 ≤ 8、单文本 ≤ 2000 字符、序列化模板 ≤ 64 KiB。

## 3. 标准表面（8 个）

`character_sheet_block`、`item_card`、`spell_card`、`monster_card`、`action_bar`、`ledger_card`、`choice_dialog`、`compendium_entry`。

投影输出（单表面）：

```json
{
  "surface": "compendium_entry",
  "view_id": "demo.relic_entry",
  "target": { "kind": "pack:demo:relic" },
  "root": { "component": "card", "children": [] },
  "diagnostics": []
}
```

多个表面放在 `surfaces` 数组（按 `order` 升序、`view_id` 字典序）；无匹配视图返回空数组。

## 4. 可见性与数据绑定

- **可见性由服务端裁剪**：节点 `visibility` 默认 `player`；`player` 只看到 `player`，`gm` 看到 `player+gm`，`owner`（工坊预览）看到全部。整体绑定 `visibility: "gm"` 的视图对 `player` 不返回任何内容（记 `view_hidden` 诊断）。
- **绑定**：
  - `{"$t": "<key>"}`：包 `locales/views/<lang>.json` 的文案键。
  - `{"$ref": "<source>.<path>"}`：来源闭集 `record`、`derived`、`state`、`actor`、`i18n`；路径为点分标识符，最多 4 段（`^[a-zA-Z0-9_]+(\.[a-zA-Z0-9_]+){0,3}$`）；`i18n.<key>` 等价 `$t`。
- 解析失败时该字段置空并记 `view_binding_invalid`，不抛错、不泄露其它字段；不支持表达式/函数/模板求值。
- 静态内容库视图中 `record` 来自包内自定义 kind 记录或内容库记录（`lorebook` 对玩家按条目可见性过滤）；`derived`/`state`/`actor` 由游戏内投影提供。

## 5. 动作绑定

`button.action` / `select.action` 闭集两种：

```json
{ "type": "mechanics.action", "action": "module:<plugin_id>:<mechanics_contribution_id>.<name>", "params": {} }
{ "type": "intent", "name": "<intent>", "arguments": {} }
```

- `mechanics.action` 必须指向**本包已声明**的 `mechanics` 贡献（`module:<plugin_id>:<contribution_id>.<name>`），`params`/`arguments` 仅允许 JSON 安全值（整数、字符串、布尔、`null`、数组、对象；禁止浮点）。
- 投影时服务端按当前查看者再鉴权：动作不在当前查看者的合法动作/意图集合内则剔除该按钮或选择并记 `view_action_unauthorized`；无游戏上下文时仅 `owner` 预览保留结构合法的动作。
- 点击提交仍走正式 intent 路由并在服务端再次鉴权；客户端只负责触发。

## 6. 文案（i18n）

视图文案放在包内 `locales/views/<lang>.json`（`<lang>` 如 `en`、`zh-CN`）：

```json
{
  "locale_schema_version": 1,
  "locale": "en",
  "strings": {
    "view.relic.title": "Relic"
  }
}
```

- 顶层闭集 `{locale_schema_version, locale, strings}`；`locale` 必须与文件名一致；键匹配 `^[a-z][a-z0-9_.-]{1,63}$`；值为纯字符串，≤ 300 字符，禁止 `<>{}[]|@$\` 与控制字符及 `javascript:`；单文件最多 500 键、≤ 64 KiB。
- 服务端按 `language` 解析后投影：请求语言 → 基础语言 → `en` → 包 `default_locale` → 键本身（并记 `view_i18n_missing`）。翻译只替换文本，不改结构、动作或可见性。

## 7. 投影 API 与作者工具

- `GET /api/modules/{module_id}/views?surface=&target_kind=&target_id=&language=`：只读投影已安装模组的视图。查看者角色由服务端判定（`owner` 预览 / `gm` / `player`）；`target_id` 缺省时取该 kind 的第一条记录作为预览。
- `GET /api/games/{game_key}/views?surface=&language=`：游戏内只读投影。合并已安装模组的静态 `views` 与 `mechanics` 贡献各 hook 返回的 `view`（默认表面见 `MECHANICS_ABI_CN.md` §6.5）；查看者角色为 `gm` 或 `player`；动作按当前查看者的 `admit_action`、`available_actions` 与 `available_intents` 再鉴权。该接口只读，按钮提交仍走正式 intent 路由。
- 响应：`{"ok": true, "module_id" | "game_key", "viewer_role", "language", "surfaces": [...], "diagnostics": [...]}`；未知模组/游戏 `404`（`ok: false`）。
- 作者工具：`python scripts/content_contract.py describe-views` 输出词表/表面/上限/诊断码；`describe-views --module <dir>` 输出该包声明的视图摘要；`views-conformance [--json]` 运行一致性夹具。

## 8. 诊断码

**manifest / locale（安装闸门 blocker）**：`views_field_unknown`、`views_template_missing`、`views_surface_unknown`、`views_target_kind_unknown`、`views_visibility_invalid`、`views_id_invalid`、`views_id_duplicate`、`views_order_invalid`、`views_limit_exceeded`、`views_locale_invalid`。

**节点模板**：`view_component_unknown`、`view_field_unknown`、`view_node_invalid`、`view_depth_exceeded`、`view_nodes_exceeded`、`view_text_too_long`、`view_text_forbidden`、`view_table_too_large`、`view_list_too_large`、`view_bytes_exceeded`、`view_visibility_invalid`、`view_binding_invalid`、`view_action_invalid`、`view_i18n_invalid`。

**投影 / 渲染**：`view_action_unauthorized`、`view_i18n_missing`、`view_hidden`、`view_target_missing`、`view_template_invalid`、`view_render_fallback`（客户端未知组件回退为文本卡）。

码均为 snake_case；带冒号后缀的部分为具体定位信息（字段名、键、视图 id 等）。
