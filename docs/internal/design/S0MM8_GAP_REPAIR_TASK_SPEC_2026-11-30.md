# 任务书：S0-MM8 缺口修复（a / b 已交付）

| 项 | 值 |
|---|---|
| 切片 | S0-MM8a（`until_stand` 与 rider 解析）、S0-MM8b（条件免疫映射） |
| 载体 | `scripts/rulesets/import_srd_beasts.py`、`combat/primitives.py`、目录 JSON |
| 分支 | `feat/dnd2024-s0effect1`（`E:/w-eff`，叠在 #900/#905 之上） |
| 提交 | `21bf6ad1`（MM8a）、`f40bbe10`（MM8b） |
| 状态 | 已交付，**未推送**；全量回归未跑 |

## 0. 先纠正上一版的判断

`b99bbf78` 与 `dbae9155`（CR 5 填量与缺口判定修复）落在 `feat/dnd2024-s0mm4-cr4`
上，而本分支叠在它之上却没有这两个提交。`b3797292` 把它们并进来，并同步了
`RIDER_DURATIONS` 的第五个码（`attacker_next_turn_end`）。

## 1. S0-MM8a：击倒的结束方式是"站起来"

**上一版把 30 条 `the target has the Prone condition.` 判成缺口，这是读错了规则。**
Prone 只有一种结束方式：花一半速度起身（S0-MM3e 的 `stand_up`，引擎早已实现——
`stand_up_declaration`、`condition.removed(reason="stand_up")`、移动力计费）。所以：

- `until_stand` 进 `RIDER_DURATIONS`（与武器精通的 Topple 同一个码，不是第二套机制）；
- `prone` 且没写期限 → 默认 `until_stand`。

同一条句子形状上还捞出三处静默丢弃：

| 问题 | 触发 |
|---|---|
| 体型门不认"移动前提"与"额外伤害"两段 | Boar / Elk / Giant Goat / Warhorse（`and the elk moved 20+ feet…`、`takes an extra 3 (1d6) … damage and`） |
| on-hit 形式强制要求 `the target` 主语 | Air Elemental 的 Whirlwind（`…elemental and has the Prone condition`） |
| save 动作的失败句从不找条件 | Gladiator 的 Shield Bash |

另有一处**反向收紧**：线索 `the target is ` 后面接任意内容，于是 Blood Hawk 的
`if the target is Bloodied`（伤害前提，不是效果）被读成丢掉 rider。现在要求后面
紧跟条件名。

**内容结果**：目录 160 → 165（进 Triceratops、Rhinoceros、Allosaurus、Giant Elk、
Minotaur Skeleton、Bearded Devil、Tough Boss；**出 Otyugh**——它的 Tentacle Slam
把 Stunned 丢了，这是真缺口，已写进 `skipped`）。

## 2. S0-MM8b：条件免疫进目录

`_statblock_immunity_events` 早就按 `enemy["condition_immunities"]` 把
`condition.applied` 改成 `condition.blocked`，但导入器整栏没读，目录里 **0 条**。
只收 15 个标准条件码（`cannot be surprised` 这类不是条件）；没有该栏的条目给空表。

**内容结果**：165 条里 21 条带上条件免疫，条目数不变。

## 3. 验收

- `tests/rulesets/test_dnd2024_monster_catalog.py`、`test_dnd2024_srd_importer.py`：56 passed
- `test_dnd2024_attack_riders.py` + `monster_facts` + `enemy_hp_visibility`：46 passed
- ruff：通过；mypy（`primitives.py`）：通过
- 全量回归：**未跑**（用户要求次日）

## 4. 未做的（下一批）

| 切片 | 内容 | 依赖 |
|---|---|---|
| MM8h | Parry 固定加值（Knight +2 / Bandit Captain +2 / Warrior Veteran +3） | 需决定：扩 `REACTION_BONUSES` 还是移出目录 |
| MM8c | 解除通道：长休重掷（Otyugh）、每 24h / 每回合重掷（Death Dog、Cockatrice） | `upkeep.repeat_save` |
| MM8d | Multiattack 替换攻击 —— **实测不是 31 只**，见 §5 | 无 |
| MM8e | save 动作的区域与条件（6 只龙） | MM8c |
| MM8f | 特质闭集扩充（Immutable Form 4、Siege Monster 4、Ice Walk 3…） | 每个都要有消费者 |
| MM8g | Bonus Action 消费 | 无 |

另记账：冲撞式的"移动 20+ 尺才有额外伤害"需要带 `requires` 的伤害段，攻击契约
现在只收 1–2 段且键集是 `{dice, type}`——那是一次契约扩展，不属于本批。

## 5. S0-MM8d 的实测口径（2026-11-30）

之前排期写的"31 只"是"凡提到 Multiattack 的怪"，不是"能靠这个机制进库的怪"。按 CR ≤ 5
逐条核过：**Multiattack 缺口共 24 只**，分四类。

| 类 | 数量 | 例子 | 状态 |
|---|---|---|---|
| 三段连击 | 1 | Giant Scorpion `two Claw attacks and one Sting attack` | ✅ `464b8182` |
| 逗号名单池 | 1 | Merrow `using Bite, Claw, or Harpoon in any combination` | ✅ `464b8182` |
| **`replace one attack with a use of X` / `makes N attacks and uses Y`** | **16** | Gladiator、Chuul、Lamia | ⬜ 需契约改动 |
| 其它（动态头数、条件分支） | 6 | Hydra `as many Bite attacks as it has heads`、Golem `or three Slam if it used Hasten` | ⬜ 不做 |

**为什么第三类要单独一片**：`Multiattack` 的 part 现在只能引用**攻击**（`attack_id`），
而这 16 只引用的是**动作**（`save_action`）。要支持它得改三处：part 允许 `action_id`、
`_multiattack_parts` 的返回形状、`_multiattack_events` 里把结果行交给 `_save_action_events`
——而后者会自己发 `action.spent`，在 Multiattack 里会重复扣动作，得先把"结算一次豁免动作"
抽成不扣动作的内核。

**收益**：做完之后当场只多进 **Gladiator 一只**——其余 15 只引用的动作本身还映射不了
（"each creature" 区域动作、或条件落不了地）。所以这条应排在 MM8e（save 动作区域与条件）
**之后**，那时 16 只里的大多数才会同时满足。

实测各机制的"每片解锁量"，供重新排期参考：

| 切片 | 机制 | 当场解锁 |
|---|---|---|
| MM8a | `until_stand` + rider 解析修正 | **+5**（并入 Otyugh −1） |
| MM8b | 条件免疫 | 0（数据正确性，21 条带上） |
| MM8d（本片） | 三段连击 + 逗号池 | +2 |
| MM8h | Parry 印刷值 | 0（正确性，4 只的数值现在来自原文） |
| MM8c | 解除通道三种 | +3 |
| MM8d 剩余 | 动作型 part | +1（做完 MM8e 后约 +7） |
| MM8f | 特质闭集五个 | +? （未测） |

## 6. S0-MM8e：save 动作的多目标与区域声明

### 6.1 做的是什么

| 层 | 改动 |
|---|---|
| 意图 | `target_ids`（1..20）与旧的 `target_id` 并存；两者同时出现**拒绝**，不挑一个 |
| 结算 | 每个目标各掷一次豁免、各吃一份结果行；`action.spent` 仍只发**一条** |
| 契约 | 动作可声明 `area: {shape, size_ft, width_ft?}`，形状闭集 6 种 |
| 投影 | actor view 带着 `area`；界面才知道这个动作能一次点名多个 |
| 导入器 | 从原文抄区域（`each creature in a 15-foot-long, 5-foot-wide Line` 等） |

### 6.2 明确**不**做：几何

位置模型是**一维整数**（`_position` 返回 `int`），锥形/线形里"谁在里面"算不出来。
所以 `area` 只是**事实与界面依据**，引擎不据它判定命中。谁在区域里仍由调用方点名，
与 `attack` 选目标同理。GAP-40 因此只关掉"没有多目标"，不作废"没有几何"。

写这条界线的原因：把声明当判定，会让一次 15 尺锥形吐息打到它其实够不着的人——
那是**新增的**正确性问题，比"只能打一个"更糟。

### 6.3 一条守卫

没有 `area` 声明的动作**只能打一个**：`target_ids` 多于 1 时拒绝，而不是默默多打。
这条是"目录里宣称单体、引擎悄悄群伤"的反向漏洞。

### 6.4 内容结果

| 项 | 变化 |
|---|---|
| 条目数 | 167 → 167（不变） |
| 带 `area` 的 save 动作 | 0 → **11** 条 |
| 已入库的幼龙 | 三只的吐息第一次带上印刷区域（Line 15/20/30 尺） |

### 6.5 验收

- `tests/rulesets/test_dnd2024_save_actions.py` 新增 5 条（两目标各掷各吃、单体拒多目标、
  同目标重复被拒、两种写法并存被拒、区域进 actor view）
- 导入器新增 2 条（区域四种写法、单体不带 area）
- `tests/rulesets` 全量：见下

## 7. S0-MM8f：Multiattack 的动作型 part（A/B/C/D 四种句式）

### 7.1 四种句式（实测，全库 57 处提到动作）

| 类 | 句式 | 例 | 需要什么 |
|---|---|---|---|
| **A** | `makes N attacks and uses X` | Chuul、Mummy、Roper | **action part**（固定附加） |
| **B** | `makes N attacks. It can replace one/two attacks with a use of X` | Gladiator、Young Brass Dragon | action part + `choice` 两分支（已有） |
| **C** | 池 + `replace one attack with an X attack` | 5 只狼人 | `pool.at_most`（已有），**纯解析** |
| **D** | 整组二选一且两分支次数不同 | Barbed Devil | `choice`（已有），**纯解析** |

A 与 B 是同一个原语：`action_id` 作为 part。A 直接放进 `combo`；B 用 `choice` 出两个分支
（"不替换"与"少一次攻击 + 一个 action part"）。拆成两片会把解析/校验/结算各写两遍。

### 7.2 action part 的契约

- part 形状 `{action_id, count}`，`count` 1..2（`Antennae twice` 是唯一需要 2 的）；
- `action_id` 必须解析到**本生物自己的** `save_action`（跨生物引用会借走别人的数值）；
- `count` 只影响"同一个动作在一次连击里做几次"，不影响攻击总数上限；
- 攻击总数上限（6）只数 attack part。

### 7.3 动作不可用时：跳过，并说明原因

全库只有 4 处涉及，**A 占 3 处**：

| CR | 类 | 生物 | 动作 | 限制 | 原文是否写 "if available" |
|---|---|---|---|---|---|
| 17 | A | Sphinx of Valor | Roar | **3/日** | **没写** |
| 10 | A | Aboleth | Consume Memories / Dominate Mind | 无限次 | 写了（指"有没有合法目标"） |
| 3 | A | Doppelganger | Unsettling Visage | **充能 6** | 写了 |
| 6 | B | Chimera | Fire Breath | **充能 5** | 写了 |

规则文本在 Sphinx of Valor 上是有问题的：`uses Roar` 没写"若可用"，而 Roar 每天只有 3 次，
第 4 次使用这条 Multiattack 时**按字面无法执行**。处理口径（维护者定）：

> **动作耗尽时跳过该 part，只做前面的攻击**，并发一条带原因的 `part_skipped` 事件。
> A 与 B 同一条规则；B 的分支在可用性投影里额外标为不可选。

这条要同时在代码与数据注释里写明"原文如此、我们这样处理"，避免下一个人以为是漏实现。

### 7.4 不做

- Aboleth 那种"目标须处于某状态"的可用性谓词：不建模（需要目标谓词框架）。Aboleth 目前
  另有缺口，不会进目录。
- 范围/几何仍然按 MM8e 的界线：action 与 attack 一样，由调用方点名目标。

### 7.5 验收目标

- 引擎：action part 在 `combo`、`choice` 两种形状下都能结算；耗尽时跳过并留痕；
  `action.spent` 仍只一条，`action.used` 每个动作 part 一条（消耗次数）。
- 导入器：A/B/C/D 四类句式各有用例；C/D 的产物不新增契约。
- 目录：gladiator 进库（唯一"只差 Multiattack"的怪）；狼人仍因 Shape-Shift 缺。

## 8. S0-MM8f 审核后修补（`96...` 之后一次提交）

独立审核对 `eb27bf05` 的结论是"不建议按当前状态合入"，两条引擎级缺陷属实。

### 8.1 已修

| 级别 | 问题 | 修法 |
|---|---|---|
| 严重 | 动作型 part **不看目标是否已死**，会对尸体掷豁免、白烧日限、挂条件 | 结算循环里 action 分支先查 `remaining_hp`，与攻击同一条 `truncated(reason=target_defeated)` 收尾；并把动作造成的 `resource.changed(hp)` 回写 `remaining_hp` |
| 严重 | **只含动作 part 的 Multiattack 不花动作**（`attack.spent` 由第一击发出） | 契约层要求每个形状至少一个 attack part（`parts_of` 的 `total < 1` 即拒） |
| 重要 | `count=2` 只读一次 usage 快照，1/日 的动作连做两次；跨 part 同名动作可累计超 2 | 结算内维护 `used_this_batch` 自行推演可用性；契约层按 `action_uses` 跨 part 累计上限 2 |
| 重要 | 测试用手改 `usage` 制造"耗尽"，绕过了真实记账 | 新增"换轮次连打两次自然耗尽"用例，断言账本 `used/available` 真的变了 |
| 重要 | 投影不标"分支不可选" | `available_intents` 增加 `unavailable_choice_ids` |
| 重要 | `green-dragon-wyrmling` 的 `save-1 → save-0` 是未声明的 id 变更 | **接受并声明**：save 动作的 id 现在只按"第几个 save 动作"编号，不再受 Multiattack 是否解析影响；同时 `map_actions` 改回**按声明顺序**输出，11 条既有条目的顺序不再变动 |

### 8.2 未修（记在这里，避免下次重新发现）

- ~~**A2**：`proficiency_bonus` 被 `or 2` 落成 2~~ —— 已在 S0-MM8i 修掉（见 §9）。
- **A2**：`reach 5 ft. or range 20/60 ft.` 被压成 `range:5, long_range:60`，丢了 20 尺常规射程。攻击档案没有"近战/远程双档"，属契约缺口。
- ~~**A7**：区域动作当 part 只打一个目标~~ —— 已在 S0-MM8k 改为**契约拒绝**（见 §11）。
- ~~**A8**：action 施加的条件不反馈给同批后续攻击~~ —— 已在 S0-MM8k 改为**契约拒绝**（见 §11）。
- **A5**：B 类"replace one attack"固定从**尾部**扣减（已在代码注释写明是建模限制：意图面没有"替换第几击"）。
- ~~**A6**：分支名撞名 / `twice` 误判~~ —— 已在 S0-MM8k 修掉（见 §11）。

## 9. S0-MM8i：熟练加值按挑战等级给

feed 把 `proficiency_bonus` **全部给成 `null`**，导入器一句 `or 2` 于是让所有怪都拿 +2。
CR 5 起应为 +3，而 `8 + PB + 属性调整` 正是怪物自算 DC 的地方（擒抱、推撞、骑乘豁免、
部分 rider 豁免），所以 CR 5 那只的 DC 一律低 1。

### 9.1 落点

| 位置 | 内容 |
|---|---|
| `monsters/catalog.py` | `PROFICIENCY_BONUS_BY_CR` + `proficiency_bonus_for_cr(label)`：表的**家** |
| `scripts/rulesets/import_srd_beasts.py` | 复述同一张表（导入器不 import 引擎）；**原文印了加值就照原文**，否则按 CR |
| 测试 | 两侧表逐档对照；目录里每条 `proficiency_bonus` 必须等于其 CR 隐含值 |

表：CR 0–4 → +2、5–8 → +3、9–12 → +4、13–16 → +5、17–20 → +6、21–24 → +7、
25–28 → +8、29–30 → +9。读不出 CR 时按 +2（fail low）。

### 9.2 数据变化

目录 168 条不变；**只有 4 条 CR 5 条目**的 `proficiency_bonus` 从 2 变 3：
`giant-shark`、`hill-giant`、`triceratops`、`gladiator`。

### 9.3 影响面

- Parry **不受影响**：S0-MM8h 之后它读的是原文印刷值，不再读 PB。
- rider 豁免 DC、擒抱/推撞 DC 会 +1 —— 这是修正，不是回归。
- ~~`reach 5 ft. or range 20/60 ft.` 仍被压成一档~~ —— 已在 S0-MM8j 修掉（见 §10）。

## 10. S0-MM8j：近战 / 远程两档射程

原文 `Melee or Ranged Attack Roll: +7, reach 5 ft. or range 20/60 ft.` 是**两档**：
贴身 5 尺用近战，超出去按投掷 20 尺常规 / 60 尺长射程。导入器此前只留一档，
于是要么丢 20 尺常规射程（`range:5, long_range:60`），要么让这只怪贴身也算远程
（`range:20`）。

### 10.1 契约

| 字段 | 含义 |
|---|---|
| `range` | **近战触及**（能贴身打到多远）；没有近战形态时才是"唯一射程" |
| `long_range` | **最远可达**（两档并存时取 max，射程校验与可达性都读它） |
| `ranged` | 可选，`{range, long_range}`：投掷/远程那一档；**只有两档并存时才写** |

`ranged` 要么两档俱全且 `range <= long_range`，要么不写——半个形状比没有更危险。

### 10.2 一处必须同时改的判定

`attack_range_disadvantage` 原本用 `range`/`long_range` 算"超出常规射程但仍在长射程"。
两档并存时 `range` 变成 5，10 尺投矛会被判成长射程劣势。现在：距离超过触及就是在用
远程档，边界换成 `ranged.range` / `ranged.long_range`。
`check_modes` 的预览以前自己抄了一遍这段算式，现在调用同一个函数。

### 10.3 数据

目录 168 条不变；**11 条**条目的 11 个攻击第一次带上 `ranged`：

- `gladiator` 的 Spear、`goblin-minion` 的 Dagger 等：`range` 仍是 5（触及），补 `ranged{20,60}`；
- `bugbear-warrior` 的 Light Hammer：`range` 20 → 10（它的触及是 10 尺）。

条目数、`skipped`、`incomplete` 都不变。

## 11. S0-MM8k：审核 A5–A8 的四条边角

| 项 | 处理 |
|---|---|
| **A6** 分支名撞名 | 首词相同（`hurl-flame` / `hurl-rock`）时加序号消歧，不再整条丢弃 |
| **A6** `twice` 误判 | 只在 `uses X twice` 那一段里找，不再扫全句 |
| **A7** 区域动作当 part | **契约拒绝**（`area action`），导入器同口径不产出，账本写 `Multiattack (area action)` |
| **A8** 动作施加条件后又打攻击 | **契约拒绝**（`action that changes the target`），账本写 `Multiattack (effect ordering)`；动作在最后（SRD 的常见写法）照常导入 |
| **A5** 尾部扣减 | 不改行为，把"这是建模限制"写进 `_drop_attack_part` 的 docstring |

为什么 A7/A8 选"拒绝"而不是"实现"：
- A7 要的是"一个 part 影响多个目标"，那是 MM8e 明确排除的几何/多目标边界；
- A8 要的是把动作施加的条件回灌进同批后续攻击读的角色快照，等于在批内做一次局部
  apply，比拒绝风险大得多。
两条都是 fail closed：**宁可这只怪不进库，也不让它按错的语义上场**。
