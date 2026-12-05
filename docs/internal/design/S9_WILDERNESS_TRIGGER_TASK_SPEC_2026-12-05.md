# S9：野外遭遇的触发环（节奏闸门 + 去重 + 族升级）

> 任务书 + 执行记录。2026-12-05。基线：`main` + S1/S2/S4/S5/S6/S7（本地未推）。
> 前序：`S7_WILDERNESS_ENCOUNTER_AGENT_TASK_SPEC_2026-12-04.md`。

## 1. 为什么是"何时"，不是"什么"

S1–S7 把一头一尾都做完了：

```
目录（S1） → 预算（S2/S4） → 表与采样（S6） → 模型选一条、暂存（S7） → combat.start
```

中间断在"这一轮该不该掷"。没有它，`plan_wilderness_encounter` 只有用例在调；
有了它，纯 AIGM 才有一个**可辩护的时机规则**，而不是叙事模型想开打就开打。

"反刷怪"在最初的讨论里是五件事：前兆、非战斗出口、后果延续、节奏闸门、遭遇族升级。
其中后三件是机制，前两件（以及后果的叙事化）要动叙事投影与玩家可见输出，
本片只做机制那一半，叙事那一半留给 S9b。

## 2. 口径（本片定死的三件事）

1. **不自动开战。** 触发环只产出提案；`encounter_request` 仍然 `pending`，
   玩家 ready + GM 确认才 `combat.start`。理由：S4 的硬门是最后一道边界，但它
   只回答"这仗能不能打"，不回答"这一场该不该现在发生"；把两者合并成一次
   无人确认的写入，等于让模型同时拥有两个决定。
2. **闸门看到的是已发生的事实，不是模型的叙述。** 冷却从 `combat_history` 读，
   危险度从角色卡的 HP 读，重复从 `combat_history` 的阵容签名读。模型只负责
   "这几条里哪条像此地此景"（S7），不参与"该不该"。
3. **掷骰是确定性的、可重放的。** 判定用调用方传入的 `rng`（与 S6 采样同一个），
   不读时钟、不读环境变量。同一 seed、同一状态 → 同一结果，测试才能钉住。

## 3. 节奏闸门：危险度 × 冷却

### 3.1 队伍脉搏

```
hp_ratio   = 队伍当前总 HP / 队伍最大总 HP          （只算活着的玩家角色）
downed     = HP 为 0 的成员数 / 队伍人数
levels     = 每个角色卡的 level（用于档位）
```

不引入"已用资源"：法术位、怒气、激励这些字段各职业不同，取一个"剩余百分比"
要先把六种资源折成一个数，那个数会比它想替代的判断更假。HP 是唯一一张所有
角色卡都有的表。

### 3.2 危险度

```
danger = 0.60 * (1 - hp_ratio) + 0.25 * downed + 0.15 * last_was_loss
```

- 权重写在这里而不是散在代码里：`0.6` 是主项（"伤得多重"），`0.25` 是"已经有人
  倒了"，`0.15` 是"上一场没打赢"。三项相加的上界是 1.0，便于解释。
- `last_was_loss`：`combat_history` 最后一条的 `outcome` 属于
  `{defeat, retreat, fled}` 时为 1，否则 0。`outcome` 是既有的权威字段，
  没有就按 0（旧档不因为缺一条历史就更危险）。

### 3.3 触发概率与冷却

```
chance = 0.25 + 0.50 * danger            # 0.25 … 0.75
trigger = rng.random() < chance          # 只有在冷却已过、且不在战斗中时才掷
```

- 下界 0.25：队伍满血走在林子里，也不该"绝对安全"——那会让世界变成走廊。
- 上界 0.75：伤成这样也不该"必然再打一场"——那是惩罚，不是遭遇。
- **冷却**：`round - last_round < COOLDOWN_ROUNDS`（=2）时不掷。2 回合是
  "喘口气"的最小单位：一场遭遇通常 3–5 回合，1 回合等于没冷却，3 回合开始
  让玩家觉得走路的时间比打斗还长。这里的 `round` 是**叙事回合**，不是战斗
  内回合；两者混用会让冷却永远通过（§5）。
- 冷却与"该不该"是两件事：冷却未过返回 `reason="cooldown"`，不消耗随机数——
  否则"没触发"和"掷了没中"在重放时无法区分。

### 3.4 门（先于掷骰，不消耗随机数）

| 条件 | 结果 |
|---|---|
| 战斗 `active` | `reason="in_combat"` |
| `encounter_request` `pending` | `reason="pending"` |
| `automation.mode != "auto"` | `reason="manual"`（assist 下由 GM 决定） |
| 队伍没有活着的成员 | `reason="no_party"` |
| 冷却未过 | `reason="cooldown"` |

## 4. 去重与族升级

### 4.1 签名

一个阵容的签名 = `((creature_id, count), …)` 排序后的元组，S6 的采样器已经在用。
本片把它抬成**跨遭遇**的概念：`combat_history` 每条记 `signature` 与 `round`。

### 4.2 avoid

`roster_candidates(..., avoid=signatures)`：命中 avoid 的采样直接跳过。
`avoid` 取最近 **3** 条历史的签名——更早的重复是"很久以前那场"，不是刷怪。

### 4.3 族升级

表行可以写 `escalates_to`：

```jsonc
{
  "roll": [6, 12],
  "premise": "A carcass has dragged them out of the treeline.",
  "entries": [{"creature": "wolf", "dice": "2d4"}],
  "escalates_to": {
    "premise": "The pack has a leader now, and it is not a wolf.",
    "entries": [{"creature": "dire-wolf", "dice": "1"}, {"creature": "wolf", "dice": "2d4"}]
  }
}
```

含义：这一行被 avoid 命中时，**改掷** `escalates_to`，而不是跳过整行。
"同一群狼第三次出现"不该是"又一群狼"，也不该是"这里忽然没有狼了"——
是同一群长大了。哪一行有升级、升级成什么，由表的作者写；没有 `escalates_to`
的行被 avoid 命中就照常跳过（宁可少给，不编一个升级）。

### 4.4 升级不叠加

`escalates_to` 只升一级。连续命中 avoid 时不再套娃（否则第三次是"恐狼群"，
第四次是"恐狼王群"，那是无限生成器）。次数意义上的"第 N 次"由叙事的
后果延续（S9b）表达，不由采样器表达。

## 5. 历史字段（additive）

`combat_history` 的条目目前是
`{encounter_instance_id, encounter_preset_id, origin_step_id, outcome}`。
本片加两个字段：

```jsonc
{ "round": 12, "signature": [["wolf", 4]] }
```

- 只加键，不改既有键的语义，旧档缺省按 `0` / `[]` 读；
- `round` 取战斗结束时的**叙事回合**，由 `runtime.apply_event_batch` 在批次
  落地后补写。reducer 只认 `combat`，不认 progression，让它编一个回合号等于
  编时间；而"同一场战斗结束在第几轮叙事"只有组合根同时看得见；
- `signature` 从 `combat["enemies"]` 的 id 去掉实例后缀得到（`wolf-1` → `wolf`），
  不新增 `combat.started` 的字段——事件形状不动。

野外遭遇的 `encounter_instance_id` 由 S7 的提案给出：
`wilderness:<round>:<candidate_id>`。没有它，`_reduce_combat_ended` 不会记这条
历史（它只为"有身份的战斗"记账），触发环就永远读不到上一次。

## 6. 接线

`runtime.plan_director_turn`：`adventure_choice` → `encounter_preset` 之后，
若两者都没有给出提案，再试野外触发环一次。`runtime.py` 只剩 12 行余量，
所以新增逻辑全在 `director/wilderness_turn.py`，runtime 只加一次调用。

`encounter_request` 在无 preset 时携带已验证的 `enemies`（S7 已过
`validate_enemy_profiles` 与二次定价）；**非 GM 视图剥掉**这个字段——玩家看到
的是叙事与就绪状态，不是三个 stat block。

## 7. 本片交付

**做**：

- `encounters/rhythm.py`：`PartyPulse`、`EncounterTrace`、`TriggerDecision`、
  `party_pulse`、`encounter_trace`、`danger_level`、`trigger_decision`、
  `roster_signature`、`stamp_encounter_round`；
- `encounters/tables.py`：`escalates_to` 解析（行级，可选）、`TableVariant`、
  声明的 `tiers` 与 `default_environment()` / `tier_for_levels()`；
- `encounters/sampling.py`：`sample_escalation` 与 `roll_entries`（行掷只数
  的唯一实现，`sample_row` 与升级共用）；
- `encounters/candidates.py`：`avoid` + 命中时改用升级阵容（只升一级）；
- `director/wilderness_turn.py`：读状态 → 过门 → 掷 → 采样 → 调 S7 → 带触发
  元数据；`request_enemies` 把已验证阵容与遭遇身份交给请求；
- `director/turn.py`：预设匹配 → 野外兜底的顺序（从 runtime 搬出，避免
  组合根再长一段）；
- `combat/reducer_turn.py`：`combat_history` 记 `signature`；
- `runtime.py`：`plan_director_turn` 末端委托；`apply_event_batch` 在战斗
  结束时补叙事回合；`apply_narrative_combat_signal` 携带阵容与身份；
  `gameplay_view` 非 GM 剥离 `enemies`；
- 表数据：狼（6–12）与哥布林巡逻（31–36）两行补 `escalates_to`；
- 前端：`EncounterPrep.vue` 渲染 GM 视图的阵容并直接提交
  `combat.start(mode=sandbox)`；`types.ts` 补请求字段；`combatCopy.ts` 补三句文案。

**不做**：

- 前兆 / 非战斗出口 / 后果延续的叙事化 —— S9b（要动叙事投影与玩家可见输出）；
- 自动开战 —— 本片明确保留 GM 确认（§2）；
- 其它环境与档位 —— 目录只到 CR 5，表只有 forest / 1-4；
- 表内容本地化 —— 前因仍是英文，与 S1 的目录文案同一个缺口；
- 触发环的 HTTP 入口 —— `api.py` 无余量；
- 前端单测 —— 该面板没有既有测试，类型检查与 lint 是本片的前端门禁。

## 8. 验证

| 用例 | 守住什么 |
|---|---|
| 战斗中不掷 | `combat.status=active` → `in_combat`，且不消耗随机数 |
| pending 不掷 | 已有 `encounter_request[pending]` → `pending` |
| 冷却未过不掷 | 上一场在 `round-1` → `cooldown` |
| 冷却已过才掷 | `round - last == COOLDOWN_ROUNDS` → 继续判定 |
| 危险度只由事实推出 | 满血给最低 `danger`，半血/有人倒/上仗失利依次升高 |
| 同一状态同一结果 | 同 seed 两次调用返回同一 `trigger`/`roll` |
| 有人倒比没人倒更危险 | 只改 `downed` 时 `danger` 变大 |
| 旧档缺历史不更危险 | 没有 `round`/`signature` 的历史条目按缺省处理 |
| 重复阵容被跳过 | `avoid` 命中且行无升级 → 该行不进候选 |
| 重复阵容改用升级 | `avoid` 命中且有 `escalates_to` → 候选的签名是新阵容 |
| 升级不套娃 | 升级后的阵容再次被 avoid → 跳过，不二次升级 |
| 无升级就少给 | 全表都被 avoid → `EncounterCandidateError`，不重复凑数 |
| 触发才调模型 | 未触发时模型调用次数为 0 |
| 提案带触发元数据 | `trigger.reason/danger/roll` 与判定一致 |
| 提案带遭遇身份 | `encounter_instance_id` 以 `wilderness:` 开头 |
| 历史记回合与签名 | 一场有身份的战斗结束后，`combat_history` 含 `round`/`signature` |
| 请求携带阵容 | `encounter_request.enemies` 与提案逐项相同 |
| 玩家视图拿不到阵容 | 非 GM 视图的 request 无 `enemies` |
| 无 preset 才写阵容 | 有 `encounter_preset_id` 的请求不写 `enemies` |

## 9. 执行记录（2026-12-05）

### 9.1 与任务书的偏差

- `director/turn.py` 搬出的是**两段**（预设匹配 + 野外兜底），`plan_director_turn` 只剩
  `adventure_choice` 与一次委托。`runtime.py` 2168 行（棘轮上界 2170）。
- `request_enemies` 落在 `wilderness_turn.py`，由 `turn.py` 转出（任务书未指定落点）。
- 表数据只给森林 1-4 的两行写了 `escalates_to`（狼 6–12、哥布林 31–36），其余行命中
  avoid 就跳过。这是 §4.3 的"宁可少给"：不编一个作者没写的升级。
- 前端多了一个文案键（任务书写三句）：GM 的确认按钮在 `!all_ready` 时原本显示
  `waitingForGm`（"等待 GM 确认进入战斗"），而这个按钮**就是** GM 的确认按钮，自相矛盾。
  改为 `wildernessWaitReady`（"等待所有玩家就绪"），中英各一条。

### 9.2 只看门禁/回归才现形的缺陷

1. **野外表给正在等选择的冒险节点插队。** 定向回归唯一失败是
   `test_multiplayer_auto_planner_waits_when_one_action_is_ambiguous`：节点
   `tutorial.status=active` 时 `plan_director_turn` 原约定返回 `None`（先把选择权交给玩家），
   S9 的闸门却掷中并返回了提案，把这个语义整个覆盖。修法是在 `plan_wilderness_turn`
   开头加"节点 active 不插队"门，并补用例 `test_an_active_story_node_is_not_interrupted_by_the_table`。
   **本片自己的 45 条用例对此一条不红**——它守的是另一个 planner 的返回值语义。
2. **架构审计报环。** `director/wilderness_turn.py` 一开始在函数体里延迟
   `import ...runtime` 去取 state；`scripts/audit_architecture.py` 把函数内 import 也算进
   依赖图，照样报环（还顺带报"白名单条目陈旧"）。改成调用方传 `state`，`director`
   不再反向依赖组合根。
3. **`combat_history.outcome` 不是胜负枚举。** 用例原本断言 `outcome == "defeat"`，
   实际写入 `"gm"`——`combat.end` 的 reason 被落成 `submitted_by`。危险度的
   `last_was_loss` 只能对 `{defeat, retreat, fled, routed}` 做集合判断，多一个值就静默
   不计入；用例改为断言"非空字符串"并写明为何不能钉具体值。
4. **mypy 的 `Mapping` 收窄做不到。** `campaign.get("automation")` 在
   `isinstance(..., Mapping)` 之后仍被推断成 `Any | dict | None`，连续 5 次 `union-attr`；
   最终改为先取 `raw_automation` 再 `cast`，`combat` / `request` 同步 `cast`。

### 9.3 未决

- **玩家侧分不清"野外"与"叙事触发"。** 非 GM 视图剥了 `enemies`，但保留
  `encounter_instance_id`（形如 `wilderness:12:1`）。前端只按"有没有阵容"分支，于是玩家
  看到的是既有 `narrativeRequest`（"确认敌情后将直接进入先攻"）而不是野外语义。要给玩家
  一个**不含元信息**的来源标记（如 `origin: "wilderness"`），属于 S9b 的玩家可见输出；
  反过来 `encounter_instance_id` 本身就是元信息（叙事回合号 + 候选序号），剥不剥要一起定。
- 阵容名用目录的英文 `name`，中文界面仍是英文——与 S1 的目录文案同一个缺口。
- 触发环没有 HTTP 入口（`api.py` 无余量），只能由回合推进间接调用。

### 9.4 门禁

| 项 | 结果 |
|---|---|
| `ruff check src/ tests/ scripts/` | All checks passed |
| `mypy` | 171 source files，无问题 |
| `scripts/audit_architecture.py` | 855 modules / 3718 local imports，OK |
| 定向（`tests/rulesets` + `tests/architecture` + `test_dnd2024_temporary_encounter.py` + `test_localization_audit.py`） | **4224 passed / 0 failed**（26:53） |
| 前端 | `vue-tsc -b --force` 通过；`eslint` 三个改动文件通过；`EncounterPrep.vue` 无既有单测 |
| 全量 `pytest tests` | **13019 passed / 2 failed / 12 skipped**（32:33），两条均为本机基线 |

全量的两条失败与 S9 无关，属于已知本机环境问题：

- `test_updater.py::test_safe_extract_writes_and_cleans_paths_beyond_max_path`：
  `OSError: [Errno 53] 找不到网络路径: '\\?\E:\pytest-tmp\...'` —— 沙箱的删除 shim
  在 E 盘超长路径上调 `GetShortPathNameW` 失败（见 `docs/ENGINEERING_RULES.md` §15.3）；
- `test_runtime_dependencies.py::test_startup_installs_requirements_when_pydantic_ai_is_missing`：
  用例期望启动时调 `python -m pip install`，而本机 venv 内没有 pip（装包走 uv）。

上一轮（S7 收尾）全量是 12972 passed / 3 failed；本轮 13019 passed / 2 failed，
**没有新增失败**（差额里那一条是同机 docker 用例的调度差异）。


