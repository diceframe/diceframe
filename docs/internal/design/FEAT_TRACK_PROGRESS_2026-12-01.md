# 专长线进度台账

- 日期：2026-12-01
- 口径：SRD 5.2.1 的专长部分（PHB2024 共 76 个；仓库现有 21 个内容文件）
- 关联：`DND2024_FULL_EXPERIENCE_PLAN.md` 的「专长侧需求与验证载体」一节

---

## 1. 客观状态（以 `automation_level` 与是否有参数为准）

| 专长 | 类别 | 声明 | 参数 | 引擎行为 |
|---|---|---|---|---|
| `archery` | fighting_style | deterministic | `ranged_attack_bonus` | ✅ 远程攻击加值 |
| `defense` | fighting_style | deterministic | — | ✅ AC +1（护甲时） |
| `great_weapon_fighting` | fighting_style | deterministic | `two_handed_melee_damage_die_minimum` | ✅ 双手武器伤害骰下限 |
| `two_weapon_fighting` | fighting_style | deterministic | `light_extra_attack_ability_damage` | ✅ 双武器额外攻击可加属性 |
| `savage_attacker` | origin | deterministic | `weapon_damage_rerolls_per_turn` | ✅ 每回合一次重掷 |
| `skilled` | origin | deterministic | — | ✅ 技能/工具选择 |
| `grappler` | general | deterministic | `grapple_with_unarmed_damage`、`grapple_attack_advantage`、`grapple_drag_free` | ✅ 三条（#973） |
| `dual_wielder` | general | **guided（滞留）** | `light_extra_attack_second_weapon` | ✅ Light 额外攻击的第二把武器（#935） |
| `magic_initiate_*`（3 个变体） | origin | **guided（滞留）** | `spell_grant_*` 五项 | ✅ 戏法/1 环免费一次/长休恢复/独立施法属性 |
| `ability_score_improvement` | general | **guided（滞留）** | `ability_increase` | ✅ 进阶层完整（`advancement.py` + `choices.py`，22 条测试） |
| `alert` | origin | guided | `initiative_proficiency_bonus` | ⚠️ 参数已声明，先攻熟练的运行时消费者未见 |
| `lucky` | origin | guided | — | ⚠️ 有点数池（`_window_pool_available`），改判/劣势两侧未完整 |
| `boon_of_*`（7 个） | epic_boon | guided | — | ❌ 零实现 |

## 2. 已完成（含 PR）

| 专长 | PR | 落点 |
|---|---|---|
| Savage Attacker | 更早 | `feat_parameters.weapon_damage_rerolls_per_turn` |
| 四个战斗风格 | 更早 | `feat_parameters` + 派生层 |
| Skilled | 更早 | 建卡选择 |
| Dual Wielder | #935 | `attack_declarations.light_extra_attack_source` |
| Grappler | **#973** | `attack_resolution._punch_and_grab`、`check_modes.attack_mode`、`validation._drag_costs_extra` |

## 3. 声明与实现不一致的三处（清单滞留）

`automation_level` 的定义是"引擎有没有行为"，但它按**战斗层**判断；以下三个的读者在别的层：

| 专长 | 真实读者 | 结论 |
|---|---|---|
| `ability_score_improvement` | `progression/advancement.py` + `progression/choices.py` | 已完整，`GUIDED` 该移出 |
| `dual_wielder` | `attack_declarations` + `validation_attack` | 已完整（#935），`GUIDED` 该移出 |
| `magic_initiate_*` | `character/builder.py`（`spell_grant_*`） | 已闭环，`GUIDED` 该移出 |

**处理方式**：三者一起从 `tests/rulesets/test_dnd2024_feat_catalog.py` 的 `GUIDED` 移出，并更新该测试的第二处断言（"deterministic 恰好是这几个"）。改动约十行，不值得单独开会——随之带上下一次动 `feat_catalog.py` 的片。

## 4. 真实未实现

### 4.1 T1–T3 的缺口（当前目标内，尚未完成）

| 专长 | 缺什么 | 状态 |
|---|---|---|
| `lucky` | 点数池（已有部分）、自身检定优势、敌人攻击后施加劣势 | **不在 SRD**（`source_ref: phb-2024:unverified`）；SRD 5.2.1 的起源专长只有 Alert / Magic Initiate / Savage Attacker / Skilled 四个，不含 Lucky |

`alert` 的两条中，先攻加熟练加值已实现并由 `tests/rulesets/test_dnd2024_alert.py` 钉住；「与自愿盟友交换先攻」**刻意不做**，缺口登记为 **GAP-63**（引擎没有「先攻已定、首回合未开始」的阶段），理由见 `ALERT_TASK_SPEC_2026-12-01.md` §2.2。

**结论**：SRD 5.2.1 的 17 个专长中，需要机械效果的全部闭环；唯一的 T1–T3 剩余项 `lucky` 是 SRD 外内容。

### 4.2 T4 内容（当前范围外）

| 专长 | 状态 |
|---|---|
| 7 个 `boon_of_*` | 零实现。19 级才可获得；在 T1–T3 的其它方向尚不足以支撑完整体验时，单独实现它们没有实际收益。 |

## 5. 下一步

按当前优先级：

1. **清单清理**（§3 的三处：ASI、Dual Wielder、Magic Initiate ×3）；
2. **GAP-63**（Alert 的换先攻）等两件事具备再谈：战斗状态机有「先攻已定、首回合未开始」的阶段，且 AI 座位能自己决策（今天是 GM 代决）；
3. **`lucky`** 不在 SRD，是否补做属于产品判断。

SRD 5.2.1 内的专长线到此闭环。

T4 的传奇恩惠不在这一序列里：19 级才可获得，只要 T1–T3 的其它方向还不能提供完整体验，单独实现它们没有意义。

## 6. 已知风险

- **`automation_level` 的语义漂移**：它现在同时被当作"战斗层有读者"和"整体有实现"，导致 §3 的三处滞留。若要让清单长期准确，应把它的定义改成"任意层有读者"，或在测试里按层分组统计。
- **Lucky 与 Grappler 共用改判窗口**：#973 刚修过 `check_windows._finish_attack_check_window` 的选项丢失问题，Lucky 若走同一条路径，需要确认它不会引入第二个"收尾丢选项"的变体。
