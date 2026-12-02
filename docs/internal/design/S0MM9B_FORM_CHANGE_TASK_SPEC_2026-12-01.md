# S0-MM9B：形态转换

> 任务书。2026-12-01。基线：`main`（PR #977 之后）。前置：MM9A 的 `cost` 字段。

## 1. 问题

`Shape-Shift` 是 stat block 里的一个动作，但引擎里**没有敌人形态这个概念**。
现有唯一形态机制是 Wild Shape，而它是**角色级**的，`reducer.py:399` 明确写着：

```python
if kind != "player" or raw_id not in snapshot["characters"]:
    raise EventBatchError("only an existing player can change shape")
```

敌人形态与 Wild Shape 的**宿主不同，语义并不相反**：Wild Shape 挂在角色上，因为角色
对象跨遭遇存在、而变形持续数小时；敌人没有持久对象，它唯一的容器是 `combat["enemies"]`
（`combat.started` 会整份重建；`combat.ended` 并**不清** `enemies`，只清 economy 与位置
姿态类账本，所以敌人状态的生命周期是"两次 combat.start 之间"，不是"战斗期间"）。
实现形状两者一致——都是"在 actor 状态里放一份 form payload"，差别只在容器。这条要写进
注释，避免照抄 Wild Shape 的落点把敌人形态写成角色级状态。

## 2. 事实

### 2.1 原文（CR ≤ 5，全部 8 只）

7 只的形状是同一句：**"other than its size, its game statistics are the same"**——
即变形只改尺寸，不换 stat block，不需要新的攻击表。

| 只 | 形态与尺寸 | 是否有速度差异 |
|---|---|---|
| Werewolf | Large hybrid / Medium wolf / 真身 | 无 |
| Werebear | Large hybrid / Large bear / 真身 | 无 |
| Wererat | Medium hybrid / Small rat / 真身 | 无 |
| Weretiger | Large hybrid / Large tiger / 真身 | 无 |
| Doppelganger | Medium 或 Small Humanoid / 真身 | 无 |
| Night Hag | Small 或 Medium Humanoid / 真身 | 无 |
| Mimic | Medium 或 Small 物件 / 真 blob | 无 |
| Succubus | Medium 或 Small Humanoid / 真身 | **Fly Speed 只在真身** |

另有 3 只（CR 1–13）**明确按形态区分速度**，是 `speeds` 覆盖的直接证据：

```
Imp:     rat (Speed 20) / raven (20, Fly 60) / spider (20, Climb 20)
Quasit:  bat (10, Fly 40) / centipede (40, Climb 40) / toad (40, Swim 40)
Vampire: Tiny bat (Speed 5, Fly 30) / Medium mist (Speed 5, Fly ...)
```

`imp` 与 `quasit` **已经在目录里**（CR 1 的 incomplete），现在 `Shape-Shift` 只是账本上的
一条缺口——不做形态，它们就一直是"数据说会变形、引擎里不会"。

### 2.2 形态限定的消费者有两个，不是一个

| 消费者 | 例 | 现状 |
|---|---|---|
| 动作前置 `limited_to_form` | Weretiger 的 `Prowl (Tiger or Hybrid Form Only)` | feed 里有这个字段，导入器丢弃 |
| 特质前置 | Mimic 的 `Adhesive (Object Form Only)` | 同上，缺口写成 `Adhesive (Object Form Only)` |

所以形态不是"只服务 Shape-Shift"，它同时是这两类条目的前提。

### 2.3 尺寸与占据：独立但**尚未接线**

- 一维模式下区域判定是 `|pos − origin| ≤ reach`，**尺寸完全不参与**（`obscurement.py:110`）；
- 网格模式下占据是 position 的 `footprint: {w, h}`，`occupied_cells()` 由它推导，用于重叠 /
  移动 / 推撞阻挡（`spatial.py:168`）；
- **但 `size` 不驱动 `footprint`**：`footprint` 是战斗开始时从战术场景 token 读的
  （`webui/services/ruleset_gameplay.py:568`），stat block 的 `size` 没有任何地方用到。
  也就是说，网格里让狼人变成 Large，它仍然占 1 格。

结论：尺寸与 AoE 几何**互不依赖**（两条独立数据链），但需要一条 `size → footprint`
的纯函数把两者接上，否则变形在网格中没有实际后果。

### 2.4 视图

`view.py:156` 已经投影 `"size"`；`speeds` 在目录条目里是字典，视图里只有单值 `speed: int`。
形态要覆盖的正是这两个字段。

## 3. 契约

新动作 kind：

```json
{
  "id": "form-0", "kind": "form_change", "cost": "bonus_action",
  "forms": [
    {"id": "hybrid", "size": "large", "speeds": {"walk": 40}},
    {"id": "wolf",   "size": "medium"}
  ]
}
```

- `forms` 2..3 项，`id` 为 `[a-z0-9][a-z0-9_-]{0,31}`，不得重名；
- `size` 必填，取 `SIZE_CODES` 闭集；
- `speeds` 可选：只写**与 stat block 不同**的项，缺省继承 stat block 的 `speeds`（不是清空）；
- 回到真身不单独声明形态，用意图里的 `form_id: null` 表示（未变形态，尺寸与速度回落到
  stat block）。

`limited_to_form` 进契约：动作与特质可选声明 `"forms": ["hybrid", "wolf"]`，未变形时匹配
`null`。声明了却引用不存在的形态 id → 加载期拒绝。

## 4. 结算

- 意图：`form.change`，字段 `{actor_id, form_id | null, action_id}`；
- 事件：`dnd2024.form.changed {actor_id, form_id, size, speeds?}`；
- 归约：写 `combat["enemies"][id]["form"] = {form_id, size, speeds?}`；`form_id` 为
  null 时删除该键；
- `_actor_view`（敌人分支）在 `size` / `speed` 上应用形态覆盖；
- 网格模式：同批发出 `dnd2024.position.changed`（或既有的移动事件）把 `footprint`
  改成 `footprint_for_size(size)`；一维模式什么都不做。

## 5. 尺寸 → footprint

纯函数 `footprint_for_size(size) -> {"w": n, "h": n}`：

| size | 格数 |
|---|---|
| tiny / small / medium | 1 |
| large | 2 |
| huge | 3 |
| gargantuan | 4 |

放在 `spatial.py`，只被"位置变更"调用；**不做反向推断**（不给 token 尺寸反推生物体型）。

## 6. 校验

- `form.change` 必须是当前回合、actor 是敌人、`action_id` 解析到 `form_change`；
- `cost` 对应的池必须还有（MM9A 的机制）；
- `limited_to_form`：动作 / 特质声明了形态集合时，当前形态不在集合里 → 该动作不可用
  （投影与校验同源，两处共用一个判定函数）。

## 7. 投影

- `available_intents` 的敌人动作条目带 `forms`（当前形态与可选形态），让界面知道
  "这个动作现在能不能用"；
- 变形动作本身投影可选形态列表（含"真身"）。

## 8. 导入器

- `action_type == "BONUS_ACTION"` 且文本匹配 `shape-shifts into …` → `form_change`，
  从原文解析每个形态的尺寸；
- 文本里出现 `Speed N ft.` / `Fly N ft.` 等 → 写进该形态的 `speeds`；
- `(X Form Only)` 后缀：从动作名解析成 `forms` 前置，不再当成缺口；
- 解析不出尺寸的形态 → 整条不映射，缺口写 `Shape-Shift (form size)`。

## 9. 验收

- 狼人四只进目录（Werewolf / Werebear / Wererat / Wereboar），`weretiger` 仍因 `Prowl`
  （位移片段，属 MM9C）留在外面；
- `imp` / `quasit` 的 `Shape-Shift` 从账本消失，成员不变（它们本来就在）；
- 变形后 `size` 生效：对它的 `size_at_most` 判定改变（如 Constrict 只对 Medium 及以下）；
- 网格模式下变形同时改变占据格数，且不越出棋盘（越界要拒绝整批，不是夹到边界）；
- 下一次 `combat.started` 重建时敌人形态消失（不得写进 character）；`combat.ended`
  不清 `enemies`，这一条以 `combat.start` 为界，不以 `combat.end` 为界；
- Mimic 的 `Adhesive (Object Form Only)` 变成可判定前置，缺口消失。

## 9.1 实现时的偏差（2026-12-01）

- **`limited_to_form` 没有随本片落地。** 唯一两个样本（Weretiger 的 `Prowl`、Mimic 的
  `Adhesive`）各自还卡在别的缺口上，形态前置没有消费者，先做等于写一段没人调用的
  判定。留在账本里，与它们各自的形状一起做。
- **`speeds` 只投影到 `speed`（步行）。** 飞行/游泳/攀爬出现在 Imp/Quasit 的形态里，
  已存进声明，但移动预算读的是 `speed` 这一个值；把 fly/swim 接进移动规则是另一件事。
- **`gameplay_view` 的 actor 不带 `size`。** 尺寸只在 `_actor_view` 里；本片不动公开
  视图的形状，避免顺手改前端契约。
- **形态没有走 `class_capability`。** Wild Shape 在 main 上已经并入那条路径；敌人的
  Shape-Shift 是 stat block 动作，与"哪个职业授予什么"无关，所以是独立意图。

## 10. 不做

- Wild Shape 的任何改动（角色级通路不动，只在注释里点明两者相反）；
- 形态对装备的影响（原文 "equipment isn't transformed"；我们没有装备模型）；
- 形态对条件 / 擒抱的清理（规则没写，保持现状）；
- 形态改变攻击表（7/8 的原文明说 stats 不变；有反例再开片）；
- Vergence / 多重形态嵌套。
