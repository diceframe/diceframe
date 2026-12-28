# 内容机制沙箱 host ABI v1（作者指南）

`content-pack` 可以携带作者编写的 WebAssembly，由服务端沙箱在固定 hook 点执行。本文档是宿主与 `mechanics` 贡献之间的契约，规则中立：不涉及任何具体规则书，全部示例均为合成内容。

> 状态：ABI **v1**。hook 集合、能力集合、state 作用域、import 白名单与诊断码均为闭集；新增任何一项都需要新的 `api_version`。

## 1. 术语与总原则

- **贡献（contribution）**：`.dfplugin` 内的一类能力声明；`mechanics` 贡献由 `contribution_id` 标识。
- **hook**：宿主调用 guest 的固定生命周期点（v1 四个）。
- **canonical state**：宿主拥有的权威游戏状态；guest 只能看到按 hook 与可见性裁剪的只读快照。
- **pack state**：guest 自己拥有的不透明 JSON，按 scope 分片、整值替换。
- **effect envelope**：guest 提议的标准效果列表，由宿主校验并在事务内原子应用。
- **RNG 回执（receipt）**：宿主为每次 `df.rng_i32` 记录的参数、结果与序号，用于重放核对。

guest 永远不直接修改宿主状态；所有变更经 effect envelope 与宿主的 staged transaction 提交；所有随机性来自宿主并记账；所有上限由宿主钳制；未知一律 fail closed。

## 2. 清单声明

在 manifest 的 `declared_contributions` 数组里声明（旧 `contributes` 映射与此无关）：

```json
{
  "schema_version": 1,
  "id": "mechanics-demo",
  "name": "Mechanics Demo",
  "version": "1.0.0",
  "plugin_type": "content-pack",
  "permissions": ["mechanics.execute"],
  "declared_contributions": [
    {
      "kind": "mechanics",
      "contribution_id": "demo-mechanics",
      "entry": "mechanics/demo.wasm",
      "sha256": "sha256:<64 位十六进制>",
      "api_version": 1,
      "hooks": ["derive", "available_actions", "resolve", "on_event"],
      "capabilities": ["rng", "state"],
      "state_schema_version": 1,
      "limits": {"fuel_per_call": 1000000, "timeout_ms": 250}
    }
  ]
}
```

| 字段 | 规则 |
|---|---|
| `kind` | 必须为 `"mechanics"`；条目内的未知字段会被拒绝。 |
| `contribution_id` | `^[a-z][a-z0-9_-]{1,63}$`；同包内唯一。 |
| `entry` | 包内相对 `.wasm` 路径；不得为绝对路径、不得含 `..`、符号链接或大小写不一致；必须存在（否则 `mechanics_entry_missing`）。 |
| `sha256` | `sha256:<64 位小写十六进制>`；必须与文件字节一致，执行前会再次校验。 |
| `api_version` | 整数 `1`；其它值报 `mechanics_unsupported_api_version`。 |
| `hooks` | 非空且不重复的数组，元素只能来自闭集 `derive`、`available_actions`、`resolve`、`on_event`。 |
| `capabilities` | 不重复的数组，元素只能来自 `rng`、`state`；导入 `df.rng_i32` 需要 `rng`；只有声明 `state` 才注入与持久化 pack state（未声明时请求里的 `pack` 恒为 `{}`，响应出现 `state` 字段以 `mechanics_payload_invalid` 拒绝）。 |
| `state_schema_version` | 正整数；已存存档中的版本与 manifest 不一致时以 `mechanics_state_version_mismatch` 拒绝。 |
| `limits` | 可选对象：`fuel_per_call` ∈ `[10000, 10000000]`、`timeout_ms` ∈ `[10, 250]`，只能调低宿主默认值。 |

包还需要有效的 `mechanics.execute` 权限（通常写在 `permissions` 中）。带显式 `mechanics` 贡献的 `content-pack` 风险档为 `sandbox`，更新策略为 `notify`（永不自动更新）。

## 3. 启用与信任模型

- 结构校验（安装、离线校验、打包校验）**不需要**可选依赖 `wasmtime`，也不会执行 guest 代码。
- 启用沙箱插件需要显式确认：通过插件配置 API 保存 `{"enabled": true}` 时必须同时带 `"confirm_sandbox": true`（字面布尔值）。缺少确认时返回 `mechanics_enable_confirmation_required` 且不修改任何配置；确认字段在写入配置前会被剥离。
- 宿主未安装 `wasmtime` 时，启用、启动、重启与执行都会以 `mechanics_host_unavailable` 失败；禁用不需要确认且始终允许。
- 插件详情新增 `risk_level` 字段（此类包为 `sandbox`），供客户端展示确认对话框。
- **guest 能看到什么**：只有宿主传入的裁剪快照 `state.canonical`、自己的 `state.pack` 与 hook 的 `input`；没有网络、文件系统、时钟、环境变量或宿主函数；唯一允许的 import 是 `df.rng_i32`。
- **guest 能做什么**：返回 effect 与 pack state 更新，由宿主按自身状态与预算校验；任何拒绝都会回滚整笔 staged transaction。
- guest 代码只在服务端运行，永不下发或运行在浏览器中。

## 4. 数据编码

1. **canonical JSON**：UTF-8、对象键按 Unicode 码点升序、分隔符 `(",", ":")`、`ensure_ascii=false`、无尾换行、不得重复键。
2. **数字**：只允许整数，范围 `±(2^53 − 1)`；浮点字面量（`1.0`、`1e3`）与 `NaN`/`Infinity` 一律拒绝（`mechanics_payload_float_forbidden`）。
3. **字符串**：合法 UTF-8、无孤立代理项；按纯文本处理。
4. **嵌套深度**：最多 64 层。
5. **大小上限**：模块 ≤ 4 MiB；请求 ≤ 256 KiB；响应 ≤ 1 MiB；线性内存 ≤ 16 MiB（256 页）；wasm 栈 ≤ 512 KiB；最多 1 个内存、4 张表、10000 个表元素、1 个实例。

## 5. Guest 二进制与内存约定

- 模块类型：core WASM module（非 component）；WASI、threads、memory64、relaxed SIMD 均关闭，NaN 规范化开启。
- 导出：
  - `memory`（必需）：线性内存；声明上限不超过 256 页。
  - `df_alloc(size: i32) -> i32`（必需）：返回输入缓冲地址；返回 `0` 或越界报 `mechanics_payload_invalid`。
  - `df_dispatch(ptr: i32, len: i32) -> i64`（必需）：返回 `(response_ptr << 32) | response_len`；返回 `0`（空响应）报 `mechanics_payload_invalid`。
  - `df_free(ptr: i32, len: i32)`（**可选**）：存在时签名必须完全一致；宿主在 `df_dispatch` 返回并读回响应字节后以 `(req_ptr, req_len)` 调用它，释放的是**宿主为本次请求分配的输入缓冲**，不是响应缓冲。缺少 `df_free` 合法，签名不符报 `mechanics_guest_error`。
- 调用流程：校验请求 → `df_alloc` → 写入 canonical 请求字节 → `df_dispatch` → 检查响应边界与大小 → 读取响应字节 → `df_free(req_ptr, req_len)` → 校验 canonical JSON 与信封。
- trap 映射：fuel 耗尽 → `mechanics_fuel_exhausted`；epoch 中断（墙钟）→ `mechanics_timeout`；其它 trap、导出缺失/不兼容、模块非法，或 guest 返回 `{"ok": false}` 信封 → `mechanics_guest_error`。

## 6. 请求信封与 hook

每次调用都会收到一个闭合的请求对象：

```json
{
  "api_version": 1,
  "hook": "resolve",
  "pack": {"id": "mechanics-demo", "contribution": "demo-mechanics", "version": "1.0.0", "digest": "sha256:..."},
  "context": {
    "action_id": "act-0001",
    "actor": {"ref": "player:hero-1"},
    "round": 1,
    "turn_index": 0,
    "locale": "en"
  },
  "state": {"canonical": {}, "pack": {}},
  "input": {}
}
```

顶层键出现未知项或缺少必需项报 `mechanics_payload_invalid`。`round`、`turn_index` 为整数（不在战斗中为 0）；`locale` 只用于选择展示文本，不影响机制。

响应只能是 `{"ok": true, ...}` 或 `{"ok": false, "error": {"code": "<作者错误码>", "message_key": "<包内 locale 键>"}}`（`code` 匹配 `^[a-z][a-z0-9_]{2,63}$`，`message_key` 匹配 `^[a-z0-9][a-z0-9._:-]{0,127}$`）。guest 错误信封在宿主侧表现为 `mechanics_guest_error`，并携带 `guest_code` 与 `guest_message_key`。每个 hook 另有自己的闭合响应字段集，出现越界字段报 `mechanics_payload_invalid`。

### 6.1 `derive`（只读）

- 输入：`{"entity": "<entity_ref>"}`（省略时使用主体引用）。
- 响应字段：`ok`、`derived`、可选 `view`。
- `derived` 把 snake_case 名称（`^[a-z][a-z0-9_]{1,63}$`）映射到 JSON 值；宿主投影为 `<pack_ns>.<name>`。`derived` 不是对象或键不合法的贡献在本次调用被拒绝。
- 纯投影：不进 canonical state、不影响检定，不写 state、action 记录或预算槽。若想影响结算，请提供动作并通过 `resolve` 执行。

### 6.2 `available_actions`（只读）

- 输入：`{"scope": "actor" | "game"}`（默认 `actor`；其它值报 `mechanics_payload_invalid`）。
- 响应字段：`ok`、`actions`、可选 `view`。
- `actions` 最多 32 项，每项 `{"id": "<name>", "intent_schema": {...}, "view": {...}?}`；`id` 为 snake_case，同一次响应内不得重复。宿主输出为 `{"id": "<pack_ns>.<name>", "intent_schema": {...}, "source": "<pack_ns>", "view": ...?}`。
- `intent_schema` 使用受限 JSON Schema 子集校验提交的 `params`：允许的关键字为 `type`（`object`/`array`/`string`/`integer`/`boolean`/`null`）、`properties`、`required`、`additionalProperties`（布尔）、`enum`、`items`、`minimum`、`maximum`、`minLength`、`maxLength`、`minItems`、`maxItems`。支持嵌套（最深 8 层），`properties` 最多 32 个、`required` 最多 32 项、`enum` 最多 32 个标量值、属性名不超过 64 字符；未支持的关键字或越界形状会在校验动作列表时被拒绝。

### 6.3 `resolve`（写，幂等）

- 输入：`{"intent": {"type": "mechanics.action", "action": "<pack_ns>.<name>", "params": {...}}}`。
- 响应字段：`ok`、`effects`（≤ 64）、`state`（≤ 32）、可选 `view`。
- 宿主先确认该动作当前由该贡献提供，再按其 `intent_schema` 校验 `params`；未知动作或参数不符报 `mechanics_payload_invalid`。
- 执行按 `action_id` 幂等并原子提交，见 §11。

### 6.4 `on_event`（写，不级联）

- 输入：`{"event": {"type": "<事件>", "payload": {...}}}`。
- 响应字段：`ok`、`effects`、`state`、可选 `view`。
- v1 事件闭集：`turn_started`、`turn_ended`、`damage_applied`、`condition_applied`、`entity_zero_hp`、`rest_completed`。
- 当前宿主在权威结算提交后派发四类事件，payload 形状如下（实体引用保留原始种类前缀：`player:` / `companion:` / `summon:` / `enemy:` / `npc:`，可直接作为 effect 的 `target`）：
  - `turn_started`：`{"actor": "<entity_ref>", "round": <int>, "turn_index": <int>}`；战斗开始时也会按 `combat.started` 的首位行动者派发首回合 `turn_started`；
  - `turn_ended`：`{"actor": "<entity_ref>"}`；
  - `damage_applied`：`{"target": "<entity_ref>", "amount": <int>, "damage_type": "<str>"?}`（`amount` 为抗性结算后的伤害值）；
  - `condition_applied`：`{"target": "<entity_ref>", "condition": "<id>", "duration": "<str>"?, "rounds": <int>?}`。
- 每次回调的 `context.round` / `context.turn_index` 取该事件所在回合槽位（批次内的 `combat.started` / `turn.advanced` 会推进后续事件；战斗结束后仍沿用战斗最后一回合的编号）。
- `on_event` 是游戏级确定性钩子：传给 guest 的视图恒为非 GM 视角，事件主体不依赖触发者身份（事件角色不可解析时固定回落到按 uid 排序的首位玩家）。
- `entity_zero_hp` 与 `rest_completed` 是保留事件类型，当前版本的宿主不会派发：前者尚无与 reducer 归零路径解耦的稳定信号，后者由休息服务直接结算而不经过事件批次。
- 同一事件对每个贡献最多回调一次，按 `(plugin_id, contribution_id)` 顺序执行；派生的 `action_id` 为 `on_event:<event_id>:<plugin_id>:<contribution_id>`。
- **不级联**：payload 带 `"source": "mechanics"` 的事件会被直接忽略，机制产生的 effect 不会再次触发 `on_event`。
- 每个贡献使用独立事务；单个失败被隔离，不影响其它贡献与原始结算。

### 6.5 `view` 呈现约束（v1 词表）

四个 hook 的响应都可以带可选 `view`。`view` 必须是一棵声明式视图节点树（根节点含 `component`，字段与上限见 `VIEWS_CONTRACT_CN.md` 的 11 组件词表），并可带顶层 `"surface"` 指定标准表面；`surface` 缺省时按 hook 取默认表面：

| hook | 默认表面 | 本期投影 |
|---|---|---|
| `derive` | `character_sheet_block` | 进入 `GET /api/games/{game_key}/views` |
| `available_actions`（hook 级 `view` 与 `actions[].view`） | `action_bar` | 进入 `GET /api/games/{game_key}/views` |
| `resolve` | `ledger_card`（预留） | 不进入 `/views`；提交响应中的 `mechanics.view` 固定为 `null`（原始 `view` 在边界剥离） |
| `on_event` | `ledger_card`（预留） | 不进入 `/views`（`dispatch` 结果仅用于服务端诊断） |

- `view` 不合法（未知组件、越界、未知字段、非法动作绑定、未知 `surface`）时：该条 `view` 被丢弃并记录 `view_template_invalid` 诊断，**不影响结算结果与其它贡献**；不会让整次 hook 调用失败。`resolve` / `on_event` 的 `view` 本期只保留词表校验预留，未经客户端可见性/动作裁剪的原始结构不会返回给前端。
- 视图内的 `$ref` 可用 `derived.<key>` 引用**本贡献** `derive` 输出的键（`<pack_ns>.<key>` 去掉前缀后的裸键，如 `{"$ref": "derived.bonus"}`）；`record` 在游戏内机制视图中不可用（静态内容库视图见 `VIEWS_CONTRACT_CN.md`）。
- 按钮/选择只能绑定本贡献的 `mechanics.action`（`module:<plugin_id>:<contribution_id>.<name>`）或当前规则集提供的普通 intent；投影时宿主按当前查看者再鉴权（`admit_action` 与 `available_actions` / `available_intents`），不合法动作被剔除并记录 `view_action_unauthorized`。
- 文案键在包内 `locales/views/<lang>.json`，由服务端按请求语言解析；缺失键回落为键本身并记录 `view_i18n_missing`。
- 节点 `visibility` 默认 `player`；`gm` 查看者可见 `player` 与 `gm` 节点，`player` 只可见 `player` 节点（服务端裁剪，响应中不含不可见节点）。

## 7. 状态

### 7.1 canonical 快照（`state.canonical`）

快照按 hook 与调用者可见性裁剪：

| hook | 快照内容 |
|---|---|
| `derive` | `subject` |
| `available_actions`、`on_event` | `game`、`subject` |
| `resolve` | `game`、`subject`、`targets`（声明的目标引用，去重保序） |

`subject` 与每个 target 形如 `{"ref": "<entity_ref>", "entity": {...}}`。GM 视角（或主体自身）得到完整实体；其它视角对 target 只得到 `{"ref", "name"}`。`game` 包含 `rule_id`、`state`、`world_id`，战斗中还包含 `round` 与 `turn`。快照不包含模块槽、对话日志或墙钟。

实体引用使用 `<kind>:<id>` 前缀，kind 闭集为 `player`、`npc`、`actor`、`companion`、`summon`、`enemy`、`monster`。通用层默认只解析 `players` / `npcs`；规则集绑定可通过 `entity_resolver` 端口把战斗实体投影进同一快照形状（`name`、`health`、`conditions`）。

### 7.2 pack 私有状态（`state.pack`）

- 存在存档的模块槽 `modules["mechanics"][plugin_id][contribution_id]` 中，包含 `schema_version: 1`、`state_schema_version`、`digest` 与 `scopes`；不需要修改存档顶层 schema，旧存档缺槽即空状态（槽保持惰性，不随对局创建而物化）。
- `modules["mechanics"]` 顶层保留两个内部键：`__round_budget__`（跨贡献回合计费）与回合进行中的临时 `__round_before__`（回合开始镜像；提交时移入日志条目 `mechanics_state`）。`INSTANCE_RESET` 清空整槽，`ROUND_ABORT` / `ROUND_REWIND_RESTORE` 恢复回合开始前状态，避免重开后残留或回滚后幽灵重放。
- v1 作用域：`game` 与 `actor:<canonical_id>`。
- 响应中的 `state` 是 `{"scope": "<scope>", "value": <json>}` 数组，每项**整值替换**该作用域；`"value": null` 清空该作用域；同一作用域在一次响应中最多出现一次。
- 上限：单作用域 canonical JSON ≤ 64 KiB，每个贡献每局总计 ≤ 256 KiB；超限报 `mechanics_state_too_large`。
- 宿主按作用域重算摘要；槽损坏或摘要不符 fail closed。已存状态与 manifest 的 `state_schema_version` 不一致报 `mechanics_state_version_mismatch`——v1 没有迁移 hook，已有存档请保持版本稳定。
- 只读 hook 永不写 pack 状态。

## 8. Effect 信封

effect 会先按所属规则集的启用矩阵校验；任一条失败整批拒绝（`mechanics_effect_rejected`），未启用或未知的 op 报 `mechanics_effect_unsupported`。每个 effect 形如 `{"op", "target", ...}`，`target` 使用 ContentRef 语法（裸 `kind:id` 或 `{"source", "kind", "id"}`）；未知字段会被拒绝。

17 个 effect 名称构成规则中立的词表。`core:dnd2024` 在 v1 启用的子集为：

| `op` | 字段 | 语义 |
|---|---|---|
| `deal_damage` | `amount`（1..1000000），可选 `damage_type`（snake_case） | 若给出 `damage_type` 且目标为携带防御列表的敌人记录，按免疫 → 抗性（减半向下取整）→ 易伤（翻倍）调整伤害；随后先扣 `temp_hp`，再扣 HP（下限 0）；HP 归 0 时添加 `unconscious`（玩家/伙伴）或 `defeated`（其它角色）。 |
| `heal` | `amount`（1..1000000） | HP 不超过 `max_hp`；从 0 恢复时清除 `unconscious`/`stable` 并重置死亡豁免。 |
| `apply_condition` | `condition`（已知 dnd2024 条件），可选 `duration_rounds`（1..1000） | 写入条件条目（`turns_remaining` 取 `duration_rounds`）。 |
| `remove_condition` | `condition` | 移除条件条目。 |
| `add_resource` | `resource`、`amount`（1..1000000） | 增加职业/物种资源池，夹取到 `maximum`。 |
| `consume_resource` | `resource`、`amount` | 扣减资源池，下限 0。 |
| `restore_resource` | `resource`、`amount`（仅校验形状） | 资源池回满至 `maximum`。 |

5 个规则集绑定 op（`force_save`、`make_attack`、`set_concentration`、`grant_action`、`grant_reaction`）在 v1 未启用；其余中性 op（`grant_proficiency`、`grant_language`、`grant_item`、`modify_ability`、`modify_derived_stat`）也未启用。目标必须解析为可写角色（`player`、`companion`、`summon`、`npc`、`monster`、`enemy`）；未知目标或资源池会拒绝整批。条件元数据标记 `source: "mechanics"`；effect 溯源保存在持久化的动作记录中。当前 applier 直接写入 dnd2024 的权威 canonical 容器（HP/条件/资源池），**尚未**接入完整战斗 reducer 流程（专注检定、死亡豁免、巨额伤害、物种保命、战斗事件账本等暂不触发）——这是 L3 的已知缺口，不静默假映射。

## 9. RNG

- 唯一允许的 import：`(import "df" "rng_i32" (func (param i32 i32) (result i32)))`，且仅当 `capabilities` 含 `rng`；其它任何 import 在链接期以 `mechanics_import_forbidden` 失败。
- 参数：`stream` ∈ `[1, 16]`、`sides` ∈ `[2, 1000]`；返回值 ∈ `[1, sides]`；非法参数报 `mechanics_guest_error`；单次调用最多 1024 次抽取。
- 每次抽取记录为 `{"stream", "sides", "value", "counter"}`（`counter` 为本次调用内的序号），回执随动作记录持久化。
- 种子：写 hook 从本局运行种子（`dice.seed`，首次使用时生成并持久化）派生；只读 hook 不写状态，优先使用已有种子，否则用游戏配置的 seed code，再否则用 run id。供应器为 HMAC-SHA256 拒绝采样，同一种子、作用域与参数跨进程得到相同结果。
- 重放不再抽取：同一动作重放返回已记录结果；guest 请求的参数或次数与回执不一致时报 `mechanics_rng_mismatch`。

## 10. 预算与上限

- **单次调用**（宿主常量，manifest 可调低）：默认 `fuel_per_call = 10,000,000`、`timeout_ms = 250`；fuel 由执行消耗，墙钟由 epoch 中断强制。
- **聚合预算**（宿主强制，由场景基准回填）：

| 层级 | 最大计费调用数 | 最大 fuel | 最大墙钟 |
|---|---|---|---|
| 单个动作（`resolve` / `on_event`） | 8 | 10,000,000 | 500 ms |
| 单个回合（回合号变化时清零） | 64 | 40,000,000 | 4000 ms |

- 回合计数跨贡献聚合（`modules["mechanics"]["__round_budget__"]`），单个动作计数按贡献 + `action_id` 记录；执行 guest 之前先做预检，已超限直接拒绝且不启动 WASM，并把本次调用的 fuel/墙钟上限收紧到剩余额度。调用数或 fuel 超限映射为 `mechanics_fuel_exhausted`，墙钟超限映射为 `mechanics_timeout`。
- 失败调用虽回滚业务状态，但宿主把已消耗的 fuel/墙钟补记入回合预算（仅预算计数，不写 pack state/动作记录），防止“耗尽 fuel 后返回非法 effect”永久绕过上限。
- 只读 hook（`derive`、`available_actions`）只受单次调用限制，不写预算计数与动作记录。

## 11. 幂等、重放与事务

- `action_id` 匹配 `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$`，`resolve` 与 `on_event` 必填（事件按上式派生）。
- 请求摘要覆盖 hook、插件/贡献 id、actor 引用、action id、回合号、turn 序号与 `input`，不包含易变游戏状态。相同 `action_id` 携带不同请求时报 `mechanics_payload_invalid`。
- 相同摘要的重复请求直接返回已记录的 `response`、`effects`、`rng_receipts` 与 `state_digest`，不重跑 guest。已确认结果存于槽内的 `actions`（最多 256 条，且总 canonical JSON ≤ 4 MiB；超限按 FIFO 淘汰最早记录，单条超限报 `mechanics_payload_too_large`）。
- 所有写 hook 都在 staged transaction 内执行：调用 guest → 校验信封/effect/state → 聚合预算检查 → 在 staged 副本上应用 effect、写 pack state/记录/预算 → 栅栏发布。任一步失败整笔回滚，活实例与存档保持原状。

## 12. 诊断码

运行时闭集共 18 个：

| 码 | 触发 |
|---|---|
| `mechanics_unsupported_api_version` | `api_version != 1` |
| `mechanics_unknown_hook` | hook 名不在闭集或重复 |
| `mechanics_unknown_capability` | capability 不在 `{rng, state}` |
| `mechanics_entry_missing` | 入口缺失、越界或不是 `.wasm` |
| `mechanics_digest_mismatch` | 文件字节与 `sha256` 不符 |
| `mechanics_host_unavailable` | 未安装可选依赖 `wasmtime` |
| `mechanics_import_forbidden` | 链接期 import 不在白名单 |
| `mechanics_payload_invalid` | canonical JSON、信封、hook 字段非法或请求冲突 |
| `mechanics_payload_too_large` | 输入、输出、模块或内存超限 |
| `mechanics_payload_float_forbidden` | 载荷出现浮点字面量 |
| `mechanics_fuel_exhausted` | 单次或聚合 fuel/调用数超限 |
| `mechanics_timeout` | 单次或聚合墙钟超限 |
| `mechanics_guest_error` | trap、模块/导出非法或 guest 错误信封 |
| `mechanics_rng_mismatch` | 重放参数/次数与回执不符 |
| `mechanics_effect_unsupported` | effect op 未启用 |
| `mechanics_effect_rejected` | effect 字段、目标或不变量校验失败 |
| `mechanics_state_too_large` | pack state 超 64 KiB/作用域或 256 KiB/贡献 |
| `mechanics_state_version_mismatch` | 已存状态版本与 manifest 不符 |

两个启用闸门码（`mechanics_enable_confirmation_required`、`mechanics_host_unavailable`）属于插件配置流程，不在这张运行时表中。

## 13. 宿主如何暴露结果

- 玩法与动作列表响应新增两个 additive 字段（旧字段不变）：`mechanics_derived`（`<pack_ns>.<key>` 到值的映射）与 `mechanics_actions`（§6.2 的动作条目列表）。
- 玩家以普通 intent 提交机制动作：`{"type": "mechanics.action", "action": "<pack_ns>.<name>", "action_id": "...", "params": {...}}`；它走与其它 intent 相同的权威写入路径与响应信封，`result` 携带 `action_id` 与 `mechanics` 对象（`pack_ns`、`state_digest`、`effects`、`view`、`replayed`）；其中 `view` 本期固定为 `null`——原始 guest 视图不满足可见性裁剪与动作再鉴权，统一由 `GET /api/games/{game_key}/views` 投影经过校验的声明式视图。
- 诊断以结构化记录写入服务端日志（`code`、`hook`、`plugin_id`、`contribution_id`、`action_id`、`detail`）；失败不改变旧结算结果，各贡献相互隔离。
- 游戏内声明式视图投影：`GET /api/games/{game_key}/views?surface=&language=` 返回当前查看者的 `surfaces`（已安装模组的静态 `views` 贡献 + §6.5 的机制 `view`，按表面与 `view_id` 排序）与 `diagnostics`；每个表面含 `surface`、`view_id`、`target`、`root` 与 `diagnostics`。该接口只读，不写状态；按钮提交仍走正式 intent 路由并再次鉴权。

## 14. 示例包与工具

`plugins/examples/mechanics-demo/` 是全合成示例，覆盖全部四个 hook：`derive` 返回一个键、`available_actions` 提供一个动作、`resolve` 抽取一次 RNG 并返回一条 effect 与一次状态写入、`on_event` 写状态。目录内含 `plugin.json`、`config.schema.json`、`mechanics/demo.wasm`、`mechanics/src/demo.wat`、`mechanics/build.py` 与中英文 README。

```bash
python scripts/validate_content_module.py plugins/examples/mechanics-demo --json
python plugins/examples/mechanics-demo/mechanics/build.py          # 重建核对（需要 wasmtime）
python scripts/bench_mechanics_scene.py                            # 信息性场景基准（需要 wasmtime）
```

基准在示例包上运行三个合成场景（4 人 3 回合战斗、4 角色建卡预览、单个回合），输出 hook 调用次数、fuel 与墙钟，§10 的聚合默认值由它回填。

## 15. v1 不包含

- 没有 `migrate` hook、状态迁移、额外 hook、额外 capability、额外作用域或额外 import。
- 没有呈现渲染契约：`view` 只是给未来声明式呈现层预留的 additive 数据；包代码不在浏览器运行。
- 没有市场签名/审核流程、跨包机制调用、按物品或场景的 state 作用域。
