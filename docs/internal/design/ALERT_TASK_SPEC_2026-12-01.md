# Alert 专长任务书（前半 + 文本标注）

- 日期：2026-12-01
- 状态：实现中
- 前置：无（不依赖在途 PR）
- 关联：`FEAT_TRACK_PROGRESS_2026-12-01.md`（专长线台账）

---

## 1. 规则文本（SRD 5.2.1 p87）

> **Alert**
>
> - **Initiative Proficiency.** When you roll Initiative, you can add your Proficiency Bonus to the roll.
> - **Initiative Swap.** Immediately after you roll Initiative, you can swap your Initiative with the Initiative of one willing ally in the same combat. You can't do this if you are Incapacitated or Unconscious.

## 2. 现状（调研结论）

### 2.1 前半（加 PB）：**已实现**

`character/derivation.py::derive_initiative_bonus`：

```python
if definition.parameters.get("initiative_proficiency_bonus") == "proficiency":
    total += proficiency_bonus
```

参数在 `alert.json` 里已声明（`"initiative_proficiency_bonus": "proficiency"`），派生层把它加进 `derived.initiative`，`_initiative_modifier` 读这个值。

**缺口**：该函数**没有任何直接测试**（`tests/` 里搜不到 `derive_initiative_bonus`），只有参数解析的单元测试（`test_feat_model`）。也就是说它工作与否，目前靠"建卡界面看起来对"。

### 2.2 后半（换先攻）：**不做，本片不实现**

原因（已与维护者确认）：

1. 引擎里**没有这个时间窗口**——`combat.start` 一个事件批同时产出「先攻顺序 + 首行动者 + 首回合经济」，不存在「先攻已定、回合未开始」的中间态；
2. 要接需要一个新阶段（`phase: "initiative"`），它会改到 `combat.started` 这个被视图、availability、前端多处读取的契约；
3. 换先攻还需要「AI 队友是否同意」的语义，而 AI 座位的决策现在是 **GM 代决**（`_window_assigned_to`），没有"AI 自己想不想"的基础设施。

这三件事各自都是独立的一片，塞进 Alert 会让它变成半成品的地基。

### 2.3 文本：**需要标注**

`locales/zh-CN/feats/alert.json` 的 `summary` 现在是完整两条规则，但第二条未实现——玩家点了会以为能换先攻。

## 3. 设计

### 3.1 代码：只补测试

`derive_initiative_bonus` 不动（它已经正确）。补一条端到端用例：

- 带 `feat:alert` 的角色，`derived.initiative` 比不带时**多出熟练加值**；
- 不带该专长时，数值不变。

### 3.2 文本：保留规则事实，括注实现范围

```json
"summary": "先攻检定加入熟练加值；战斗开始后可与一名自愿盟友交换先攻（本作暂未提供交换操作）。"
```

英文：

```json
"summary": "Add your Proficiency Bonus to Initiative and, after rolling, optionally swap Initiative with a willing ally (the swap is not available in this build)."
```

要点：**不删**后半句（它是规则事实，删了与 SRD 不符、未来实现还要补回来），只加一句"本作如何"。括注要具体——写"暂未提供交换操作"，不写"暂不支持"这种含糊话。

### 3.3 不改 `automation_level`

`alert` 保持 `guided`。理由：`guided` 现在的实际语义是"战斗层没有读者"，而 Alert 的先攻加值在**派生层**——改标记属于"清单语义"问题（台账 §6 记过），不在本片解决。

## 4. 数据与 schema

- `locales/zh-CN/feats/alert.json`、`locales/en/feats/alert.json`：`summary` 文案；
- 无 schema 变更。

## 5. 边界

- **不做**换先攻（见 §2.2）；
- **不动** `automation_level` 的语义（那是台账 §6 的独立问题）；
- **不改** `derive_initiative_bonus`（已正确，只补测试）。

## 6. 验收

1. 带 Alert 的角色，`derived.initiative` = 基础敏捷调整 + 熟练加值；
2. 不带 Alert 的同样角色，`derived.initiative` 只有敏捷调整；
3. 两个已实现专长的 `summary` 在 zh-CN 与 en 两个 locale 都存在且含括注；
4. 既有测试不回归（`test_dnd2024_derived_defense_movement`、`test_dnd2024_feat_model`）。

## 7. 施工顺序

1. 补 `derive_initiative_bonus` 的端到端用例；
2. 改两个 locale 的 `summary`；
3. 跑 `derived_defense_movement` + `feat_catalog` + `localization` 相关测试。
