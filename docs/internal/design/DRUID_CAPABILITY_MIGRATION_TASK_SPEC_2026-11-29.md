# 德鲁伊主动特性迁移任务书（重做版）

- 日期：2026-11-29
- 状态：开工（本次重做，替代 2026-11-25 的 `feat/dnd2024-class-capability-migration`）
- 上游依据：`ENGINEERING_RULES` §25（"一条通道、一份声明、一份投影"）；#847 已建通道
- 前置：`#847`（已合，`FeatureCapability` + Innate Sorcery 迁移）

## 1. 为什么重做而不是 rebase

旧的 `class-capability-migration`（6 提交 / 22 文件 / +989 −346）写于 11-25，`FeatureCapability` 通道当时还是 #847 分支上的形态；#847 于 11-26 合并，此后 `combat/engine.py`、`validation.py`、`resolution.py` 又被 GAP-43 的 cost model（#848）与 #853–#857 改过多轮。rebase 探测：第一个提交即 6 文件冲突（`engine` / `resolution` / `validation` / `features.combat` / `features.models` / `features.resolver`）。

**结论**：按当前通道的形态重写，而不是搬运旧 diff。

## 2. 现状（2026-11-29 核实）

四个德鲁伊主动特性仍是专用意图：

| 特性 | 现状 |
|---|---|
| `wild_resurgence` | `engine.py:346` 的 `elif intent_type ==`；`validation.py:1094`；`resolution.py:1081` |
| `nature_magician` | `engine.py:348`；`validation.py:1094` |
| Wild Shape | `resolution.py:544 _evergreen_wild_shape_events`；`validation_forms.py:76` |
| Nature's Sanctuary | `validation_forms.py:334`（`nature_sanctuary` 与 `lands_aid` 共用分支） |

而 #847 已建立通道，Innate Sorcery 是现成样例（`srd_class_features.json:2432`）：

```json
"capabilities": [{
  "id": "innate_sorcery",
  "cost": {"slot": "bonus_action", "resources": [{"id": "innate_sorcery", "amount": 1}]},
  "forbidden_condition": "innate_sorcery",
  "target_kind": "none",
  "actions": [{"kind": "innate_sorcery"}]
}]
```

## 3. 目标

把四个特性从专用意图迁到 `FeatureCapability` 声明，并删掉各自的 `elif intent_type ==` 分支。每个特性迁移后：可用性、成本、目标合法集只来自 `combat_capabilities` 投影；额外选择走 `payload` 字段。

### 3.1 迁移映射

| 特性 | capability id | cost | target_kind | 新增模型字段 |
|---|---|---|---|---|
| Wild Shape | `wild_shape_assume` / `wild_shape_revert` | bonus_action | `self` | `payload_kind: "form"`、`requires_active_form` |
| Wild Resurgence | `wild_resurgence_to_slot` / `wild_resurgence_to_use` | bonus_action + 资源二选一 | `none` | `payload_kind: "slot_level"` |
| Nature Magician | `nature_magician` | bonus_action | `none` | `payload_kind: "uses"`、`payload_limit` |
| Nature's Sanctuary | `natures_sanctuary` / `natures_sanctuary_move` | reaction / bonus_action | `position` | `target_kind: "position"`、`origin_limit_ft` |

### 3.2 新增的模型字段（每一种都必须是"说不出来才加"）

- `payload_kind` / `payload_limit`：除了"指向谁"还要一个值（形态、环阶、次数），闭集在 `CAPABILITY_PAYLOADS`，候选值由服务端随投影下发；
- `origin_limit_ft`：只对 `target_kind == "position"` 成立，与声明绑而不是在引擎里记"Land's Aid 60 尺"；
- `requires_active_form` / `requires_zone_kind`：形态与区域是运行时事实（`forms.active`、战场图的 `zones`），不是角色身上的 condition，不能借 `requires_condition` 表达。

## 4. 非目标

- 不重做 #847 已迁的 Innate Sorcery / Metamagic；
- 不动 GAP-43 的**触发式**窗口（反应、命中后 offer）——那是另一条通道，本片只做**主动使用**；
- 不改 `combat_capabilities` 投影的既有字段；不改前端以外的 API。

## 5. 落点

| 层 | 文件 |
|---|---|
| 模型 | `features/models.py`（`FeatureCapability` 新字段 + `CAPABILITY_PAYLOADS`） |
| 声明 | `content/class_feature_catalogs/srd_class_features.json`（四个特性的 `capabilities`） |
| 路由 | `combat/engine.py`（删 `elif`，统一走 `class_capability`）、`combat/validation.py`、`combat/resolution.py` |
| 投影 | `combat/view.py`（候选值随投影下发） |
| 面板 | `frontend-v2/.../Dnd2024CombatPanel.vue`、`api/types.ts`、`combatCopy.ts`、对应测试 |
| 规则 | `docs/ENGINEERING_RULES.md` §25（含 §25.1 例外表） |

## 6. 验收矩阵

1. 四个特性的专用意图分支删除后，全量测试的失败只出现在"旧意图"的用例上，且这些用例改为走通用意图；
2. `combat_capabilities` 投影包含四个特性，成本与 `uses` 正确；
3. Wild Shape：变形成功、还原成功、已有形态时再变被拒；
4. Wild Resurgence：两条付法（次数 / 法术位）各自可用，次数用完后只余法术位；
5. Nature Magician：`payload_kind: "uses"` 的次数选择生效；
6. Nature's Sanctuary：`origin_limit_ft` 之外的坐标被拒；
7. 面板：四个特性都有入口，"引擎有实现但面板没入口"不算交付（§25）；
8. 全量 + ruff + mypy。

## 7. 停止条件

- 需要改 `FeatureCapability` 的**已有**字段语义 → 停止，先评审；
- 需要把触发式窗口（GAP-43）一起改 → 停止，分片；
- 某个特性需要"动态成本"（成本随形态/环阶变化）而现有 `CapabilityCost` 表达不了 → 停止，先补成本模型。
