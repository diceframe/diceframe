# S0-MM10A：附赠动作换标准动作

> 任务书。2026-12-02。基线：`main`（#989 已合；#990 / #992 在评审）。
> 前置：MM9A 的 `cost` 字段。

## 1. 问题

七只怪的 stat block 把"做某个标准动作"印在附赠动作位上：

```
The goblin takes the Disengage or Hide action.      (Nimble Escape ×4)
The vampire takes the Dash or Disengage action.     (Deathless Agility ×2)
```

三个标准动作（Dash / Disengage / Hide）引擎都已经有对应意图，附赠动作的池也已经在
MM9A 里通了。缺的是**两者之间的一根线**：没有任何声明能说"这次 Disengage 花的是
附赠动作"。

## 2. 事实

- `_basic_action_events(combat, intent_type, actor_id, *, spend_action=True)` 与
  `_hide_events(..., *, spend_action=True)` **都已经有 `spend_action=False` 的开关**，
  但全仓没有任何调用方用它。钩子早在，没接线。
- `_intent_choice()`（`validation_choices.py`）把 `dash` / `dodge` / `disengage` /
  `hide` 一律映射成 `"action"`。Abjure Foes 的 Frightened 限制读它——所以转换型动作
  如果还报 `"action"`，会被这条限制误伤。
- 投影里这三个动作挂在 `has_action` 下（`availability.py:420`），与 actor 种类无关：
  敌人本来就能 Dash，只是得花掉整个动作。
- 数据侧：`(Bonus Action: conversion)` 在 CR ≤ 5 目录里是 **9 处提及 / 4 只单缺口**
  （goblin-minion、goblin-warrior、panther、tiger），加上 vampire-spawn /
  vampire-familiar 的 Deathless Agility 共 6 只；goblin-boss 已在库，缺口不在此列。

## 3. 契约

新动作 kind：

```json
{
  "id": "convert-0", "name": "Nimble Escape", "kind": "convert_action",
  "cost": "bonus_action",
  "grants": ["disengage", "hide"]
}
```

- `grants`：1–3 项，闭集 `{"dash", "dodge", "disengage", "hide"}`，不得重复；
- `cost` 取 `ACTION_COSTS`，缺省 `"action"`（数据事实优先，不猜）；
- 不接受 `only_in_forms`：当前七只都不带形态前置，多一个字段就多一处没人验证的语义。

意图**不新增动词**：就用现有的 `dash` / `disengage` / `hide`，附加 `action_id`：

```json
{"type": "disengage", "actor_id": "enemy:goblin-1", "action_id": "convert-0"}
```

## 4. 为什么不是新意图

投影必须等于客户端能发的东西。MM9C 的 `grant_move` 一开始投影成自己的 kind，被维护者
改成投影成 `move` + `action_id`；这一片从一开始就按那个结论做：**动作是成本声明，不是
新的动词**。

## 5. 结算

`action_id` 存在时：

1. 扣声明里的池（`action.spent`，`resource` 来自 `cost`）；
2. 再走既有结算，`spend_action=False`（否则会再扣一次动作）；
3. `grants` 必须包含这次意图的动词，否则拒绝——声明是"能做哪几件事"的唯一答案。

## 6. 校验

- 声明解析：`action_id` 必须解析到本 actor 的 `convert_action`；
- `grants` 成员检查（第 5 节第 3 条）；
- 通用动作门（`validation.py` 的 `required`）读声明：`cost == "bonus_action"` 时不要求
  `action` 池；
- `_intent_choice` 同步：带 `action_id` 的这三种意图返回 `"bonus_action"`。

## 7. 投影

在敌人动作用户区列出**每个被授予的动词**，各成一条：

```json
{"type": "disengage", "action_id": "convert-0", "cost": "bonus_action", "label": "Nimble Escape"}
```

`hide` 仍带它自己的可用性门槛（需要遮蔽/掩护），不可用时给 `unavailable_reason`——
转换不改变 Hide 的前提。

## 8. 导入器

- 文本 `takes the (Dash|Dodge|Disengage|Hide)(, (…))* or (…)? action` → `convert_action`；
- 只认纯转换：正文里若还有别的效果（豁免、位移、条件），整条不解析；
- 缺口文案 `(Bonus Action: conversion)` 随之消失。

## 9. 验收

- 一维与网格各一条：转换型 Disengage 扣附赠动作、不扣动作、`disengaged` 条件生效；
- 附赠动作已花时被拒，文案是 bonus action；
- 授予清单之外的动词被拒（声明 `["disengage"]` 却发 `hide`）；
- 投影条目 `type` 是客户端真能发的动词（不是 `convert_action`），并带 `action_id`；
- Abjure Foes 的 Frightened 限制把转换型动作算作附赠动作；
- 目录条数不变（173）：这 6 只此前都以 incomplete 入过库，本片让其中 **5 只**
  （goblin-minion / goblin-warrior / panther / spy / tiger）变成完整，
  另有 4 只（goblin-boss / saber-toothed-tiger / vampire-familiar /
  vampire-spawn）少了这条缺口但仍卡在别处。

## 10. 不做

- Cunning Action（玩家特性，走 `class_capability`，已有通道）；
- 反应型转换（`Uncanny Dodge` 之类，反应有独立机制）；
- 授予清单里出现 `attack` / `cast_spell` 等"带参数的动作"：转换只对无参动词成立。
