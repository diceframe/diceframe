# Grappler 专长任务书

- 日期：2026-12-01
- 状态：实现中
- 前置：擒抱的完整语义（#958 已合，main 上可直接依赖）
- 关联：徒手打击的三个选项 `docs/internal/design/UNARMED_STRIKE_OPTIONS_TASK_SPEC_2026-11-30.md`

---

## 1. 规则文本（SRD 5.2.1 p87，Grappler）

> **Prerequisite:** Level 4+, Strength or Dexterity 13+
>
> You gain the following benefits:
>
> - **Punch and Grab.** When you hit a creature with an **Unarmed Strike** as part of the **Attack action**, you can use both the **Damage** and **Grapple** options.
> - **Attack Advantage.** You have **Advantage on attack rolls** against a creature **Grappled by you**.
> - **Fast Wrestler.** You don't have to spend extra movement to move a creature **Grappled by you** if the creature is your size or smaller.

## 2. 现状

### 2.1 专长本身

`content/feats/grappler.json` 目前只有：

```json
"automation_level": "guided", "category": "general", "minimum_level": 4,
"requires": [{"kind": "ability_minimum", "any_of": {"str": 13, "dex": 13}}],
"ability_increase": {"allowed": ["str", "dex"], ...}
```

没有 `parameters`，**三条增益零实现**（`grep -rn grappler src/rulesets/dnd2024/` 只有片 A 的注释与 `unless_target_grappler`，与专长无关）。

### 2.2 片 A 已经提供的接口（main 上）

| 接口 | 位置 | 用途 |
|---|---|---|
| `_unarmed_option_events(...)` | `martial_actions.py` | 命中后的 Grapple / Shove 结算；Punch and Grab 在这里加伤害 |
| `_hit_settlement_events(...)` | `hit_resolution.py` | 伤害结算；Punch and Grab 复用同一条 |
| `combat.grapples[target] = {by, dc, ...}` | reducer | "被你擒抱"的权威事实 |
| `condition.applied(grappled)` 的 `source_actor_id` | 片 A | 条件的施加者 |
| `_drag_costs_extra(instance, combat, actor, drag_id)` | `validation.py` | 拖拽价格；Fast Wrestler 在这里免价 |
| `size_at_most_step(size, base)` | `primitives.py` | 体型比较 |

### 2.3 参数机制

已实现专长的做法：`content/feats/<id>.json` 的 `parameters` + `parameter_registry.py` 的 `ParameterSpec` + `feat_parameters.py` 的读取函数。三个现成例子：`two_handed_melee_damage_die_minimum`（GWF）、`weapon_damage_rerolls_per_turn`（Savage Attacker）、`light_extra_attack_second_weapon`（Dual Wielder）。

## 3. 设计

### 3.1 三个参数

```json
"parameters": {
  "grapple_with_unarmed_damage": "punch_and_grab",
  "grapple_attack_advantage": "against_held",
  "grapple_drag_free": "same_size_or_smaller"
}
```

三个都用 `str` 闭集而不是 `bool`：值与语义一起声明，未知值在加载期就被拒绝（与 `light_extra_attack_second_weapon` 同一套做法）。读取函数都放 `feat_parameters.py`。

### 3.2 Punch and Grab

`_unarmed_option_events` 的 grapple 分支，在施加条件之前：若角色带 `grapple_with_unarmed_damage`，先按普通伤害结算走一遍（`_hit_settlement_events`），再施 `grappled`。

顺序的意义：伤害先落地，豁免后掷。**不是**"伤害 + 再掷一次命中"——规则说的是同一个命中同时满足两个选项。

### 3.3 Attack Advantage

`attack_sources()` 已经处理"条件在攻击者身上"的 `attack_modes`，但这条**不来自条件**：攻击者并没有被施加什么，优势来自目标的 `grapples[target].by == 攻击者`。

所以落点是 `_attack_check_mode` 的调用处（`attack_resolution` 里组装 `attack_sources` 的地方），加一条：

```python
if feat has grapple_attack_advantage and combat.grapples.get(target_id, {}).get("by") == actor_id:
    sources.append({"code": "grappler", "mode": "advantage"})
```

**为什么不用条件**：给攻击者挂一个"对 X 有优势"的隐形条件会污染条件表（它没有 id、没有时长、也不是规则里的状态）。账本本来就是这条规则的事实来源。

### 3.4 Fast Wrestler

`_drag_costs_extra` 开头加：

```python
if feat has grapple_drag_free:
    return False
```

注意它比规则自带的例外**更宽**：规则例外是"目标 Tiny 或抓人者更大"，Fast Wrestler 是"目标体型 ≤ 你"。两者都落到"免加价"，所以返回 False 即可，但**要在同一个函数里**，不能各写一份价格计算。

### 3.5 参数读取的位置

`feat_parameters.py` 新增三个函数，签名与现有一致：`(definitions, character) -> str`，无专长时返回 `""`。combat 侧只问"有没有这个值"，不自己判断专长是否在 build 里。

## 4. 数据与 schema

- `content/feats/grappler.json`：`automation_level` 从 `guided` 改为 `deterministic`，新增 `parameters`；
- `parameter_registry.py`：三个 `ParameterSpec`（stage 都是 `combat`）；
- 无存档 schema 变更（专长参数随角色 build 走，已有机制）。

## 5. 边界

- **不改** Grappled 条件本身（它的三条在 #958 已完整）；
- **不动** `_drag_costs_extra` 的规则例外（Tiny / 更大）——Fast Wrestler 是叠加在上面的另一条免价理由；
- **不做** "Punch and Grab 用于不是 Attack action 的徒手打击"（如借机攻击）——规则限定 Attack action，而引擎里攻击意图的来源已有区分，实现时按既有字段判断，不新增意图字段；
- **不做** 专长的 UI（`automation_level` 改 deterministic 后由既有面板流程处理）。

## 6. 验收矩阵

1. 无专长时，`grapple` 选项**不造成伤害**（沿用 #958 的行为，逐字不变）；
2. 有专长时，`grapple` 命中 → 事件流里**同时有** `resource.changed(hp)` 与 `condition.applied(grappled)`；
3. 有专长时，豁免失败仍施条件（伤害与条件互不影响）；
4. 有专长、对**被我擒抱**的目标攻击 → `advantage_mode == "advantage"`，来源含 `grappler`；
5. 有专长、目标**不是我擒抱的** → 无该来源；
6. 无专长、目标被我擒抱（不可能，除非别的来源） → 无该来源；
7. 有专长、拖拽同体型或更小 → `movement_cost` 等于距离（免加价）；
8. 有专长、拖拽更大目标 → 仍然加价（专长只管"你的体型或更小"）；
9. 无专长、拖拽更大目标 → 加价（沿用 #958）；
10. 三个参数在加载期拒绝未知值。

## 7. 施工顺序

1. 参数注册 + `feat_parameters.py` 三个读取函数 + 内容声明；
2. Punch and Grab（结算顺序）；
3. Attack Advantage（攻击检定来源）；
4. Fast Wrestler（价格）；
5. 测试（10 条）。

## 8. 已知风险

- **伤害与条件的顺序**：先伤害后豁免，意味着目标可能在"已被打死"的情况下还要掷豁免——`_hit_settlement_events` 之后目标 HP 可能 ≤ 0，`condition.applied` 应当跳过（实现时确认既有约定：`_hit_condition_events` 有没有这个保护）；
- **`attack_sources` 的签名**：它现在不接收 combat，加 advantage 来源要么改签名（影响所有调用点），要么在调用处追加——倾向前者如果调用点少，否则后者；
- **参数读取的失败模式**：`feat_parameters` 的函数在角色没有该专长时返回 `""`，combat 侧必须按 `""` 处理成"没有这个能力"，不能当成"未知值"报错。
