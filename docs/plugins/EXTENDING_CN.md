# DiceFrame 插件开发指南

想在界面里做一场冒险或打包已有作品？从[创作与打包教程](https://diceframe.com/docs/guide#做你的第一场冒险)开始。手写文件可以从[第一个内容包](#跑通第一个包)开始。

其他插件可以直接跳到[工具](#b-工具插件)、[外部服务](#c-接入外部服务)、[群聊机器人](#d-扩展群聊机器人)、[规则运行时](#e-外部规则运行时)或[主题](#g-制作主题)。

每个插件都需要一份 `plugin.json`。用 `id` 标识插件，用 `name` 显示名称。`version` 是插件版本，`schema_version` 是清单格式版本，`plugin_type` 决定宿主如何加载插件。

## A. 内容包

`.dfplugin` 是安装单位。一个内容包可以通过 `adventure_packages` 提供一场或多场冒险，也可以只提供世界、资料册等资源。玩家开局时选择其中一场冒险。资源目录与语言覆盖见 [Content Pack V2 格式](https://diceframe.com/docs/content-pack-v2)。

如果你打算手写文件，先看自己要做什么。

| 我想做什么 | 从哪里开始 |
|---|---|
| 添加世界、角色或资料 | 复制[入门包](../../plugins/examples/starter-content-v2/)，在 `contributes` 填文件路径 |
| 打包一场可开局的冒险 | 复制[灯火港湾](../../plugins/examples/starter-adventure/README_zh-CN.md)，用 `adventure_packages` 登记冒险 |
| 通过 Plan 组织和校验内容 | 使用 [`df_content`](../../tools/df_content/skill/SKILL.md) 的 `doctor` 和 `package` |
| 给遗物加上稀有度和剩余次数 | 看[遗物示例](../../plugins/examples/views-demo/plugin.json)中的 `content` |
| 在角色栏显示这件遗物 | 看同一示例中的 `views` |
| 让玩家点击动作后消耗次数 | 看[沙箱机制示例](../../plugins/examples/mechanics-demo/)，先确认目标规则支持执行 |
| 保留原来的狼，再加一只更强的狼王 | [新增变体还是修改原记录](#新增变体还是修改原记录) |

**准备上架时**，先看[投稿兼容说明](https://github.com/diceframe/diceframe-plugins/blob/main/CONTRIBUTING.md#提交前核对版本兼容性)。本文介绍主仓 `main` 的能力。当前索引会拒绝 `variant`、`composition`、`definition_patch` 和 `requires.rulesets[].maximum_version`。

### 跑通第一个包

在主仓根目录依次运行下面三条命令。它们会检查示例目录、生成安装包，再按安装时的规则检查成品。

```bash
python scripts/validate_content_module.py plugins/examples/starter-content-v2 --json
python scripts/package_plugin.py plugins/examples/starter-content-v2
python scripts/validate_content_module.py dist/plugins/starter-content-v2-0.1.0.dfplugin --json
```

看到 `"ok": true` 就表示校验通过。入门包会有几条警告，例如没填 `supported_locales`，商店就无法显示语言徽章。这些警告不影响打包。

如果看到 `"ok": false`，先按 `errors` 修正文件，再重新校验。

成品检查会核对大小、路径以及顶层目录名是否与插件 ID 一致。报告中的 `package` 列出版本、SHA-256 和包里是否有 README、LICENSE。要查看解压后的文件，在最后一条命令末尾加 `--extract-to 目标目录`。

换成自己的包时，前两条命令用你的目录，第三条用打包命令实际输出的文件名。

### 按需填写清单

新包使用 `"plugin_type": "content-pack"`，推荐 `"content_schema_version": 2`。在 `contributes` 中写相对于包根目录的路径。比如入门包用 `"world_templates": ["content/worlds/*.json"]` 加载世界设定。

- **多语言**。`default_locale` 指定原文语言。`supported_locales` 列出读者能用的语言，例如 `["zh-CN", "en"]`。使用 BCP-47 标签。内容可用任意语言，内置语义解析支持中、英、日、德、俄。翻译只改显示文字，保留 ID 和规则数值。测试缺译回退和重复 ID。
- **封面**。可写 `"cover": "assets/cover.webp"`。图片放在包内 `assets/` 下，格式为 WebP、PNG 或 JPG，最大 512 KB，短边至少 360 像素。安装后从本机读取。
- **许可**。导出源码（平铺）仓库时必须显式传 `license`（如 `CC-BY-4.0`、`MIT` 或 `LicenseRef-...` 自定义标识），工具不再默认填写 CC BY-NC 4.0，也不生成占位版权行。传入值原样写入 `plugin.json.license`。可选 `license_text`（UTF-8 原文，不超过 256 KB）原样写入 `LICENSE` 文件；不传时 `LICENSE` 只记录声明的标识并注明不含完整条款正文。安装包（非平铺）导出默认不写入许可字段，传入 `license` 时同样写入 `plugin.json.license`。
- **货币**。参照[月光规则](../../plugins/examples/starter-content-v2/content/rules/moonlight.json)填写 `currency_system`。格式版本为 2，`base_unit` 用来记账，汇率为 1。`display_unit` 用来显示。各单位的 `rate` 必须是正整数。只填 `currency` 的旧规则按汇率 1 处理。
- **冒险**。设置 `"content_profile": "adventure-module"` 和 `"content_delivery_mode": "catalog"`，在 `adventure_packages` 列出冒险。此模式不允许 `entrypoint`，玩家开局时自行选择冒险。旧包未指定分发模式时沿用原行为，带进程的包仍按进程权限处理。

### 查一个怪物需要哪些字段

例如，要给冒险加一只怪物，先查字段，再用上面的命令校验整包。

```bash
python scripts/content_contract.py describe-schema monster
```

把 `monster` 换成下面任一类型，就能查到对应的必填字段、允许的键和枚举值。

| 内容 | 类型 |
|---|---|
| 怪物、NPC 数据卡 | `monster`、`npc_statblock` |
| 物品、法术 | `item`、`spell` |
| 遭遇配置、事件表 | `encounter_profile`、`event_table` |
| 职业、子职、职业特性 | `class`、`subclass`、`class_feature` |
| 专长、种族、背景 | `feat`、`species`、`background` |

标为 `declared_only` 的类型（如 `class_extension`）暂时只登记了名称。把物品或法术作为资料条目（`lore-entry`）导入世界书，只会增加可查阅的文字。要让规则引擎使用它，请提供规则目录记录。

**校验范围**。命令显示的是记录的顶层形状。`properties` 中的 `{}` 表示这里不检查内部结构。嵌套的战斗效果仍要通过运行时校验。怪物和 NPC 的变体会单独检查 `base` 与 `overrides`。

维护者可在 [`docs/rulesets/dnd2024/content_pack/schema/`](../rulesets/dnd2024/content_pack/schema/) 查看类型索引和定义文件。修改字段定义后，运行以下命令重新生成文件并检查示例。

```bash
python scripts/content_contract.py describe-schema --write
python scripts/content_contract.py conformance
```

### 给包增加新能力

`contributes` 告诉程序去哪里找文件。要定义一种新数据、显示卡片、执行动作或修改已有定义，把相应条目放入 `declared_contributions` 数组。

每项都要写 `kind` 和包内唯一的 `contribution_id`。ID 长 2–64 个字符，以小写英文字母开头，其余可用小写字母、数字、下划线和短横线。不要使用保留前缀 `legacy-`。

如果看到 `manifest_key_typo_suspected`，检查是否把数组名误写成了 `contributions`、`contribution` 或 `mechanics`。这个警告不会阻止安装。

校验报告的 `contributions` 列出识别到的能力，`trust_tier` 表示所需的信任级别。`source` 为 `explicit` 时来自上述数组，为 `implicit` 时来自原有的插件类型、资源路径或内容配置。

### 给遗物添加数据 · `kind: "content"`

打开[示例清单](../../plugins/examples/views-demo/plugin.json)和[太阳遗物记录](../../plugins/examples/views-demo/content/relics/sun_relic.json)。清单定义了一类叫 `relic` 的物品。下面这条记录表示一件还剩两次使用机会的稀有遗物。

```json
{
  "id": "sun_relic",
  "name": "Sun Relic",
  "rarity": "rare",
  "charges": 2
}
```

把 `charges` 从 2 改成 1，卡片上的剩余次数也会变成 1。**单独声明数据不执行任何机制**。如果希望玩家每用一次遗物就自动扣掉一次，还需要编写规则。

| 清单字段 | 示例里怎么填 |
|---|---|
| `content_kind`、`schema_version` | 类型名为 `relic`，格式版本为 1 |
| `directory` | 在 `content/relics` 中每件遗物放一个 JSON 文件 |
| `record_id_field` | 用 `id` 区分遗物，翻译名称时保留它 |
| `keys`、`required_keys` | 只保留已声明的字段。示例中 `id` 和 `name` 必填 |
| `enums` | `rarity` 只接受 `common` 或 `rare` |
| `ref_fields` | 需要引用其他记录时填写。可以引用内置类型及本包定义的类型 |

查看示例实际允许的字段，运行以下命令。

```bash
python scripts/content_contract.py describe-schema --module plugins/examples/views-demo relic
```

每条记录最大 256 KiB，每类最多 1,000 条。最多声明 64 个字段，其中引用字段最多 8 个。每个枚举最多 32 个值，每值最长 64 个字符。`base`、`overrides`、`kind` 是保留字段。

### 把遗物显示在角色栏 · `kind: "views"`

[同一个示例](../../plugins/examples/views-demo/README_CN.md)把遗物放到了两个位置。`templates` 定义卡片长什么样，`views` 决定在哪里显示。两张卡片都用 `pack:views-demo:relic` 选择数据。

- `compendium_entry` 只在模组详情中预览。
- `character_sheet_block` 在对局的角色栏里显示。

**详情有卡片，进游戏却找不到？** 查看 `game_views` 中的 `in_game_mounted`。只有值为 `true` 的位置会出现在对局中。目前支持角色栏、动作栏（`action_bar`）、记录卡（`ledger_card`）和选择框（`choice_dialog`）。

视图使用[内置组件](VIEWS_CONTRACT_CN.md)，无需执行权限。浏览器不会运行包内代码。

### 让玩家执行动作 · `kind: "mechanics"`

目前只有 `core:dnd2024` 会在对局中执行沙箱机制。其他规则即使通过文件校验，也不会显示这些动作或应用效果。

1. 参照[机制示例](../../plugins/examples/mechanics-demo/)提供 `.wasm` 文件，填写 `entry` 和文件的 `sha256`，声明 `mechanics.execute` 权限。
2. 在安装了 `wasmtime` 的服务器上启用内容包。用户需要单独确认。更新策略为 `notify`，有新版时只提醒。
3. 让 `available_actions` 返回可用动作。没有自带视图且未重复显示的动作会出现在 `action_bar`。无需参数的动作显示为按钮。需要选择目标时只显示名称，作者要另做输入界面。

服务端会复核动作是否仍可用。`derive` 和 `available_actions` 只读取数据，`resolve` 处理动作，`on_event` 响应事件。沙箱只能读取当前视角允许的数据和本包状态，无法访问文件、网络或时钟。随机数通过 `df.rng_i32` 生成并记录。效果按规则允许的操作整批应用。

遇到 `mechanics_enable_confirmation_required` 时检查启用请求是否带有 `confirm_sandbox: true`。遇到 `mechanics_host_unavailable` 时检查服务器的 `wasmtime`。参数、权限和示例见[沙箱接口说明](MECHANICS_ABI_CN.md)。

### 新增变体还是修改原记录

假设你想让一只狼拥有更多生命值。

- **保留原狼，再加一只狼王**。新建记录，用 `base` 引用狼，在 `overrides` 写差异。自定义类型须先通过 `variant` 声明可用的字段和允许覆盖的字段。
- **让现有的狼都采用新数值**。用 `definition_patch` 指向原记录。停用补丁包后恢复原定义，磁盘上的源文件保持不变。

宿主先展开变体，再按依赖和优先级应用补丁。内置类型可修改的字段和操作由类型的组合契约决定。自定义类型要在 `composition` 中声明 `patch_fields` 和 `patch_operations`，必要时指定 `target`。

#### 写一个补丁需要什么

在 `definition_patch` 中填写 `target` 和 `patches`。每条补丁都需要以下信息。

| 字段 | 用途 |
|---|---|
| `patch_id` | 标识这条补丁 |
| `target_ref` | 用 `source_kind`、`source_id`、`kind` 和 `id` 定位原记录 |
| `expected` | 填目标的 `schema_version` 或 `digest`，避免误改其他版本 |
| `operations` | 替换字段 `set`、删除字段 `unset`、去重追加 `append_unique` 或移除值 `remove_value` |

只能修改该类型允许的顶层字段。不能逐层合并对象，也不能删除必填字段。

#### 为什么预览拒绝安装

1. 跨包修改时，在 `requires.plugins` 中声明目标包和最低版本 `minimum_version`。检查该包是否已启用、版本是否符合要求。
2. 找不到记录时，检查 `target_ref`。只有允许缺失的补丁才设 `optional: true`。跳过的补丁列在 `definition_composition.excluded_optional_patches` 中，已声明的依赖仍要满足版本要求。
3. 检查是否遗漏 `expected`，或修改了不允许的字段。安装预览和命令行报告都提供 `definition_composition`，可以对照排查。

#### 为什么游戏里和文件里不一样

- **自定义记录**。模组详情和 `/api/modules/{id}/resources` 展示单包原文。对局里的 `pack:<包 ID>:<类型>` 视图可以显示应用变体和补丁后的结果。
- **怪物**。遭遇难度、场景和战斗使用同一份更新后的数据。查找时依次检查冒险内记录、所属模组、其他模组和 `core:srd`。
- **物品**。要修改内置装备的名称或描述，必须用 `ruleset_item_ref` 指向已有装备。仅有同名奖励不会覆盖装备。物品补丁不能修改护甲等级或武器伤害。
- **法术**。在 `ruleset_catalogs` 对应目录中添加 `"kind": "spell"` 记录。不能用自定义类型占用 `spell`，也不能用 `base` 派生法术。`class_refs` 使用 `class:<id>`，第三方 `source_ref` 用包内标识。`effect` 只能整体替换或移除，移除后不再自动结算。

建卡时，程序按模组 ID 顺序查找已启用包中的法术，最后查内置法术。对局内优先查当前冒险所属模组。角色选中第三方法术后，`spell_sources` 会记住来源。看到 `spell_source_unavailable` 时，请重新启用原包，同名法术不会自动替代它。

如果手动改过磁盘文件，导致组合校验失败，宿主会记录警告并回退到未应用补丁的目录。此时先查看日志，再重新校验改过的包。

### 怎么写版本要求

只想让玩家按规则筛选内容，用 `compatible_rulesets`。如果内容必须由指定的规则运行时处理，才填写 `requires.rulesets`。

下面是 `plugin.json` 的一个片段。它要求规则运行时版本恰好为 1，怪物记录也按第 1 版格式校验。这两个版本可以分别设置。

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

- **运行时版本**。上下限均为正整数且包含端点。最低版本默认为 1，省略上限则不限制最高版本。此范围只用于 `requires.rulesets`。插件依赖、冒险的 `required_runtime` 和存档绑定各有自己的版本规则。
- **记录格式版本**。`kind_schema_versions` 最多列 32 个类型，版本填正整数。省略时沿用宿主当前格式。内置类型按首个依赖的规则运行时校验，未指定时使用默认运行时。自定义类型要与本包声明的 `schema_version` 一致。

| 预览提示 | 检查方法 |
|---|---|
| `ruleset_runtime_missing` | 检查运行时是否已安装，是否达到最低版本 |
| `ruleset_runtime_version_above_maximum` | 当前运行时高于声明的上限，先验证兼容性 |
| `kind_schema_version_kind_unknown` 或 `kind_schema_version_kind_unsupported` | 核对类型拼写及该运行时支持的类型 |
| `kind_schema_version_unsupported` 或 `kind_schema_version_conflict` | 核对宿主或自定义类型的格式版本 |
| `deprecated_implicit_ruleset_minimum_version` 或 `deprecated_implicit_content_schema_version` | 旧写法仍能安装，建议补写相应版本 |

### 更新内容包后，为什么存档变成了只读？

如果还能查看对局，却无法推进回合，先检查最近有没有停用、卸载或更新本局使用的内容包。**恢复并启用原版本和原内容**，存档就会自动解除这项限制。

首次写入存档时，游戏会把与本局规则相关的已启用内容包记在 `modules["content_pack_lock"]` 中。每个包记录版本和摘要。没有相关内容包时，不写这项记录。

- 修改包版本、规则目录、`content` 数据、`definition_patch` 或 `mechanics` 声明，都可能让原存档进入只读状态。
- 只改 README、视图或翻译，升级主程序，或启用无关规则的内容包，不会触发这项限制。

#### 主持人如何确认改用新版

1. 写入返回 HTTP 409 `RUN_READ_ONLY` 时，查看 `content_pack_lock.diffs`。也可请求 `GET /api/games/{game_key}/content-pack-lock` 核对差异。
2. 确认要让这份存档采用当前内容后，向 `POST /api/games/{game_key}/content-pack-lock/restamp` 发送请求。设置请求头 `X-TRPG-Confirm: true`，把上一步返回的 `stamp_fingerprint` 作为请求体中 `expected_fingerprint` 的值。
3. 收到 HTTP 409 `STALE_GUARD` 说明记录已变化，请重新核对差异。收到 HTTP 403 时，检查主持人身份和确认请求头。

## B. 工具插件

要让 DiceFrame 调用一个外部工具，可以从[回声工具](../../plugins/examples/echo-tool/)开始。它会把收到的内容返回给调用方，适合先验证通信。

1. 在清单中写 `"plugin_type": "tool"`，声明 `tool.execute` 权限。用 `entrypoint` 数组指定程序和参数。
2. 用 `src.plugin_sdk.ToolRuntime` 创建工具。调用 `runtime.tool(...)` 注册名称、标题、说明和描述输入参数的 `input_schema`。
3. 处理函数接收 `arguments` 和 `context` 两个 JSON 对象，返回一个 JSON 对象。标准输入输出由 SDK 处理。

测试时先确认宿主能识别工具，再用 `tool.call` 分别发送合法和非法参数，检查工具能否正确拒绝无效输入。

## C. 接入外部服务

例如，你想让宿主调用一个图像生成服务。将 `plugin_type` 设为 `provider`，需要联网时声明所需权限。

用 `src.plugin_sdk.ProviderRuntime` 创建服务，通过 `runtime.capability(kind=..., version=...)` 注册能力。`kind` 是宿主识别能力的固定名称。当前 SDK 提供的调用方法别名为 `generate`。

处理函数接收 `arguments` 和 `context`，返回 JSON 对象。新增能力时，在 SDK 和插件中实现并补充测试即可，无需修改 `PluginHost`。

## D. 扩展群聊机器人

从[群聊扩展示例](../../plugins/examples/bridge-customizer/)开始。设置 `"plugin_type": "bot-extension"`，用 `src.plugin_sdk.BridgeExtensionRuntime` 注册处理函数。

| 要做什么 | 在 `runtime.extension(...)` 选择的阶段 |
|---|---|
| 先处理收到的消息 | `before_message` |
| 加工处理结果 | `after_result` |
| 改变发给玩家的展示形式 | `render` |

用 `priority` 设置顺序，`timeout` 设置超时，`platforms` 和 `kinds` 限定适用平台与消息类型。测试时覆盖这些筛选条件和执行顺序。

返回的 JSON 对象可用 `handled` 表示消息已处理，用 `payload` 替换消息，或用 `outputs` 提供输出。输出只支持文字、卡片和图片，仍需通过路径、数量和大小检查。

## E. 外部规则运行时

如果规则需要独立的建卡和结算程序，先看[最小运行时示例](../../tools/ruleset_conformance/reference_pack/)。在主仓根目录运行以下命令，检查示例如何响应宿主请求。

```bash
python tools/ruleset_conformance/runner.py --manifest tools/ruleset_conformance/reference_pack/plugin.json
```

### 注册规则

将 `plugin_type` 设为 `ruleset-runtime`，声明 `ruleset.execute` 权限。`entrypoint` 指定启动命令。进程通过标准输入输出使用 RuntimeProbe 协议，每行一个 JSON 对象，`protocol_version` 为 1。

一个能装进宿主的最小清单如下（完整样例见上面的示例包）。

```json
{
  "schema_version": 1,
  "id": "wilderness-runtime",
  "name": "Wilderness rules runtime",
  "version": "0.1.0",
  "plugin_type": "ruleset-runtime",
  "entrypoint": ["{python}", "runtime/server.py"],
  "permissions": ["ruleset.execute"],
  "ruleset_runtime": {
    "runtime_id": "wilderness:core",
    "runtime_version": 1,
    "contract_version": 1,
    "capabilities": { "character_builder": "professional", "versioned_state": true },
    "timeout_seconds": 10
  },
  "contributes": { "rules": ["rules/*.json"] },
  "config_schema": "config.schema.json"
}
```

在清单的 `ruleset_runtime` 中填写下列信息。

| 字段 | 要求 |
|---|---|
| `runtime_id` | 全局唯一（最长 160 字符），不能和内置运行时重名 |
| `runtime_version` | 正整数 |
| `contract_version` | 可省略，默认为 1。目前宿主只支持 1 |
| `capabilities` | 只填 `RulesetCapabilities` 定义的能力，未知字段会导致注册失败 |
| `timeout_seconds` | 大于 0，最多 30 秒；默认 5 秒 |

`ruleset_runtime` 里出现未知字段（例如误写成 `command`）会在注册时失败，错误原文带 `unknown field`。

`config_schema` 指向包内的 JSON Schema 文件。要像示例包那样在 `properties` 里声明布尔字段 `enabled`（`default: false`）：宿主只保存 schema 里声明过的配置字段，缺少它时用户点击「启用」不会写入 `enabled`，插件会一直停在未启用（`disabled`）状态，runtime 也不会注册。

在 `contributes.rules` 中列出规则模板，例如 `"rules": ["rules/*.json"]`。规则模板不会自动发现：没写 `contributes` 或没列 `rules` 时，即使 runtime 注册成功，规则列表里也看不到这些规则。路径相对插件包根目录，可用通配符，不接受绝对路径和 `..`，符号链接会被跳过。每个模板的 `rule_id` 取自 JSON 的 `rule_id` 字段，缺省用文件名。

启用时，宿主会启动并检查运行时，检查成功才会注册。停用或卸载会撤销注册并终止进程。进程由宿主按需拉起：请求超时或进程崩溃后，下一次请求会重新启动它；插件停用后不再拉起。

### 启动方式与占位符

- `entrypoint` 必须是字符串数组，最多 64 项，单项不超过 4096 字节。宿主直接执行它（`shell=False`），不接受 `cmd`、`powershell`、`pwsh`、`sh`、`bash`、`zsh` 作为程序名，也不做 shell 展开。含空格的路径写成数组里的一项即可。
- 工作目录固定为插件包安装后的根目录，所以参数可以写包内相对路径。
- `{python}` 只作为第一项时替换为宿主使用的 Python 解释器路径。
- `{plugin_dir}` 在任意参数里替换为插件包安装目录的绝对路径。
- 以 `.py`、`.exe`、`.cmd`、`.bat`、`.ps1` 结尾的相对路径按插件包目录解析。没有后缀的程序名（例如 `node`）保持原样，按宿主进程的 `PATH` 查找。
- 便携运行时随包携带时，把它放进包里并用相对路径或 `{plugin_dir}` 指向它。例如自带 Node 时写 `["{plugin_dir}/runtime/node.exe", "runtime/server.js"]`（第一项结尾是 `.exe`，也可简写为 `"runtime/node.exe"`；第二项 `runtime/server.js` 是普通参数，按上面的工作目录解析）。不要依赖宿主机 `PATH` 上恰好装了对应版本。
- 子进程只继承宿主环境变量的白名单：`PATH`、`PATHEXT`、`SYSTEMROOT`、`WINDIR`、`TEMP`、`TMP`、`TZ`、`LANG`、`LC_ALL`、`PYTHONIOENCODING`，另外强制 `PYTHONUTF8=1` 与 `PYTHONIOENCODING=utf-8`；不会拿到宿主的凭据或 API Key。配置通过协议参数传递。

### RuntimeProbe 协议

宿主通过标准输入逐行写入请求，从标准输出逐行读取响应，UTF-8 编码，每行一个 JSON 对象，单条请求和响应最大 256 KiB。同一时刻只有一条请求在途，响应按请求顺序读取。

请求字段：

| 字段 | 说明 |
|---|---|
| `protocol_version` | 固定为 `1` |
| `runtime_id` | 清单里的 `ruleset_runtime.runtime_id` |
| `runtime_version` | 清单里的 `ruleset_runtime.runtime_version` |
| `request_id` | 本次调用的唯一字符串，响应必须原样带回 |
| `operation` | 操作名，例如 `describe_experience` |
| `payload` | JSON 对象，随操作变化 |

响应必须是单行 JSON 对象，并原样带回 `request_id`：

- 成功：`{"request_id": "…", "ok": true, "result": …}`。`result` 键必须存在，值可以是对象、数组、字符串等 JSON 值。
- 失败：`{"request_id": "…", "ok": false, "error": "可读原因"}`。宿主把 `error` 当作调用失败原因，写入日志和注册状态。

注册时宿主先发送 `describe_experience` 探活（`payload` 为 `{"rule": {}, "locale": "zh-CN"}`）。最小的一来一回如下：

```json
{"protocol_version": 1, "runtime_id": "reference:minimal", "runtime_version": 1, "request_id": "probe-1", "operation": "describe_experience", "payload": {"rule": {}, "locale": "zh-CN"}}
```

```json
{"request_id": "probe-1", "ok": true, "result": {"id": "reference:minimal", "name": "Reference minimal ruleset", "locale": "zh-CN"}}
```

标准输出只能写协议响应。调试日志、启动横幅和框架输出一律写到标准错误：宿主会把标准错误逐行记入日志（`外部规则 runtime stderr: …`，每个进程最多保留 64 行、每行 400 字符）；而标准输出混入一行非 JSON 文本，宿主会以 `runtime returned invalid JSON` 结束读取，之后本次调用按失败处理。

声明 `sequential_checks` 或 `composite_action` 时，注册探活还会发送一次空的 `validate_sequential_plan` 请求；该操作缺失或出错不会阻止注册，但这两个能力位会被剥离。声明 `versioned_state` 时运行时必须实现 `game_binding`，返回运行时身份和版本号；`contract_version` 与声明不一致会失败。

协议细节和操作清单见[规则契约](../rulesets/CONTRACT_LEDGER.md)，最小实现参考示例包的 `runtime/server.py` 与[运行时测试](../../tests/test_plugin_ruleset_runtimes.py)。

### 规则模板的 `runtime` 绑定

规则模板用顶层 `runtime` 字段绑定处理它的运行时，取值指向清单里的 `runtime_id`。它和插件清单里的 `requires.rulesets` 不同：后者约束内容包需要的运行时版本范围，`runtime` 是规则模板自身选择运行时。

```json
{
  "rule_id": "wilderness_core",
  "rule_name": "荒野调查",
  "runtime": { "id": "wilderness:core", "minimum_version": 1 }
}
```

`runtime` 可以写成字符串 `"wilderness:core"`（等价于 `minimum_version` 为 1），或写成上面的对象。省略时默认 `core:legacy`。运行时未注册时解析报 `UnknownRulesetRuntimeError`（接口通常返回 `RULESET_RUNTIME_UNAVAILABLE`）；运行时版本低于 `minimum_version` 时解析报 `IncompatibleRulesetRuntimeError`。启用或停用插件会立即增删注册，不需要重启服务。

`capabilities.character_builder` 为 `"professional"` 才能使用专业建卡接口，否则返回 `RULESET_BUILDER_UNAVAILABLE`。

### 规则感知角色卡与 `ruleset_character`

声明 `capabilities.character_lifecycle: "rules_aware"` 的运行时拥有规则感知角色卡。这类卡把机械数据放在权威的顶层 `ruleset_character` 对象里，顶层其余字段（如 `character_name`、`attributes`、`hp`）只是给宿主和界面显示用的投影。

- `ruleset_character` 至少包含 `rule_binding`（`rule_id`、`runtime_id`、`runtime_version`、`content_version`、`state_schema_version`）和 `identity`（至少 `name`）。其余字段由你的运行时定义，例如资源、装备或进度。`rule_binding.runtime_id` 必须等于当前解析到的 `runtime_id`，否则卡操作报 `INCOMPATIBLE_RULESET_CHARACTER`。
- 宿主验证并保存这类卡前会调用 `normalize_character_submission`，由运行时重建权威数据；建卡接口的 `finalize_character` 应返回带 `ruleset_character` 与 `rule_binding` 的完整卡。宿主修改卡上的显示信息后会调用 `project_legacy_character` 重新生成顶层投影。
- 通用写入接口 `PUT /api/character-cards/{id}` 拒绝对这类卡做机械编辑，返回 HTTP 422 与 `RULESET_CHARACTER_OPERATION_REQUIRED`（宿主只允许单独切换 `owner_scope`）。叙事资料走 `PATCH /api/character-cards/{id}/profile`，只接受 `character_name`、`portrait`、`profile`、`roleplay_profile` 四个键；其他键报 `MECHANICAL_CHARACTER_FIELD_FORBIDDEN`。
- `profile` 是由宿主校验的纯文本人设资料（存放为 `ruleset_character.profile`，普通卡在顶层 `profile`），不承载机械规则；不认识的键报 `INVALID_CHARACTER_PROFILE`。运行时重建卡时不要依赖或丢弃宿主写回的 `profile`。
- 只有运行时已注册且声明了 `rules_aware` 时，卡才会走这套流程；运行时未注册时卡操作返回 `RULESET_RUNTIME_UNAVAILABLE`，相关能力缺失时报 `RULESET_CHARACTER_NOT_SUPPORTED`。

### 注册失败怎么查

插件页（**系统 → 插件 → 已安装**）里，`ruleset-runtime` 插件行会显示运行时状态徽章（运行时已注册 / 运行时注册失败 / 运行时未启用 / 待同步）、`runtime_id` 和最近一次失败原因。也可直接请求 `GET /api/plugins` 或 `GET /api/plugins/{plugin_id}`，读取该插件的 `runtime_status`：

| 字段 | 说明 |
|---|---|
| `runtime_id` | 清单声明的运行时 ID |
| `state` | `registered`（已注册）、`failed`（最近一次同步失败）、`disabled`（插件未启用或同步时被停用）、`pending`（尚未同步过） |
| `error` | 最近一次失败原因；成功时为空字符串 |
| `checked_at` | 最近一次同步的 Unix 时间戳（秒）；从未同步为 `null` |

详细日志在安装目录的 `logs/diceframe.log`（Docker 在数据目录的 `logs/`；设置了 `TRPG_LOG_DIR` 或 `TRPG_INSTALL_ROOT` 时按对应路径）。日志按天轮转，保留 30 天。

| 看到的现象 | 可能原因 | 处理 |
|---|---|---|
| 注册失败：`failed to start runtime process` | `entrypoint` 指向的程序不存在或无法执行 | 检查首项路径；相对脚本需以 `.py`/`.exe`/`.cmd`/`.bat`/`.ps1` 结尾才会按插件目录解析，`{python}` 只能放第一项；确认文件确实打进了安装包 |
| 注册失败：`runtime process timed out`，日志有 `未在 … 秒内响应` | 子进程启动慢、没有输出，或输出到了标准错误、忘记刷新缓冲区 | 每读到一行请求就立即向标准输出写一行并刷新；缩短初始化；在合理范围内调大 `timeout_seconds`（最大 30）；在日志里搜 `外部规则 runtime stderr:` |
| 注册失败：`runtime returned invalid JSON`、`runtime response must be an object` 或 `runtime process closed stdout` | 标准输出混入日志、横幅或非 JSON 文本，或进程在处理请求时退出 | 诊断信息全部改写到标准错误；保证进程在收到每行请求后输出一行 JSON 对象并保持运行 |
| 注册失败：`runtime probe response identity mismatch` | 响应没有原样带回请求的 `request_id` | 把请求中的 `request_id` 写回响应 |
| 注册失败：`unknown field` | `ruleset_runtime` 写了不认识的键（如 `command`、`cwd`） | 只用 `runtime_id`、`runtime_version`、`contract_version`、`capabilities`、`timeout_seconds` |
| 注册失败：日志有 `runtime_id 被多个启用的插件声明` | 两个已启用插件声明了同一个 `runtime_id` | 停用其中一个，或改成唯一 ID |
| 规则列表里看不到你的规则 | 没写 `contributes.rules`、通配符没匹配到文件，或插件未启用 | 检查清单的 `contributes.rules`；确认插件已启用；日志里的 `ruleset_runtime 声明无效` 说明声明有误 |
| 规则解析报 `UnknownRulesetRuntimeError` 或接口返回 `RULESET_RUNTIME_UNAVAILABLE` | 运行时未注册：声明无效、探活失败、插件未启用，或规则模板的 `runtime.id` 拼错 | 查看插件详情的 `runtime_status` 与日志；核对规则模板 `runtime.id` 与清单 `ruleset_runtime.runtime_id` |
| 规则解析报 `IncompatibleRulesetRuntimeError` | 模板的 `minimum_version` 高于清单的 `runtime_version` | 提高 `runtime_version` 或调低 `minimum_version` |
| 建卡接口返回 `RULESET_BUILDER_UNAVAILABLE` | `capabilities.character_builder` 不是 `"professional"` | 声明该能力并按建卡操作约定实现 |
| 通用编辑被拒 `RULESET_CHARACTER_OPERATION_REQUIRED` | 卡被识别为规则感知卡，机械改动必须走运行时流程 | 使用 `PATCH …/profile` 改人设或显示信息，或由运行时提供对应操作 |
| 声明了 `sequential_checks` / `composite_action` 但能力位被剥离 | 探活调用 `validate_sequential_plan` 失败 | 实现该操作并返回 JSON 对象；详情见日志里「能力位已剥离」的警告 |
| 报 `contract_version` 不受支持 | 声明了宿主尚不支持的合同版本 | 省略该字段或填 `1` |
| 用户点了启用，但 `runtime_status.state` 一直是 `disabled` | `config_schema` 没声明 `enabled` 字段，启用开关没有被保存 | 在 schema 的 `properties` 加入 `"enabled": {"type": "boolean", "default": false}` |

### 保存与恢复

每次结算都使用宿主传来的对局状态。不要依赖子进程内存保存进度。`apply_event_batch` 只追加事件，按 `batch_id` 排除重复批次，以便重启后恢复。

[运行时测试](../../tests/test_plugin_ruleset_runtimes.py)覆盖压缩包安装、启动子进程和重启恢复。修改协议前请查阅[规则契约](../rulesets/CONTRACT_LEDGER.md)。

### 显示规则专属信息

通过 `gameplay_view.panels` 返回面板，由宿主绘制。规则包不能自带前端组件，宿主会忽略无效节点。

| 控件 | 用途 |
|---|---|
| `group` | 用 `label` 和 `children` 将控件分组 |
| `text`、`value` | 显示文字或数值 |
| `progress` | 用 `value`、`min` 和 `max` 显示进度 |
| `list` | 显示 `value` 数组 |
| `button` | 用 `label` 显示按钮文字。点击后，宿主用 `action` 作为请求类型，并把 `arguments` 并入请求。只引用规则已支持的动作 |

## F. 什么时候需要新增插件类型

只有启动方式、生命周期或权限边界与现有类型不同时，才需要新增类型。维护者需要检查以下位置。

- 在 [support.py](../../src/plugin_host/support.py) 中定义支持范围、进程、权限、资源与清理方式。
- 如果使用 RPC，在 [capabilities.py](../../src/plugin_host/capabilities.py) 中添加初始化逻辑。
- 检查权限策略、卸载清理和对外公布的能力信息。
- 补充清单校验、权限、启停和 SDK 测试。用户能看到新类型时，同步更新前端和文档。

## G. 制作主题

把 `plugin_type` 设为 `theme`，无需启动外部进程。用 `contributes.theme` 或 `contributes.themes` 指向主题 JSON。

| 目标 | 选择 | 示例 |
|---|---|---|
| 改颜色、圆角和尺寸 | 第 2 版，填写 `tokens` | [纸张主题](../../plugins/examples/paper-theme/) |
| 自定义样式表、部分文案和布局 | 第 3 版，声明 `theme.style` 权限 | [像素](../../plugins/examples/pixel-quest-theme/)、[战术](../../plugins/examples/tactical-hud-theme/)、[漫画](../../plugins/examples/comic-ink-theme/)、[霓虹](../../plugins/examples/synthwave-theme/) |

第 2 版在 `base`、`dark` 和 `light` 三组中设置 `--df-*` 变量。第 3 版还允许设置 `styles`、`copy` 和 `layout`。两个版本都不运行主题脚本。

### 添加样式和资源

- `styles` 最多列出 8 个包内 CSS 文件，每个不超过 1 MB。只有用户选中主题后，宿主才加载样式表。
- 在 `contributes.theme_assets` 中声明资源路径，例如 `theme/*.svg`。单个资源最多 2 MB，全部资源合计最多 16 MB。支持 CSS、SVG、常见位图和字体。
- 只用包内相对路径。安装时会拒绝 `@import`、外链、`data:`、绝对路径、跳出包目录的路径和反斜杠转义。
- `/api/plugins/assets/<plugin_id>/...` 只提供已声明的资源。SVG 禁止脚本、事件属性、外部引用和活动嵌入，返回时还会受到 CSP 沙箱限制。

### 调整总览页

`copy` 只允许修改 `overviewTitle`、`overviewSubtitle` 和 `archiveStats`。每项最多 300 个字符，只接受纯文本。不能使用插值、链接、复数语法或 HTML。授权、隐私、安装、删除与费用等提示由宿主控制。

`layout` 可用 `order` 调整顺序，用 `hide` 隐藏区块。`guide`、`featured` 和 `stats` 可以隐藏。`hero` 和 `library` 包含开局、加入和存档入口，只能排序。

**如果主题遮住了按钮**，把地址中从 `#` 开始的部分改为 `#/overview?df_theme=safe`，再打开页面切回默认主题。完整样式表可以影响整个界面，商店会按文件摘要审核，更新时只提醒用户。

## 提交前

在主仓根目录运行相关插件测试、`python -m ruff check src/` 和 `python -m mypy`。用 `python scripts/package_plugin.py 插件目录` 打包，再按本文开头的步骤检查成品。

发布流程见[插件开发指南](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/plugin-development.md)和[投稿指南](https://github.com/diceframe/diceframe-plugins/blob/main/CONTRIBUTING.md)。
