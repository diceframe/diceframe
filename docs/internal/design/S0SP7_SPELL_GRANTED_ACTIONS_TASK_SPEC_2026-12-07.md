# S0-SP7：法术授予的动作（`repeat_spell`）

状态：开工中（2026-12-07）
缺口：GAP-58（`vampiric_touch` 的「每回合用魔法动作再做一次」）
前置：#1053 / #1057 / #1058（栈式）。基线 `ed0c9ce1f`。

## §1 归属判据

「法术授予一个动作」不属于 `escape` / `stand_up` 那一族 bespoke 条件动作，也不属于新的专用意图。
它属于仓库已有的 capability 通道 —— 判据是可核对的，不是偏好：

| 问题 | 答案 | 证据 |
|---|---|---|
| 动作由谁授予 | 当前活着的法术实例（专注） | `reducer_conditions._reduce_concentration_started` 存 `spell_ref` + `target_ids` |
| 授予的声明写在哪 | `spell_effects` 的 `repeat` 键 | 与 `concentration` / `save_repeat` 同层，装载期校验 |
| 谁回答「现在能不能用」 | `availability._available_class_capabilities` | 与职业能力同一张候选表 |
| 谁做提交校验 | `validation` 的 capability 分支 | `KIND_HANDLERS[kind].validate / validate_available` |
| 谁做结算 | `resolution._class_capability_events` | 扣费 → `KIND_HANDLERS[kind].resolve` 同一批事件 |
| 合法 kind 的判据 | `features/models.py` 的 `KIND_HANDLERS.get(kind)` | 注册表即闭集 |

也就是说：**法术是 capability 的第二个来源，不是第二套通道**。

## §2 开工前实测（都是本分支上的实数）

- `validation.py` 1718 行，基线 1619 + 100 = 1719 → 余量 **1**。
- `resolution.py` 1959 行，基线 1862 + 100 = 1962 → 余量 **3**。
- `spell_resolution.py` 1588 行，基线 1508 + 100 = 1608 → 余量 **20**。
- `availability.py` 1620 行，基线 1608 + 100 = 1708 → 余量 88。
- `features/resolver.py` 1978 行，基线 1958 + 100 = 2058 → 余量 80。
- `view.py` 1382 行，无体积基线记录（未到 1500）。
- `features/kinds.py` 226 行。
- `INTENT_TYPES` 34 条里没有 `drop`（GAP-73），也没有「repeat spell」——后者的入口是
  `capability_id`，不是新的意图类型。
- `_spell_events(instance, combat, intent, rng)` 是唯一的施法结算入口（`spell_resolution.py:772`），
  被 `engine.py:373` 与 `reaction_spells.py` 三处调用。
- `reducer_conditions.py:194` 只对 `player` / `companion` 写专注实例 —— 敌人施法者**没有**专注记录，
  所以本片的能力来源天然只覆盖玩家侧与同伴。这是既有边界，不是本片新造的（登记在 §6）。

## §3 设计决定

### 3.1 声明：`spell_effects` 加两个键

```json
"vampiric_touch": {
  "mode": "spell_attack", "damage": "3d6", "damage_type": "necrotic",
  "range": 5, "upcast_damage": "1d6",
  "concentration": true, "duration_rounds": 10,
  "heal_self_fraction": 0.5,
  "repeat": {"cost": "action"}
}
```

- `repeat` 归 **upkeep**（回答「法术活着时你能做什么」），与 `concentration` 同层；
  `heal_self_fraction` 归 **damage**（它只随一次伤害发生，不独立成项）。
- `repeat.cost` 用 `action`：2024 的 "Magic action" 占的就是 Action 槽
  （`ACTION_COSTS = {"action", "bonus_action"}`，`_pay_cost` 发 `dnd2024.action.spent`）。
- `range: 5` 是触及。`srd_spells.json` 的 `"Self"` 只回答 Distant Spell 能不能拉长
  （`_spell_effective_range` 按 `range_text` 判），与触及距离不是同一个数。

### 3.2 来源：专注实例，不改角色卡形状

`_reduce_concentration_started` 已经把实例写在角色对象上
（`concentration_holder(canonical_actor_character(...))["concentration"]`），
而 `_player_view`（`view.py:662`）已经把它投影进 actor 视图。

因此本片**不新增**任何角色字段：授予的动作在读取时从 `actor["concentration"]` 合成，
专注结束就消失。要更干净（把专注整体搬出角色对象）是另一片的事，不夹带。

### 3.3 识别：`_declared_capability(actor, capability_id)` 一个入口

`declared_capability` 有 5 个调用点，其中 4 个会收到 `spell_repeat:*`：

```python
capability = self._declared_capability(actor, capability_id)   # combat 侧包装
```

包装先问特性目录，再问法术来源。这样**校验、结算、投影问的是同一个谓词**，
伪造 `capability_id` 在两边都得到 `None`。

行数账：`validation.py:1376` 与 `resolution.py:1418` 原来是三行调用，
改成一行后**各减 2 行** —— 这是本片唯一能让两个贴线文件退让的做法。

### 3.4 结算：`_spell_events(..., repeat=True)`，抑制四处副作用

`repeat` 不是一次新施法，所以必须跳过：

1. `_spell_cost_events`（不扣法术位）；
2. `concentration` 块（不结束、不重开专注）；
3. `_spell_end_trigger_events(actor, "spell_cast")`（不触发「施法即结束」）；
4. `dnd2024.spell.cast` → 改发 `dnd2024.spell.repeated`。

`metamagic` 自然为空（repeat 的 intent 不带 `metamagic`，`_metamagic_events` 对空返回 `[], effect, None`）。

### 3.5 自愈：按**实际造成的伤害**减半

`resource.changed {resource: "hp", target_id: 施法者, healing: true}`，
`heal = floor(damage * fraction)`，`damage` 是本次命中的实际伤害（含重击翻倍、含抗性调整）。
不重新掷骰：原文是 "equal to half the amount of Necrotic damage dealt"，不是新骰。

### 3.6 被否的方案

| 方案 | 否决理由 |
|---|---|
| 抄 `escape` / `stand_up` | 它们是 bespoke：条件注册表声明 + 三个读者共用。抄 = 第三个专用意图 + 第三个 handler，而 `validation.py` 余量 1 行、`resolution.py` 余量 3 行。 |
| 把 `escape` / `stand_up` 并进 capability | 没有重复可消（声明只有一份），且会让依赖方向反过来：`features/` 不 import 战斗引擎，而挣脱要掷检定。 |
| 在 `features/resolver.py` 里注入「法术声明提供者」 | resolver 只有 class feature 目录，读 `spell_effects` 就得让 features 依赖 combat 包的内容数据；注入回调又破坏它「不持有运行时状态」的边界。 |
| 直接复用 `_spell_events` 不加抑制 | 会重扣一个法术位、把专注实例结束重开（发 `concentration.ended {new_concentration_spell}`），并把「施法」事件再说一遍。 |
| 给 `repeat` 单独开一个意图类型 | 意图闭集已有 capability；再加一个就要在 `INTENT_TYPES`、`primitives`、`validation`、`resolution` 四处分派，正是「同一语义两条入口」。 |
| 让 `heal_self_fraction` 走 `healing` 模式 | `healing` 模式是「掷 healing 骰」，而这条法术的恢复量由伤害派生；塞进去要改 `spell_formula_node` 的输入语义。 |

## §4 验收

1. 施放 `vampiric_touch` 命中后：目标掉 3d6，施法者恢复「实际伤害的一半」。
2. 同一回合第二次重做 → 拒绝（Action 已花）。
3. 下一回合重做 → 允许；可以换目标，也可以打同一个。
4. 重做打超出 5 尺的目标 → 拒绝。
5. 专注结束 / 法术到期 → 能力消失（`_declared_capability` 返回 `None`，再提交即「未知能力」）。
6. 重做**不扣**法术位，**不发**新的 `concentration.started` / `spell.cast`。
7. 重击：伤害翻倍后减半（自愈跟随实际伤害，不跟随骰面）。
8. 装载期拒绝五条：`repeat.cost` 非法 / `repeat` 出现在非 `spell_attack` / `repeat` 没有 `range` /
   `heal_self_fraction` 没有伤害 / `heal_self_fraction` 越界。
9. 投影：施法者的 capability 候选里出现 `spell_repeat:vampiric_touch`，成本显示为 Action，
   且**带一份候选目标表**（除自己以外的活物）——只给标志不给表，按钮仍然点不动。
10. 特性声明 `repeat_spell` 在装载期即被拒（不是运行时报 400）。

## §5 本片点亮的法术

- `vampiric_touch`（L3，necromancy）—— 唯一一条「重做一次 `spell_attack`」形状。
- 同族但**不**在本片（形状不同，见 §6）：`call_lightning` / `sunbeam`（重放区域）、
  `spiritual_weapon` / `arcane_sword` / `flaming_sphere` / `moonbeam`（可移动的召唤物/区域）。

## §6 不做（明确边界）

- **敌人施法者的专注实例**（`reducer_conditions.py:194` 只写 player/companion）。
  本片的能力来源因此只覆盖玩家侧与同伴。要补就得先决定敌人专注的存储位置，与 GAP-69 同族。
- `heat_metal`（GAP-72 的物件前提 + GAP-73 的 `drop` 意图）。
- 区域重放与召唤物移动（需要「再放一次区域」「可移动的召唤物」两个原语）。
- 法术对角色卡的新字段：一个也不加。
- 把专注搬出角色对象：另一片。

## §7 风险

- **`_spell_events` 的抑制点可能漏**：四处（成本、专注、结束触发、cast 事件）都在同一函数内，
  漏一处就是「重做一次法术位少一个」或「专注被重开」。测试必须逐条钉住，不能只看「打中了」。
- **`_declared_capability` 的 4 处替换是横切改动**：`availability` 的两处传的是 `actor`（不是
  `_feature_character(actor)`），要确认内部重新投影不会读到不同的角色切片。
- **`repeat` 的 `cost` 只支持 action / bonus_action**：未来要「反应」或「免费」时，
  这条闭集必须先扩，不能靠默认值静默降级。
- **触及判定用的是 `_distance`**：棋盘上是切比雪夫，theater 上是一维。两者都只回答「够不够得到」，
  不需要新的几何。

## §8 执行记录

### 8.1 落地清单

| 文件 | 净变化 | 干什么 |
|---|---|---|
| `combat/spell_repeat.py`（新） | 294 行 | 来源、单一谓词、投影、自愈事件、两个 handler 体 |
| `features/kinds.py` | 226 → 270 | `repeat_spell` 注册 + 两个转发 + `KindHandler.spell_only` |
| `features/models.py` | +13 | 装载期拒绝 `spell_only`；`CombatCapabilityView.requires_target` |
| `combat/spell_resolution.py` | 1606 → 1626 → **1569** | `repeat=` 四处门控；命中后派发自愈；`_obscuring_zone_event` 的构造半搬去 `area_settlement`（见 8.3-5） |
| `combat/area_settlement.py` | 963 → 1034 | 接收搬来的 `zone_created_event`（原 `_obscuring_zone_event` 的构造半） |
| `combat/catalog.py` | 1037 → 1045 | `_validate_repeat` / `_validate_heal_self_fraction` |
| `combat/effect_items.py` | +13 | `repeat` 进 `UPKEEP`/`LIFETIME`，`heal_self_fraction` 进 `PAYLOAD` |
| `combat/availability.py` | 1608 → 1660 | 两个来源合并成一张候选表；两处谓词替换；`_capability_targets` 按行的两种标志给候选 |
| `combat/validation.py` / `resolution.py` / `validation_choices.py` | 各 ±0～2 | 谓词替换（共 3 处） |
| `templates/.../srd_combat_core.json` | +1 行 | `vampiric_touch` |
| `pyproject.toml` | +1 行 | mypy 逐文件清单加新模块 |
| `tests/.../test_dnd2024_spell_repeat.py`（新） | 12 条 | 见 §4 |
| `tests/.../test_dnd2024_effect_items.py` | +4 行 | 新字段归入既有维度 |
| `tests/.../test_dnd2024_class_features.py` | +21 行 | `spell_only` 的装载期拒绝 |

### 8.2 子代理独立审核

必修 3 条、建议 4 条，逐条处置（**没有一条是"不予采纳"**）：

| # | 审核意见 | 处置 |
|---|---|---|
| R1 | `requires_hostile_target=False` 让前端拿不到 `targets`，按钮在客户端不可用 | 加 `CombatCapabilityView.requires_target`，`to_dict` 取两者的或。**第一版只修了字段**：复跑时读前端才发现在 `useCapabilityDock.ts` 里，`targets` 是从"带 `requires_target` 的那一行"取的，而服务端只在 `requires_hostile_target` 为真时才下发 `targets` —— 字段改了，列表还是空的，按钮仍然点不动。第二版把候选提供者抽成 `_capability_targets`（敌对 → 原 `_hostile_targets`；只要目标 → 除自己以外的活物），投影在两种标志任一为真时都调它 |
| R2 | `include_unavailable` 被忽略，Action 已花的回合仍摆出该行 | `views()` 增参并真的按它过滤；新增用例 `test_a_spent_action_hides_the_row…` |
| R3 | `spell_repeat.py` 读 `intent["target_id"]` = 新耦合债务 | 读意图键挪回 `features/kinds.py`，作为 `target_id` 参数传下；`spell_repeat.py` 不再出现意图键 |
| S4 | 第 5 处谓词 `validation_choices.py:92` 未换 | 已换。这条其实是必修复制品：三选一槽位对它静默失效（"面板能看见、规则问不到"） |
| S5 | `_validate_repeat` 不要求 `range` | 已加。没有 `range` 触及判定被跳过，场上任何生物都像够得着 |
| S6 | `action.effect_id` 无人读 | 已删 |
| S7 | 特性可以声明 `repeat_spell`，装载成功、运行时 400 | `KindHandler.spell_only` 装载期拒绝；`test_dnd2024_class_features.py` 精确断言错误串 |

R1/R2/S7 原本只是改代码、没有用例钉住——**补了三条**，否则审核修的缺陷下一片能原样退回去。

### 8.3 与任务书的偏差

1. **谓词替换点是 5 处，不是 4 处**。§7 把 `availability` 的两处、`validation`、`resolution` 数成 4 处，漏了 `validation_choices._intent_choice`——它回答的是"这个能力占哪个三选一槽位"，也是同一语义。审核抓到。
2. **`CombatCapabilityView` 多了一个字段**。这是全仓库共用的视图类型，不是本片私有的；`requires_target` 的语义从"等于 `requires_hostile_target`"变成"两者取或"。现有 35+ 个 kind 的行为不变（它们的 `requires_hostile_target` 仍单独决定旧值），但这是跨片契约上的改动，下一片要留意。
3. **`KindHandler` 从纯分派表多带了装载期约束**（`spell_only`）。理由写在注释里：不这么写，"声明成功、运行时拒绝"就是 #905 的形状。
4. **两处体积贴顶**：`validation.py` 1719 = 基线 1619 + 100，`spell_resolution.py` 一度 1608 = 基线 1508 + 100，**都正好是上限**。靠"三行调用换一行包装"与压缩 docstring 落回来的。下一片要动这两个文件，必须先涨基线或先拆文件，没有第三种选择。
5. **分支基座是旧 main，本地门禁因此"假绿"了体积棘轮**。本片开工时 `ed0c9ce1f`（`spell_resolution.py` 1588 行），CI 跑的是 `pull_request` 的 **merge commit**：main 已走到 `2dcaa2dc8`（同文件 1606 行，Barkskin/splash 那批），`1588 + 18(main) + 20(本片) = 1626`，超上限 1608。本地 `origin/main..HEAD` 只显示 3 个提交、`git log` 看着"就在 main 上"，都不足以证明基座是最新的——**要判这个只能看 `git merge-base HEAD origin/main` 是否等于 `origin/main`**。
6. **为了回到棘轮内，必须搬走一段既有代码，不是再压一遍格式**。main 自己只剩 2 行余量（1606/1608），本片要 +20，压注释这条路上限是负的。搬走的是 `_obscuring_zone_event` 的**构造半**（70 行），落点为 `area_settlement.py::zone_created_event`——同一个读者群（区域几何/区域结算），且该文件不在棘轮基线里。`spell_resolution` 只留 12 行转发。净效果：相对 main **-37 行**，余量从 2 行回到 39 行。

### 8.4 只看门禁才现形的缺陷

1. **耦合基线**：`tests/architecture` 报 `DependencyDebt(path='…/spell_repeat.py', kind='intent_switch', target='target_id')`。设计时我把"读 target_id"当成结算层的自然做法；仓库把它记成债务（意图键的名字属于声明层）。审核独立抓到同一条 —— 两个读者、同一个结论。
2. **体积棘轮**：`spell_resolution.py` 首版 docstring 占 8 行 → 1612 > 1608。`ruff` 与 `mypy` 都不报这件事。
3. **归一白名单**：`test_every_produced_spell_item_is_a_legal_v2_item` 报 `effect item upkeep has unknown field(s): repeat`。新字段要同时进 `UPKEEP_FIELDS` 与 `SPELL_LIFETIME_FIELDS`——只加一处会**静默丢字段**，不改的那一处不报错。
4. **新守卫会弄红自己的用例**：加了 `range` 守卫后 `test_the_declaration_is_refused_at_load_time` 红，因为用例自己的输入没给 `range`。"新守卫没生效"与"用例过期"在输出上长得一样，得看错误串分辨。
5. **"照审核改了"不等于"改对了"**：R1 第一版按意见加了 `requires_target` 字段、`to_dict` 也改了，测试断言 `(True, False)` 全绿——但前端是从**带这个标志的那一行**上取 `targets`，而服务端只在 `requires_hostile_target` 时下发 `targets`。绿灯成立，按钮仍然点不动。修这种"两个消费者各读一半"的缺陷，必须沿着消费者的读法走一遍（`useCapabilityDock.ts:32` 的 `find(item => item.requires_target)?.targets`），不能只看自己这一侧的出参。
6. **新模块会把 import 环撑大**：搬代码的第一版新建了 `spell_zones.py`，它被 `spell_resolution`（环内）导入、又导入 `area_settlement`（环内）——三方互相可达，于是这个模块被**吸进**了那个大 SCC，`test_architecture_audit_cycle_allowlist_matches_every_observed_scc` 的精确比对当场红。SCC 是成员集合相等，不是"边数不变"。第二版又试过改 `from . import spatial` 为 `from .spatial import ...` 绕开包节点，仍然红：**只要新节点同时被环内模块导入、且导入环内模块，它就在环里**。最终放进环内已有的 `area_settlement.py`，SCC 成员不变才绿。
7. **意图键的搬家会变成"新增债务"**：第一版把 `intent.get("intent_id")` 一起搬进新模块，`test_combat_feature_coupling_matches_shrink_only_baseline` 报 `area_settlement` 上新增 `intent_switch/intent_id`。shrink-only 的意思是"位置变了也算新增"——旧条目消失是允许的，新条目出现不允许。所以 `zone_id` 由 `spell_resolution` 侧用已登记的 `intent_id` 债务算好再传下去，搬走的函数**一个意图键都不读**。这与审核 R3 给的那条同源：意图键名属于声明层，不该跟函数一起漂。

### 8.5 未决

- 敌人施法者的专注实例（§6 第一条）：本片的能力来源只覆盖玩家侧与同伴。
- `heat_metal` → GAP-72（物件前提无裁定入口）/ GAP-73（无 `drop` 意图）。
- 区域重放、可移动召唤物：需要两个新原语。
- `repeat.cost` 闭集只有 `action` / `bonus_action`；要支持反应或免费必须显式改 `REPEAT_COSTS`，不靠默认值降级。
- 单文件体积贴顶（8.3-4）。
- **面板连通性没有端到端覆盖**。用例钉住的是"行上两个标志 + 候选提供者"，不是"`available_intents` 真的把这一行连同 `targets` 交给客户端"。原因是本片夹具里的施法者是同伴，而**实测同伴回合根本没有动作投影**：`_set_turn(MIRA)` 之后 `available_intents(instance, "gm" / "companion:mira" / "player:gm")` 三种视角都只拿到 `combat.message`（同伴由 `_allied_automatic_intent` 自动运行，不走面板）。真正走面板的是玩家施法者，而本夹具没有。要给这条补端到端，先得有一个"玩家施法者 + 专注"的夹具——那是另一片的事。
- **AI 侧不产生 `class_capability` 意图**（`grep` 只有投影与两个消费者，没有第三个生产者）。所以这条法术的重做对托管玩家与同伴 AI **不会被主动使用**；"点亮"在生产里只对真人玩家那一侧生效。这不是本片引入的限制（所有 capability 都一样），但把它当"AI 也会用"来理解会高估收益。

### 8.6 门禁实数

| 门禁 | 结果 |
|---|---|
| `ruff check src/ tests/` | All checks passed |
| `mypy`（177 files） | Success: no issues found |
| `pytest tests/rulesets/test_dnd2024_spell_repeat.py tests/…effect_items.py tests/…class_features.py` | 145 passed（2m05s） |
| `pytest tests/architecture`（全量） | **204 passed**（10m28s） |
| `pytest tests/rulesets -q -n 6 --dist loadfile` | **4384 passed / 0 failed**（46m41s） |

**上一轮那 1 条既有红消失了**：`test_forceful_follow_move_refuses_the_wrong_direction_and_extra_distance`
在 rebase 到 `2dcaa2dc8` 之后通过——它由地形那笔带进来的符号 bug 已被 main 上的修复覆盖。所以本轮
「0 failed」不是"红被藏起来了"，是那条真没了。

用例总数从 4211 变成 4384，差额来自 main 在 `ed0c9ce1f..2dcaa2dc8` 之间新增的测试，加上本片 12 条。

### 8.7 CI 那一轮（第一版推送）

PR #1066 首轮 `Backend tests (1/3)` 红，唯一失败是
`test_known_size_hotspots_do_not_grow`：`spell_resolution.py is 1626 lines`。
本地当时绿，因为**本地基座与 CI 的 merge commit 不是同一个东西**（见 8.3-5）。其余 7 个 job
全绿，`Backend tests` 汇总 job 只是条件失败（`backend result: failure`），没有第二条真红。

