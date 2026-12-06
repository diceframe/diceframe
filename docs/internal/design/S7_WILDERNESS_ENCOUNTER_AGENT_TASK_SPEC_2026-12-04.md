# S7：Agent 选阵容 + 场景渲染

> 任务书 + 执行记录。2026-12-04。基线：`feat/dnd2024-s2-budget`（S1 `32b3aae2` 之后）。
> 前序：`S2_ENCOUNTER_BUDGET_TASK_SPEC_2026-12-03.md`、`S6_WILDERNESS_ENCOUNTER_TABLES_TASK_SPEC_2026-12-03.md`、
> `S4_ENCOUNTER_GATE_TASK_SPEC_2026-12-03.md`、`S1_ENCOUNTER_CREATURE_REFS_TASK_SPEC_2026-12-04.md`、
> `S5_ENCOUNTER_PREVIEW_TASK_SPEC_2026-12-04.md`。

## 1. 这一片补的是"从一行表到一场战斗"的最后一步

S6 交付了表和采样器，但采样器到今天**没有消费方**：`sample_encounter` 只在用例里
被调用过。参数齐（环境、档位、队伍等级、目录），出口却没有——掷出来的
`{"creature_id": "wolf", "count": 3}` 既不是 `combat.start` 要的敌人实例，也不是
叙事层能念的一句话。

S7 就是那条出口，并且刻意只做**一步**：

```
表的一行（S6）→ 候选（本片）→ 模型选一条 → 暂存成敌人实例 + 前因（本片）→ combat.start（既有）
```

不碰"什么时候该掷"（S9 的触发环），不碰 HTTP 与面板（`api.py` 与战斗面板都没有
行数余量），也不碰叙事正文（那是回合叙述的事，不是遭遇对象的事）。

## 2. 谁做决定：模型选，代码算

| 决定 | 谁做 | 为什么 |
|---|---|---|
| 掷到哪一行、几只 | 骰子（`sample_encounter`） | 可枚举，且不该被"讲得好听"影响 |
| 这三条候选哪条更贴剧情 | **模型** | 不可枚举："他们在追一头受伤的鹿"与"哥布林和它们的狼"之间的贴合度没有公式 |
| 这场值多少 XP、能不能开 | 预算表（S2/S4） | 已经算过一次，不能再有一个副本 |
| 敌人是谁、几条命、什么抗性 | 怪物目录（S1） | 模型写不出比目录更准的 stat block |
| 敌人的名字与数量怎么写进场景 | 代码（`staging`） | 模型一旦能写数字，就能写出"三只狼"配八只狼的实例 |

模型能改变的只有一件事：**在给定的三条里挑哪条**。它交回来的 payload 里没有
stat block、没有数量、没有位置——所以"输出过校验"这件事在这里退化成一个
`candidate_id` 的集合成员判断，而不是给模型的算术打分。

这不是把模型架空：随机遭遇里唯一真正需要判断的就是"这条表行此刻合不合理"。

## 3. 三个数据形状

### 3.1 `EncounterCandidate`（`encounters/candidates.py`）

```python
EncounterCandidate(candidate_id, environment, tier, premise, roster, verdict, trimmed)
# candidate_id = "forest/1-4#2"；roster = ({"creature_id": "wolf", "count": 3}, ...)
```

`roster_candidates(...)` 反复采样直到拿到 `limit` 条**互不相同**的候选：

- 按 roster 签名去重（同样的怪同样的只数 = 同一条候选；前因不同也不重复给，
  否则模型会在三条几乎一样的选项里做无意义的选择）；
- 丢掉 `over_budget`（连一只都削不进预算的表行）——它不是"太难"，是**这场
  打不起来**；
- 丢掉 `verdict.blocked`（硬门拒的 roster）——给模型一条注定被 `combat.start`
  拒掉的选项，等于把门的错误推给模型；
- 采样次数有上限（`attempts`）。表很窄、队伍又很强时可能凑不满三条，那就**少给
  几条**，不编；一条都凑不出来时报错，而不是掷到预算合适为止（那是"按预算配
  遭遇"，S6 明令禁止）。

### 3.2 `StagedEncounter`（`encounters/staging.py`）

把 `{"creature_id": "wolf", "count": 3}` 变成三个**实例**：

- 每只一个 `id`（`wolf-1` / `wolf-2` / `wolf-3`），并保留 `profile_id`——战场 id
  与目录 id 从 S1 起就是两件事；
- 由 `resolve_creature_refs` 展开成目录记录（同一条路径，不是第二份拷贝）。

暂存**不**自己校验：`combat.validation` 已经引了这个包（`validation_encounter`），
再反着引一次就与架构审计的 SCC 白名单成环（实测会同时报"新增环"与"白名单条目
陈旧"）。所以边界挪到能引 `combat` 的提案层：`validate_enemy_profiles` 跑在暂存
结果的深拷贝上——校验会顺手归一化 stat block，而提案要如实说暂存说了什么。

### 3.3 提案（`director/wilderness_encounter.py`）

与 S4 的临时遭遇提案**同一形状**（`title` / `description` / `enemies` /
`balance`），所以任何已经认识临时遭遇的消费方都能直接读；额外带
`source`（表 id、环境、档位、候选 id、是否削过）与 `candidates`（模型当时看到
的选项，便于审计"它为什么挑这条"）。

## 4. 位置不发明

表行不说站位，地图也没有"这一格是树/是水"。所以暂存的敌人**不带 `position`**，
落到引擎自己的缺省（30 尺）——那是既有 `combat.start` 对没有位置的敌人的处理，
不是这一片新造的规则。站位是桌子上的决定（GM 拖一下就有），不是随机遭遇该替
玩家做的决定。

同理不写 `initiative_modifier`：S1 已经把它改成按敏捷派生（`statblock.py`），
暂存层再写一遍就是第二个出处。

## 5. 本片交付

**做**：

- `encounters/candidates.py`：`EncounterCandidate`、`roster_candidates`、
  `EncounterCandidateError`；
- `encounters/staging.py`：`StagedEncounter`、`stage_encounter`；
- `director/wilderness_encounter.py`：`WILDERNESS_ENCOUNTER_TOOL`、
  `plan_wilderness_encounter`（模型只回 `candidate_id`；回空串表示"都不合适"，
  本片如实返回 `None`，由调用方决定这一轮不出遭遇）；
- `runtime.plan_wilderness_encounter` 薄委托（`runtime.py` 只剩 35 行余量）。

**不做**：

- 触发（"该打了"的判定）与反刷怪五件套 —— S9；
- HTTP 端点与面板 —— `api.py` 3579/3538、战斗面板 1867/1870，都没有余量；
- 其它环境与档位 —— 目录只到 CR 5，S6 只写了 forest / 1-4；
- 表内容的本地化 —— 前因是英文内容，与 S1 的目录文案同一个缺口；
- 玩家可见投影 —— 提案是 GM 侧对象，玩家看到的仍是叙事与战斗视图。

## 6. 验证

| 用例 | 守住什么 |
|---|---|
| 候选互不相同 | 三条候选的 roster 签名两两不同 |
| 超预算的行永不出现 | 构造一支弱队，`over_budget` 的采样被丢掉 |
| 被硬门拒的行永不出现 | 单只 CR 远超队伍等级的行不进候选 |
| 凑不满就少给，不编 | 表只有两行时返回 ≤2 条，不重复凑数 |
| 暂存的数量等于骰子 | `count: 3` → 三个实例、三个唯一 id |
| 暂存结果与目录逐项相等 | hp/AC/traits/attacks 与 `resolve_creature_refs` 一致 |
| 提案里的敌人能过权威契约 | `validate_enemy_profiles` 不抛 |
| 破坏契约的暂存结果不出发提案 | 篡改暂存结果 → `ValueError`（校验确实在提案层跑） |
| 暂存不发明位置 | 实例里没有 `position` / `initiative_modifier` |
| 未知 creature 立即失败 | 目录里没有的 id 不是"跳过"，是报错 |
| 模型只能选给定的 id | 不在列表里的 id → `ValueError`；多余字段 → 拒绝 |
| 模型选谁就暂存谁 | 提案里的 `enemies` 与该候选的暂存结果逐项相同 |
| 模型可以拒绝 | 回空串 → `None`，不是"随便挑一条" |
| 没有工具调用 | → `ValueError`，不是 `None`（模型失败与主动拒绝必须能分开） |
| 价格按实例重算 | `balance.xp` == 每个实例按目录 CR 查表之和 |

门禁：`ruff`、`mypy`、`tests/architecture`、定向用例、全量 `pytest`。

## 7. 已知粗糙处（如实记录）

1. **没有消费方**（与 S5 同）。触发环在 S9，面板要等 `api.py` 拆分。这一片交付
   的是可以被 S9 直接调用的三段函数。
2. **一个异步方法没有 HTTP 出口**。`runtime.plan_wilderness_encounter` 目前只有
   用例在调；接线时它需要的环境与档位必须由调用方显式给出（没有"从地图猜
   biome"的路径，猜错就是把狼放进地城）。
3. **候选数量是固定的 3**。给模型太多选项会让它在"贴不贴剧情"上摇摆；三是一个
   未经实验的取值，写在这里以便将来改。
4. **重新定价与首次定价是同一次计算的两遍**。它们必须都跑：候选是按 roster 定价
   的，暂存后是按实例定价的，两者若不一致就说明暂存改动了事实（比如数量展开
   写错）。代价是每次提案多一次 O(n) 求和，可接受。
5. **`over_budget` 与 `blocked` 都被丢掉**，但两者的理由不同（前者"打不起来"，
   后者"门会拒"）。提案里只报"没有候选"时看不出是哪一种；需要区分时再补原因。

## 8. 执行记录（2026-12-04）

### 8.1 交付

| 文件 | 行数 | 作用 |
|---|---|---|
| `src/rulesets/dnd2024/encounters/candidates.py` | 146 | 去重、跳过打不起来/会被门拒的行，给出 1–3 条候选 |
| `src/rulesets/dnd2024/encounters/staging.py` | 150 | 数量展开成实例、唯一 id、阵容摘要；不写位置与先攻 |
| `src/rulesets/dnd2024/director/wilderness_encounter.py` | 257 | 工具（enum 即候选）、选择、暂存、重新定价 |
| `src/rulesets/dnd2024/runtime.py` | +23 | `plan_wilderness_encounter` 薄委托（2158 行，棘轮上界 2170） |

测试：`tests/rulesets/test_dnd2024_encounter_candidates.py`（7）、
`..._encounter_staging.py`（13）、`..._wilderness_encounter.py`（12），共 32 条。

### 8.2 门禁

- `ruff check src/ tests/ scripts/`：干净；
- `mypy`：**168 files**（原 165 + 3）；
- `scripts/audit_architecture.py`：OK（SCC 与白名单都没动）；
- 定向 `tests/rulesets` + 临时遭遇 + 待命 + 本地化：**3978 passed / 2 failed**，
  两条都是新文件的 CJK 字面量未登记基线（见 §8.3 第 2 条），修后重跑 43 条全绿；
- 全量 `pytest tests`：**12972 passed / 3 failed / 12 skipped**（56m30s）。三条
  逐条对照本机基线：`test_updater` 的 MAX_PATH、`test_docker_runtime_v1_upgrade`
  的旧启动器升级、`test_runtime_dependencies` 的启动装包——都不是本片引入。

### 8.3 偏差与只看门禁才现形的两件事

1. **校验从暂存层挪到提案层**。第一版让 `stage_encounter` 自己调
   `validate_enemy_profiles`（函数内 import，以为能绕开环）。`audit_architecture.py`
   同时报了两条：新增环（`combat → encounters → staging → combat.validation`）与
   "白名单条目陈旧（shrink baseline!）"——静态审计按源码里的 import 语句算，函数内
   的也算。改法是承认分层：`encounters` 只翻译，边界在能引 `combat` 的提案层跑，
   并补一条用例把"暂存结果破坏契约时提案失败"钉住。
2. **本地化基线 +7**。新模块有 7 条中文（一句提示词 + 六条 AI 失败信息），与
   `temporary_encounter.py` 的惯例一致（那边 13 条已在基线里）。按仓库规则用
   `audit_localization.py --write-baseline` 重测：`total` 3714 → **3721**，
   `packages` 只有 `src/rulesets/dnd2024` 85 → 92，`mechanics` 只多新文件一条。
   棘轮这次是**升**的，理由写在上面——若认为这两条路径的文案该走英文字面量，
   这是一个可以单独改的取舍。
3. `_generation_context` 改名为 `generation_context`：两个规划器共用同一份队伍与
   场景上下文。改名而不是复制，是因为"同一个模型在两条路径上看到两个队伍"正是
   最容易漂的那类 bug。

### 8.4 没做（与 §5 一致）

- HTTP 端点与面板：`api.py` 3579（基线 3538 + 100）、战斗面板 1867（上界 1870），
  两处都没有余量。要接线就先拆 facade / 抽组件，那是独立的一片；
- 触发环（S9）、反刷怪、表内容的本地化、其它环境与档位：按计划留在后续。

## 9. 审核修订（2026-12-06）

§8.3 第 2 条记的那次"棘轮上升"在审核后撤掉了：棘轮只往下走，新模块的中文
字面量没有例外。

- `director/wilderness_encounter.py` 的 7 条中文（一句提示词 + 六条 AI 失败信息）迁入
  `src/localization/locales/rulesets/dnd2024/director/wilderness_encounter.{zh-CN,en}.yml`。
  提示词是发给模型的，显式传对局语言；六条拒绝原因是接口提示，按请求语言取。
  对局语言为空或无法识别时，提示词按 `normalize_language` 的默认语言处理，与游戏内
  其它文案同一条回退链，而不是像原来 `startswith("zh")` 那样一律当英文；暂停维护的
  社区语言仍然回落英文。
- `mechanics` 里该文件的逐文件条目删除。基线与 S4/S5 修完后的数字一致：
  `src/rulesets/dnd2024` 47 → 40，总数 3676 → 3669。
