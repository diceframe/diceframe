# S4：把预算接进 `combat.start`，并拆掉临时遭遇的 HP/AC 代理

> 任务书 + 执行记录。2026-12-03。基线：`main` + S2 `acd588b9` + S6 `98c309d3`（均未推）。
> 前序：`S2_ENCOUNTER_BUDGET_TASK_SPEC_2026-12-03.md`、`S6_WILDERNESS_ENCOUNTER_TABLES_TASK_SPEC_2026-12-03.md`。

## 1. 这一片要解决的两件事

S2 只把"一场遭遇要花多少钱"算了出来，没有把它接到任何决策点。S4 把它接上，并顺手拆掉
一段一直在假装做同一件事的旧代码。

### 1.1 `combat.start` 硬门

`combat.start` 是所有敌人进入战斗的唯一入口。它过去只校验形状（id、字段白名单、
攻击公式），从不问"这场仗这支队伍扛不扛得住"。

现在它在形状校验之后多问一句，用的是与审计脚本、采样器**同一份** `verdict_of`：
只拦两条硬判据——整份 roster 超过高预算的 2 倍、单只 CR 高出队伍最高等级 5 级以上。
`moderate` / `high` 不拦：GM 想要一场硬仗是他的自由，被拦的应该是"因为没人算过价而
误开的一场必死遭遇"。

### 1.2 临时遭遇的 HP/AC 代理

`temporary_encounter_limits` 过去给出 `max_enemy_hp = 最低角色血量 × 1.5`、
`max_total_hp = 队伍总血量 × 2`、`max_armor_class = 平均 AC + 3` 这类上限，用来
"平衡" AI 生成的 stat block。

这套代理错在两个方向：

- **拒掉合法敌人**：CR 2 的食人魔 68 HP，对 3 级角色（约 28 HP）是完全正常的敌人，
  但 `28 × 1.5 = 42`，被拒；
- **放过致命敌人**：hp=10、+12 攻击、4d12+8 的怪物，血量那关随便过，只在攻击那关
  碰运气才被拦。

根因是它在**按血量猜难度**。而 SRD 已经给了不猜的办法：查 XP 表。所以本片把它换成
`verdict_of` 定价，`max_enemy_hp` / `max_total_hp` / `max_armor_class` /
`max_attack_bonus` / `max_attack_average_damage` 五个字段全部删除。

## 2. 定价需要 CR，而 CR 是模型给的

XP 只能从 CR 查表得到，所以 AI 草稿必须声明 CR。工具 schema 因此把 `cr` 变成**必填**。

这就带出一个新问题：**声明值可以撒谎**。模型写一只 300 HP 的怪物、标 CR 1/8，
定价会把它当 25 XP 放过去。所以补一条一致性校验，做法刻意不是再造一张 CR 表：

> 取目录里**同 CR** 的全部 SRD 怪物，看它们的 HP / AC / 攻击加值 / 平均伤害最高是多少，
> 超过该样本的 1.5 倍（AC 与攻击加值用 +2）就认为 CR 与 stat block 自相矛盾。

三个性质值得说明：

- **数据来源干净**：样本是我们自己的 CC-BY 目录，不复制任何出版方的表；
- **会随目录长大**：目录补到 CR 8，CR 8 的界就自动出现；
- **无样本时不表态**：目录只到 CR 5，CR 6+ 没有样本就不编造上界——编出来的数字会误杀
  合法怪物。这条限制写在这里，不假装没有。

这是**一致性检查**，不是第二条难度规则：能不能开打仍由价格决定。

## 3. 两个刻意的"不拦"

| 情况 | 处理 | 理由 |
|---|---|---|
| 剧情预设（`preset_id` 非空） | 不过硬门 | 那是作者写进冒险包的遭遇；运行时拒绝会把队伍卡在剧情中间。预设写错了是数据 bug，归 `scripts/audit_encounters.py` 报 |
| 手写 sandbox stat block 没给 CR | 放行 | 那里 GM 就是定价人。拦它会让今天所有自由遭遇一起坏掉 |

第二个口子是可绕过的：客户端不给 CR 就能跳过定价。它只对"手写"开放——
`temporary_encounter` 标记的路径（我们自己的 AI 生成）必须给 CR，缺了就拒。
这个不对称是本片的取舍，写在这里以便日后收紧时知道从哪里下手。

## 4. 预算表缺失时拒绝

`EncounterPricing.for_instance` 依赖内容包里的 `encounter_budget`。取不到时
`combat.start` 会**拒绝**并说明原因，而不是静默放行。

代价明确：一个没有声明预算的 dnd2024 内容包将无法开始任何自由遭遇。这是有意的——
安全网不在的时候，"没人算过价"和"算过价、很便宜"必须当成两件事。S2 已经用
`load_budget` 保证了只有主内容包能声明预算，这里再补一道运行时表态。

## 5. 代码

| 文件 | 变化 |
|---|---|
| `encounters/gate.py` | **新**。`EncounterPricing`（一次请求里把预算、等级、目录解析好）、`GateResult`（`verdict` 或 `unpriced`，两者不会同时有值）、`peer_bounds`、`PeerBounds` |
| `encounters/temporary.py` | **新**。临时遭遇的数值边界：字段范围、`coerce_bounded_int`、`temporary_encounter_budget`、`validate_temporary_encounter_balance`、`validate_final_temporary_enemies` |
| `encounters/loading.py` | 加 `monster_records(bundle)`：把各内容包的目录拍平成一个 id→记录表 |
| `encounters/tables.py` | 加 `average_of`：伤害记法的均值（只用于同 CR 比较） |
| `combat/validation_encounter.py` | **新** mixin。`_validate_encounter_budget` + `_validate_temporary_encounter_enemies`（从 `validation.py` 搬来） |
| `director/temporary_encounter.py` | 只留"向模型要一份 stat block 并归一化"：tool schema（**新增必填 `cr`**）、prompt、上下文、`normalize`、id 归一。数值边界与定价全部移出，五个代理字段与 `_DAMAGE_RE` 删除（576 → 361 行） |
| `combat/validation.py` | 接入 mixin、`combat.start` 加硬门调用；1716 → 1710 行（体积棘轮基线 1619 + 100 缓冲，只剩 9 行余量，所以 mixin 必须单独成文件） |
| `scripts/audit_architecture.py` | combat 环收缩：`director.temporary_encounter` 退出该 SCC（26 → 25） |
| `scripts/localization_baseline.json` | 中文错误消息从 director 迁到 encounters，机制文件条目随之更新 |
| `runtime.py` | `plan_temporary_encounter` 传入 `EncounterPricing` |
| `pyproject.toml` | 三个新模块登记进 mypy `files` |

### 5.1 为什么不把边界留在 director

第一版把 mixin 直接塞进 `combat.validation`，架构审计立刻报了两条：新环里多了
`combat.validation_encounter`，同时旧环条目变成 stale。

根因是 `combat` 一旦调用 `director.temporary_encounter` 的校验函数，
`combat ↔ director` 就成环（director 本来就 import `combat.validation`）。
把边界搬到 `encounters/temporary.py` 之后，combat 只依赖 `encounters`，
那条边彻底消失——审计报的是"allowlisted import cycle shrank"（环缩小，比原来更好）。

顺带一个约束：mixin 不读 intent 字段。`intent.get("enemies")` /
`intent.get("temporary_encounter")` 由 `validation.py` 读了再传进来，
否则这层会被记进 `intent_switch` 债务基线，而那两个字段它并不拥有。

### 5.2 为什么 `GateResult` 要区分"没有结论"与"便宜"

`price()` 遇到一只算不出价的怪（目录里没有、没给 CR、CR 不在 XP 表里）时**不跳过它**，
而是让整份 roster 返回 `verdict=None` 并列出是哪些。

如果跳过，那份 roster 的 XP 就是低估的——一只龙会被算成免费。所以"部分可定价"
必须等于"没有结论"，让调用方明确表态，而不是拿到一个看起来正常的数字。

## 6. 交付范围

**做**：硬门、定价替换、CR 必填、同 CR 一致性校验、mixin 拆分、用例。

**不做**：

- 不改 `dnd2024.combat.started` 事件的形状（不往里塞 `encounter_difficulty`）。
  投影没人读它，改事件形状的代价远大于收益；
- 不给 5–10 / 11+ 档补素材（目录只到 CR 5，见 S6 §6）；
- 不做"预算内的建议阵容"（那是 S6 的采样器职责，且只用于随机遭遇）；
- 不做遭遇前兆 / 非战斗出口（S9）。

## 7. 验证

新增 7 条门禁用例（`tests/rulesets/test_dnd2024_encounter_gate.py`）：

| 用例 | 守住什么 |
|---|---|
| `test_pricing_reports_unpriced_instead_of_undercounting` | 一只算不出价 = 整份没结论，且不抛异常 |
| `test_pricing_uses_the_catalog_not_the_caller` | 定价读目录（食人魔 450 XP），不信调用方 |
| `test_the_shipped_budget_is_the_one_we_price_with` | 随仓库发布的预算表就是门禁用的那张 |
| `test_a_roster_far_past_the_budget_never_starts` | 2× 食人魔（900 XP vs 2×高档 400）被拒且战斗未开始 |
| `test_an_on_tier_roster_still_starts` | 同档 roster 正常开战（硬门不误杀） |
| `test_an_ai_encounter_without_a_cr_is_refused` | `temporary_encounter` 缺 CR 被拒 |
| `test_a_hand_written_statblock_without_a_cr_is_allowed` | 手写 sandbox 缺 CR 放行（刻意的口子） |

临时遭遇侧改写/新增（`tests/test_dnd2024_temporary_encounter.py`）：

- `test_balance_rejects_a_statblock_that_lies_about_its_cr`：CR 1/8 却写 +12 4d12+8。
  旧代理抓不到（hp=10 很小），新校验报"与所报 CR 不符"；
- `test_balance_allows_an_on_tier_creature_that_the_hp_proxy_refused`：4×3 级对 CR 2
  食人魔判 `low`；旧的 `最低血量 × 1.5` 会拒它。这条用例是两种判据分歧的活证据；
- `test_balance_refuses_an_unpriced_draft`：没 CR 的草稿不许当"便宜"。
- 原有 18 条用例补 `cr` 字段后全部保持原语义（含 GM 编辑展开、篡改预览被拒、
  数量超上限、非法伤害公式）。

全量：`pytest tests/architecture tests/rulesets tests/test_dnd2024_temporary_encounter.py
tests/test_encounter_readiness_ai.py` + `ruff` + `mypy`（162 files）。

## 8. 已知粗糙处（如实记录）

1. **手写 sandbox 可绕过定价**（§3）。要收紧就得给"手写敌人"加 CR 必填，
   那是一次产品决定，不是一次重构。
2. **同 CR 一致性只在 CR 0–5 有效**。目录只到 CR 5；高等级队伍的 AI 遭遇仍需靠
   `max_cr` 与 2× 预算两条挡，一致性校验缺席。
3. **`combat.start` 每次多一次目录遍历**（176 条）。`combat.start` 是低频操作，
   没有做缓存；若将来变成热路径，缓存点在 `EncounterPricing.for_instance`。
4. **预设不验价**。如果某天有人写了一个 5 倍预算的预设，运行时不会拦，
   只有审计脚本会报。这是 §3 的代价，不是遗漏。
5. **本地化基线净增 9 条**。搬过去的 23 条不算新，净增的 9 条是更具体的定价错误
   （CR 与 stat block 不符的四种情形、缺 CR、无法定价）。它们本该走 `t()`，
   但这一片沿用 director 既有做法（中文诊断消息），没有顺手做一次本地化改造。
   基线里同时把 baseline 总数字段之外的无关漂移还原了，diff 只含本片的两处。

## 9. 审核修订（2026-12-06）

§8 的第 2、5 条在审核后处理掉了，处理方式与原记录不同，如实写在这里。

- **一致性校验改为 fail closed。** 原设计是"无样本时不表态"，但 `max_cr` 只是提示词里的
  一句话，服务端从不强制：一支 3 级队伍能收到自称 CR 6 的 500 血怪，而检查对它完全
  缺席。现在 `max_cr` 取"队伍上限"与"目录里有样本的最高 CR"中较低的一个，没有同 CR
  样本的敌人在确认入口被拒（`cr_without_peers`）。
- **读不出的伤害被拒。** `average_of` 对不是 `NdM±K`（两位骰数、一位加值）的记法返回
  0.0，于是固定伤害 `1000`、`100d1000`、`1d6+200`、分段伤害（以及被投影压成 `str()`
  的分段列表）都按"平均伤害 0"通过。现在 `mean_damage` 按战斗引擎自己的记法读（骰式，
  或 1–1000 的固定值；同样不 trim 首尾空白），读不出就是 `None`；核对 stat block 时
  `None` 即拒绝，算目录上界时 `None` 才按 0 计。`encounters` 不能 import `combat`，
  所以记法是重述的，一条对照用例把两份读法钉在一起。
- **中文诊断消息迁入 `src/localization/locales/`**（zh-CN 与 en）。`director/
  temporary_encounter.py` 与 `encounters/temporary.py` 现在都是 0 条 CJK 字面量：机械
  目录基线从 76 降到 40，`director/temporary_encounter.py` 的逐文件条目删除，总数
  3711 → 3669。棘轮只往下走。
- **坏掉的 `creature` 引用只让那一条预设消失。** `_preset_enemies` 原来会把
  `EncounterRefError` 抛给调用方，而 `encounter_presets()` 被 `gameplay_view` 对每个
  观看者调用：一个写错的名字让整张表的视图一起失败。预设敌人的解析随之搬到
  `combat/preset_enemies.py`（`engine.py` 当时 1495 行，离 1500 的热点线只剩 5 行，
  放不下这段守卫），坏引用在那里被跳过并记一条 warning；该预设的 `combat.start` 仍被拒
  （`encounter preset is not available`）。`ref` 引用照旧抛错：缺的是整张表的运行时
  内容目录，不是一行坏数据，按预设吞掉会让模块遭遇悄悄全部消失。
