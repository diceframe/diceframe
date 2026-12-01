# S0-MM9A：附赠动作预算

> 任务书。2026-12-01。基线：`main`（PR #977 之后）。
> 这一片只回答一件事：**一次怪物动作花哪个池**。它不新增任何动作形状——
> 形态（B）与位移（C）是独立两片，各自叠在它的 `cost` 字段上。

## 1. 问题

引擎每回合给每个敌人发 `bonus_action: 1`（`combat/engine.py:1007` 的
`_fresh_economy`），但**没有任何敌人动作能花它**：

- `INTENT_TYPES` 里没有"用附赠动作做某个 stat block 动作"的类型；
- 敌人动作声明没有成本字段，`_spend_action_resource`（`saving_throws.py`）只返回
  `surge_action` 或 `action`；
- 导入器只映射 `action_type == "ACTION"`，其余整条记成缺口。

SDK 数据里一共 **76 个 `BONUS_ACTION` 动作**（全 CR），CR ≤ 5 的目录里体现为 **47 处**
账本提及。它们不是同一种东西：

| 类 | 例 | 只数 |
|---|---|---|
| **A. 预算转换** `takes the X action` | Goblin 三只、Panther / Tiger（Nimble Escape）、Vampire Spawn（Deathless Agility） | ~9 |
| **B. 位移片段** | Leap / Charge / Trampling Charge / Bubble Dash | ~15 |
| **C. 形态** | Shape-Shift | ~11 |
| **D. 施法** | Divine Aid、Spiritual Weapon | ~6 |
| **E. 附赠动作型存档** | Petrifying Gaze、Quick Grapple、Trample | ~6 |
| **F. 状态开关** | Ignited Illumination | 1 |

这一片只做**成本这一层**：让已有的 `save_action` / `multiattack` 能声明自己花附赠动作，
并把"池里还有没有"变成可校验、可投影的事实。A / B / C / D / E / F 六类形状的映射分别属于
后续切片（A 类转换与 E 类存档在 MM9D 之后；B 类在 MM9C；C 类在 MM9B）。

## 2. 事实

- `economy` 已含 `bonus_action`，且 `dnd2024.action.spent` 归约按 `resource` 字符串通用
  扣减、不足即 `EventBatchError`（`reducer.py:425-430`）。**不需要新事件。**
- 附赠动作的花费已有先例：`validation_forms.py:63` 对 `form.revert` / Wild Shape 检查
  `economy["bonus_action"] < 1`。
- 敌人动作的可用性投影在 `availability.py:433-471`（`save_action` 分支），目前只投影
  `targets` / `pool` / `choice_ids`，不含成本。
- 校验的公共入口是 `validation.py:1344`（"the action has already been spent"），它对所有
  意图统一看 `economy["action"]`。
- 数据：`action_type == "BONUS_ACTION"` 的条目在 `map_actions` 与 `unmapped` 里都被
  `!= "ACTION"` 直接跳过（`import_srd_beasts.py`）。

## 3. 契约

动作声明新增可选 `cost`：

```json
{"id": "save-0", "kind": "save_action", "cost": "bonus_action", ...}
```

- 取值闭集：`"action"`（默认，缺省即此）/ `"bonus_action"`；
- 允许出现在 `save_action`；`multiattack` 只允许 `"action"`（SRD 没有附赠动作连击，
  出现即拒绝，不猜）；
- 不允许 `"reaction"`：反应有独立机制，不走这条通路。

## 4. 结算

- `_spend_action_resource` 改为读声明：`cost == "bonus_action"` → `"bonus_action"`，
  否则保持现有的 surge/action 选择逻辑；
- `action.spent` 的 `amount` 恒为 1；
- **不新增事件类型**。

## 5. 校验

`validation.py` 的公共动作门（`1344` 附近）改为按意图推导所需资源：

| 意图 | 资源 |
|---|---|
| `save_action` / `multiattack` 且声明 `cost: "action"` | `action` |
| 同上但声明 `cost: "bonus_action"` | `bonus_action` |
| 其它 | 维持现状 |

错误文案要区分（"the bonus action has already been spent"），保持与
`validation_forms.py` 一致——前端按字符串做提示，改文案要同批 grep 前端。

## 6. 投影

`available_intents` 的敌人动作条目加 `cost`；`bonus_action` 已为 0 时不列出该动作。
理由与现有 `save_action` 的 `_action_usage` 门禁一致：不可用的东西不该出现在可选列表里，
否则玩家选了才被拒。

## 7. 导入器

- `map_actions` 接受 `BONUS_ACTION`，但**本片只映射 `save_action` 形状**——
  即与现有 `parse_save_action` 能解析的动作同形（有豁免、有结果行）的那些；
- 其余 `BONUS_ACTION` 仍然不映射，但缺口原因要写具体：
  `(Bonus Action: movement)` / `(Bonus Action: form)` / `(Bonus Action: conversion)` /
  `(Bonus Action: spell)`，而不是一律 `(Bonus Action)`；
- 已入库的 CR ≤ 1 条目（如 goblin 系列）缺口文案同步更新，不改变成员。

## 8. 验收

- 一条 `cost: "bonus_action"` 的 `save_action` 在附赠动作已花时被拒，错误文案是
  "the bonus action has already been spent"；
- 同一条在动作已花、附赠动作未花时**仍然可用**（两个池互不影响）；
- `action.spent` 的 `resource` 是 `bonus_action`，`economy.action` 不变；
- 投影中附赠动作耗尽后该动作消失；
- `multiattack` 声明 `cost: "bonus_action"` 被契约拒绝；
- 目录成员不变（这一片不新增怪物）。

## 9. 不做

- A 类"把动作换成附赠动作"的转换（Nimble Escape）：需要一次 `dash`/`disengage`/`hide`
  的代理执行，属于独立的形状；
- E 类附赠动作型存档里"每回合只有一次"的额外限制（Petrifying Gaze 的充能另算）；
- 传奇动作 / 巢穴动作的预算（那是第三种池，语义不同）；
- 反应：已有独立机制，不并入。
