# S5：`combat.start` 的试算（dry-run）

> 任务书 + 执行记录。2026-12-04。基线：`main` + S2 `acd588b9` + S6 `98c309d3` + S4 `ed7e2b4a` + S1 `9a6bae2d`（均未推）。
> 前序：`S2_ENCOUNTER_BUDGET_TASK_SPEC_2026-12-03.md`、`S6_WILDERNESS_ENCOUNTER_TABLES_TASK_SPEC_2026-12-03.md`、
> `S4_ENCOUNTER_GATE_TASK_SPEC_2026-12-03.md`、`S1_ENCOUNTER_CREATURE_REFS_TASK_SPEC_2026-12-04.md`。

## 1. 这一片补的是门的另一半

S5 原计划写的是「硬门 + 预演」。硬门在 S4 就落了：`combat.start` 现在会拒绝
2 倍高档预算的 roster 与 CR 高出队伍最高等级 5 级以上的怪物。剩下的是**预演**——
在门真的关上之前，先把答案说出来。

三个具体场景：

1. **纯 AI 桌面**。AIGM 自己攒了一场遭遇，`combat.start` 只有一次机会。被拒之后
   它得从头再来，而玩家已经听到"树林里有东西在动"。预演让它先问一句。
2. **GM 面板上摆着一份预设**。数据写着 `difficulty: "low"`，但没有任何东西算过这
   支队伍实际要付多少 XP。S4 明确不给预设报价（拒绝一份写进冒险包的遭遇会把队伍
   卡在剧情中间），可"不拒绝"不等于"不该知道"。
3. **便宜得可疑的 roster**。其中一只怪根本没有 CR，定价把它跳过，整份 roster 看
   起来只花了别人的钱。这种情况必须**说出来**，而不是给一个像模像样的数字。

## 2. 两个答案，不许合并

| 问题 | 谁回答 | 会拒绝吗 |
|---|---|---|
| 这场遭遇能不能开 | `runtime.validate_intent`（真实入口） | 会 |
| 它要花多少钱 | `EncounterPricing.price` | 从不 |

必须分开，因为它们**故意不一致**：

- 预设不设门（S4 §3），可一只六只食人魔的预设照样能被定价成 `beyond`。GM 需要那个
  数字，不需要那扇门替他做决定；
- 反过来，一场 25 XP 的遭遇也可能因为"当前剧情不允许开战"被拒。

价格不是许可，许可也不是价格。`preview_encounter_start` 的返回里
`would_start` 与 `preview` 是两个并列字段，任何一方为空都不代表另一方为空。

## 3. 为什么它不会与门漂移

没有重新实现一遍校验，而是把**同一个意图喂给同一个校验器**：

1. `prepare_intent_submission` —— 与写路径同一层归一：`actor_id` 被剥离、
   `submitted_by` 由服务端绑定，客户端无法替别人试算；
2. `fork_domain_state` —— 校验器跑在分叉出来的副本上。即便某个校验器顺手初始化了
   状态，也落不到活桌面；
3. `validate_intent` —— 真实校验器，不是它的摘要；
4. 不 apply、不 resolve、不取 RNG：没有骰子、没有账本条目、没有 revision。

`test_the_preview_agrees_with_the_door_it_predicts` 把这条钉死：试算说能开，紧接着
真提交就必须能开——两边断言的是同一个布尔。

## 4. 只试算 `combat.start`

刻意不做通用的「我这个动作能不能成」预言机。S0-GEO4 的教训是：一个通用只读通道会
顺手绕开 web 层的座位门与观看者投影，而它"反正不写盘"。

`combat.start` 的权限（仅 GM）**就在校验器里**，所以这一片不需要重做权限；也正因为
如此，非 GM 试算预设时连价格都拿不到——预设目录是 GM 投影（`gameplay_view` 会把
`encounter_presets` 摘掉），"看不到"是结构性的，而不是靠一句 `if` 记得检查。

## 5. 标签与档位不通译

预设写 `low` / `standard` / `challenging` / `lethal`；预算算出来的是
`low` / `moderate` / `high` / `beyond`。两者**不做映射**。

做映射就等于把"标签可以撒谎"这件事重新洗白：S2 的全部意义是让数字说话，而一张翻译
表会在两套词汇之间塞进一个猜测。`as_dict()` 把两个都摊开，字段名分别叫
`declared_difficulty` 与 `difficulty`。

数据上有个巧合要写下来以免被误读：自带的两份预设都写 `low`，算出来也是 `low`。
这**不是**一致性证明，只是两份低阶教学内容。

## 6. 代码

| 文件 | 变化 |
|---|---|
| `encounters/preview.py` | **新**。`EncounterPreview`（价格 + 算不出的名字 + 原样带回的标签）、`preview_roster`（定价，不拒绝）、`preview_encounter_start`（试算整扇门） |
| `encounters/__init__.py` | 导出三个新名字 |
| `runtime.py` | 加 `preview_encounter_start`，只做委托（+14 行）。实现放 `encounters/` 是因为 `runtime.py` 卡在 2070+100 的体积棘轮上：改动前 2121 行、只剩 49 行余量，改动后 2135、余量 35 |
| `pyproject.toml` | `encounters/preview.py` 登记进 mypy `files`（164 files） |

### 6.1 为什么价格从"已展开的目录条目"取

预设的敌人有两代写法：内联 stat block（v1 冒险包）与 `creature` 引用（S1）。
试算读的是 `gameplay_view` 里**已经展开**的那一份，也就是 `combat.start` 会用的
同一批对象——不在这里再展开一次。同一份预设展开两遍，正是"试算定价的怪和实际开打
的怪不是同一只"这种裂缝的来源。

## 7. 交付范围

**做**：试算入口、两个答案分离、标签不与档位映射、9 条用例。

**不做**：

- **不接 HTTP**。`src/webui/api.py` 卡在 3538 行的棘轮上限，加一个 facade 方法就得先
  拆它；面板接线排在拆分之后，这一片只交付 runtime 接缝与它的用例；
- **不做 3 轮模拟**。"预演"如果按"跑三回合看会不会团灭"理解，需要敌人策略、骰子与
  士气，那是 S9 的地盘，成本也完全不是一个量级。这里交付的是 dry-run 的原意：
  走一遍流程，不落账；
- 不改 `dnd2024.combat.started` 事件形状；
- 不给预设补上"拒绝"语义（S4 §3 的取舍不动）。

## 8. 验证

新增 9 条用例（`tests/rulesets/test_dnd2024_encounter_preview.py`）：

| 用例 | 守住什么 |
|---|---|
| `test_a_doomed_roster_is_reported_without_starting_combat` | 900 XP 对 400 的 2× 上限：`would_start=False`、`preview.blocked=True`、战斗没开 |
| `test_the_preview_agrees_with_the_door_it_predicts` | 试算与真提交对同一个 roster 给出同一个布尔 |
| `test_an_on_tier_roster_previews_its_price` | 100 XP → `low`；阈值随行带回，面板不必再问一次预算表 |
| `test_a_refused_start_still_reports_its_price` | 非 GM 被拒（"only the GM"）但仍然拿到 50 XP 的价格 |
| `test_an_unpriced_roster_is_not_a_cheap_one` | 缺 CR 的手写怪：能开，但价格一栏是"算不出"，不是 0 |
| `test_a_preset_is_priced_from_the_expanded_catalog_roster` | 预设被定价（骷髅 + 狼 = 100 XP），标签原样带回 |
| `test_a_non_gm_cannot_price_a_preset_at_all` | 投影摘掉目录 ⇒ 非 GM 连价格都没有 |
| `test_previewing_writes_nothing` | `state`、`event_ledger`、`combat.status` 前后一致 |
| `test_only_combat_start_is_previewable` | 传别的意图直接 `ValueError` |

门禁：`ruff` 干净；`mypy` 164 files 无问题；`tests/architecture` 202 passed（体积棘轮
与导入环都没动）。

定向：`pytest tests/rulesets tests/test_dnd2024_temporary_encounter.py
tests/test_encounter_readiness_ai.py` → **3925 passed / 0 failed**（23m55s）。

全量：`pytest tests` → **12927 passed / 4 failed / 12 skipped**（34m56s）。四条失败逐条
确认过：

| 失败 | 判定 |
|---|---|
| `test_updater::test_safe_extract_writes_and_cleans_paths_beyond_max_path` | 本机 Windows 基线（MAX_PATH），与本片无关 |
| `test_plugin_security::test_process_environment_does_not_inherit_unrelated_host_secrets` | 单跑通过（6.32s），xdist 环境串扰，已知基线 |
| `test_runtime_dependencies::test_startup_installs_requirements_when_pydantic_ai_is_missing` | 本机环境基线，与本片无关 |
| `test_localization_audit::test_baseline_declares_the_metric_it_was_measured_with` | **上一片留下的真缺陷**，见下 |

### 8.1 顺手修掉的基线自相矛盾

`scripts/localization_baseline.json` 里 `total=3714` 而 `packages` 之和是 `3720`。这
是 S1 收尾"手工还原无关漂移"时改了分包计数、忘了同步 `total` 留下的：当时只跑了
`audit_localization.py`（它只比总数），没跑 `tests/test_localization_audit.py`（它要求
两者相等），所以门禁全绿而树是红的。

修法不是把 `total` 改成 3720，而是 `--write-baseline` 重新量了一遍：真实值就是
3714，文件里那 6 条是还原过头的高估（`src/creator` −1、`src/tts` −1、
`src/webui/routes` −1、`src/webui/services` −3）。棘轮只降不升，所以这次是收紧。
单独一个提交，不夹在试算里。


## 9. 已知粗糙处（如实记录）

1. **没有消费方**。这一片只交付接缝：面板要等 `api.py` 拆分，AIGM 环要等 S7。
   在此之前它是"能用但没人用"的代码，而这件事写在这里比藏在提交里好。
2. **只报第一条拒绝原因**。校验器遇错即抛，所以试算一次只回一条。要一次看全得把
   `combat.start` 的校验拆成"收集错误"的形态，那是一次 1710 行文件的重构，不塞进
   这一片。
3. **`submitted_by` 用 `requester_id`**，而 webui 写路径用的是 `effective_requester`
   （代打场景下两者不同）。目前没有代打路径会调它，接线时必须对齐，否则会出现
   "试算用 A 的身份、提交用 B 的身份"。
4. **预设路径每次多一次 `gameplay_view`**。它会把整个战斗视图连同已展开的 176 条
   怪物目录一起构建一遍。低频操作可以接受，变成热路径时缓存点在
   `EncounterPricing.for_instance` 与 `encounter_presets` 两处，不在试算里。
5. **`preview_roster` 对畸形 roster 仍然抛**（`count` 非法等）。这是调用方的 bug，
   不是"算不出价"，两者必须分开——所以"算不出"走返回值，"数据坏了"走异常。
