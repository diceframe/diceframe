# Adventure Bundle v1 冒险包格式

Adventure Bundle 是可选、只含数据的剧情包。它不拥有规则机制或世界书；未选择冒险包时，高级规则直接进入标准自由对局。

## 目录与身份

```text
templates/adventures/<directory_id>/
├─ manifest.json
├─ adventure.json
├─ content/**/*.json
└─ locales/<locale>/**/*.json
```

目录名只是安全的本地查找键。权威身份来自 manifest 的 `adventure_id`，当前格式固定为 `diceframe:adventure-graph-v1`。Canonical entity 具有稳定的 `kind:id`；locale 只能覆盖白名单展示字段，不能改变引用、门槛、遭遇或任何 mechanics。

## Manifest 与兼容性

Manifest 必须声明：

- `schema_version = 1`、canonical `adventure_id`、`version` 与 `format`；
- `required_runtime.id` 和 `required_runtime.minimum_version`；
- `world_policy = fixed | portable | agnostic`；
- `fixed` 冒险所需的 `recommended_world_id`；
- default/supported locales；
- 可选 `context_recipe = legacy | structured`（缺省 `legacy`；仅显式声明 `structured` 的包使用结构化主叙事上下文配方，旧包、旧存档与 Plan v1 保持 `legacy`，两套配方不叠加；来源编译产出的 source-backed 包由构建器写入 `structured`）；
- 可选 `shared_dependencies`（对象数组，每项 `{library_id, version, digest}`，不得重复）：声明本冒险实际使用的包内共享库。所属 content-pack 必须在 `plugin.json` 用 `shared_libraries`（每项 `{library_id, version, path, digest}`）显式声明对应库目录与 `library.json` 实体规范 sha256；`path` 必须位于插件根内、不越界、不含符号链接或 `.`/`..` 段。未声明共享库的目录存在也不加载。

目录、实体、内部引用、locale target 和禁止执行代码的检查以整个包为原子单位，任一错误都会拒绝加载。包中不得出现 `python`、`javascript`、`script`、`code`、`eval`、`module` 或 `callable` 键。

## 持久化绑定

创建对局时，服务端先验证所选规则 runtime 是否支持该格式及最低版本，并检查世界策略。通过后，将以下精确绑定保存到 `GameInstance.adventure_binding`：

```text
adventure_id
version
format
content_digest
world_id
source_kind / source_id（可选，来源感知绑定成对出现）
content_closure（可选，仅声明了共享依赖的绑定出现）
```

`content_digest` 覆盖 manifest、canonical 内容和全部 locale，并包含相对路径以避免同名文件冲突。`content_closure` 记录 `{digest, adventure_digest, libraries: [{library_id, version, digest}]}`：本地裸 `kind:id` 引用只在本冒险实体中解析、绝不回退共享库，显式共享 ContentRef（`source: "shared_library:<library_id>"`）必须属于已声明依赖且 digest 一致。共享库内容、版本或声明发生变化、库被卸载或实体引用了未声明库时，绑定校验失败并以具体 `closure_reasons` 进入恢复流程；无共享依赖的旧包和旧存档不携带该字段，行为不变。重开保留这个绑定；运行时每次加载重新校验，内容被替换、版本不符或 fixed-world 不匹配均拒绝继续。世界切换不能绕过 fixed-world 绑定。

## 运行边界

Adventure Bundle 可以提供一个剧情图，以及其引用的 scene、npc、map_location 和 encounter_catalog。它不能执行代码，不能直接修改角色或战斗状态，也不能向 generic d20 注入行为。D&D runtime 通过明确的适配边界解析剧情门槛和专属遭遇，所有实际状态变化仍必须经过权威 Intent、EventBatch 和 reducer。

叙事同时使用当前冒险步骤和玩家实际选择的 Worldbook。冒险完成后清除剧情门槛并进入同一世界的标准自由对局；前端 Coach 提示只存在于本地展示层，不提交 Intent，也不写入公共时间线。

## 管理生命周期

应用运行时目录是 `data/templates/adventures/`。内置包启动时从安装模板完整同步并保持只读；需要修改时必须先复制为新的 `user:` canonical identity。自定义包支持高级 JSON 编辑、ZIP 导入/导出和删除，但每次写入都会先在临时目录重新执行整包校验。

一旦任何存档引用某个 `adventure_id`，该包就进入只读状态。要继续创作，应复制为新 identity 或先创建新版本包，而不是原地改动已绑定内容。这样可保证旧存档仍能按固定 digest 重开。

## 可选的调查材料与机关

在 v2 的 adventure.json 根对象中加入 investigation。下例展示如何把档案柜里的收件章交给解锁玩家。作者还需要在场景或其他线索里提供可推断密码的日期。

```json
{
  "investigation": {
    "catalog": {
      "manifest": {
        "title": "货运清单",
        "visibility": "recipient_only",
        "facets": {
          "stamp": {
            "label": "收件章",
            "text": "收件日期比装船日期早一天。"
          }
        }
      }
    },
    "puzzles": [
      {
        "puzzle_id": "archive",
        "kind": "code_lock",
        "title": "档案柜",
        "prompt": "输入收件月份和日期。",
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
        "location": "港口",
        "start_minute": 480,
        "end_minute": 720,
        "action_label": "核查货单"
      }
    ]
  }
}
```

新开团和重开时，服务端从已绑定的包中载入目录、公共机关和 NPC 日程。已有存档保留原状态。机关题面从开局起就对能看见本局的玩家开放，题面和选项中不要写秘密。解锁奖励中的材料只能通过机关发放。recipient_only 表示仅收件角色可见，public 表示发放后公开。两种可见性都不会提前展示未解锁正文。包文件本身包含答案，持有源文件的人能阅读它。

每份材料在 catalog 中有稳定 ID，各部分在 facets 中也有各自的 ID。前置条件 prerequisite_facets 使用 "物品ID:部分ID" 数组。需要检定时，设置 requires_check 为 true 并提供 required_skill 的稳定技能 ID。required_difficulty 支持 regular、hard、extreme。只有本轮该角色已定案、满足要求且可唯一匹配的检定才能解锁。requires_action 配合 required_action_tag 使用时，行动的 target_text 必须与目标标记相同。blocked_after_minute 和日程时间都从世界第一天零点开始计算。

正常叙事也能产生调查材料。主持模型可在状态标签区用 DISCOVERY 提议摘录公开原文、揭示目录中的一部分或生成无奖励的公开密码锁。它不能通过提议指定检定结果或覆盖已有机关。服务端还会从本轮实际新增的关键物品补记材料。只有叙述、没有有效提议或物品到账时，不保证生成卡片。个人批注不会写入 AI 队友上下文。
