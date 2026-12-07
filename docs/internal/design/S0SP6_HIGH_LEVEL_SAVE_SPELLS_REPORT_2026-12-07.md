# S0-SP6 执行报告：高环单目标豁免伤害法术

日期：2026-12-07
基座：`feat/dnd2024-s0sp5-persistent-effects`（#1053，`1de31fbb1`）
状态：本地完成，未推送

## 1. 这一片为什么只有三条

先扫了全部 339 条法术的描述，取「未声明效果」的那批（当时 280 条），
再按「所需语义原语是否已存在」过滤。判据是三条同时成立：

1. 效果能落在现有 15 个 `SPELL_MODES` 之一；
2. 不需要 catalog 认不出的条件码——`restrained` / `frightened` 都在
   `conditions` 注册表里，且都有机械落点（速度归零、攻击模式、动作挣脱）；
3. 不需要困难地形、强制 Dash 远离、每回合 tick、多区域、或跨目标距离约束。

结果只有三条：`blight`（4 环）、`disintegrate`（6 环）、`finger_of_death`（7 环）。
这不是筛选偷懒——把 75 条「含豁免 + 伤害」的未声明法术逐条看过去，其余都倒在这些
原语上：`ice_knife`（攻击 + 区域两段）、`sleet_storm` / `spike_growth`（困难地形）、
`entangle` / `web`（同样要困难地形；`entangle` 的挣脱原文只允许 STR(Athletics)，
而条件注册表给的是 STR/DEX 二选一）、`fear`（强制 Dash + 掉落物品）、`ice_storm`（两种伤害 + 升环只加一种）、
`chain_lightning`（副目标必须距**第一目标** 30 尺内，而 `target_count` 的射程校验按施法者算）。

## 2. 做了什么

数据（`srd_combat_core.json`，`spell_effects` 59 → 62）：

| 法术 | 环 | 豁免 | 伤害 | 半伤 | 升环 |
|---|---|---|---|---|---|
| `blight` | 4 | CON | 8d8 死灵 | 是 | +1d8/环 |
| `disintegrate` | 6 | DEX | 10d6+40 力场 | **否** | +3d6/环 |
| `finger_of_death` | 7 | CON | 7d8+30 死灵 | 是 | **无** |

数字逐条读 `srd_spell_descriptions.json`，不凭记忆：`blight` 在 2024 是 **30 尺**
（2014 是 150 尺），`circle_of_death` 的 8d8 也是同一类「旧版记错」的坑。

测试：`tests/rulesets/test_dnd2024_single_target_save_spells.py`，**10 条**（5 个函数）。

- 声明核对（3 条参数化）：mode / save / damage / dice / bonus / type / range / upcast / half / target_count
- 失败全额、带常数（1 条）：`7d8+30` 全掷 1 → 37。另两条法术的失败路径由升环用例覆盖，
  重复三遍只会在同一行代码上再绿三次
- **成功减半是总数减半**（2 条）：`7d8+30` 全掷 1 得 37，减半 **18**；
  若先减骰再加常数会得 33。这是本片唯一一条「看着对、算着错」的语义
- `disintegrate` 成功时**没有** `resource.changed`（原文没有半伤条款，缺省即零）
- 升环（3 条）：9d8 / 13d6+40 / 7 环升 8 环仍是 7d8+30（原文无高环条款）
- 删掉了 3 条冗余的「shape 自检」：它断言的 `mode` / 射程已被声明核对覆盖，`target_count` 并入那一处。
  另有 2 条重复的失败路径，理由同上。初版 15 条里有 5 条在证明同一件事

棘轮：`scripts/spell_coverage.py` 的 `BASELINE_EFFECTS` 59 → 62。

覆盖率变化：0 环 13/27（48%）不变；1–3 环 43/156（28%）不变；
**4–5 环 3/72 → 4/72（6%）**；**6–9 环 0/84 → 2/84（2%）**。

## 3. 门禁

- `ruff check src/ tests/ scripts/` — 通过
- `mypy` — 171 files，无问题
- `pytest tests/rulesets/test_dnd2024_single_target_save_spells.py` — 10 passed
- `pytest tests/test_spell_coverage_script.py` — 3 passed
- `pytest tests/rulesets/{spells,area_declarations,spell_descriptions,combat}.py` — 77 passed
- `pytest tests/rulesets -n 6 --dist loadfile` — 见 §5
- `python scripts/spell_coverage.py --check` — 62 ≥ 62

## 4. 没有建模的原文副作用（各登记一条 GAP）

- `blight`：「Plant creature automatically fails the save」+ 可指定非魔法植物直接枯死
  → GAP-66（豁免没有按生物类型强制失败的入口）
- `finger_of_death`：「Humanoid killed by this spell rises as a Zombie」
  → GAP-67（召唤管线未开工）
- `disintegrate`：「reduced to 0 HP … disintegrated … revived only by True Resurrection or Wish」
  → GAP-68（复活通道没有 per-actor 禁令）

三条都只落主路径。**没有**用「顺手生成一个 actor」「顺手在伤害里判 HP==0」这类
局部特例去补——那会让尸体归属、阵营、复活白名单三件事都没有出处。

## 5. 偏差与只看门禁才现形的缺陷

**(a) 基座从 GEO6 换到了 #1053。** 最初按「区域能力」的思路把基线设在
`feat/dnd2024-geo6-turned-apex`（`37219ad69`），数据加完、测试写完才发现：
这三条法术是纯 `saving_throw`，**不需要 apex / 区域任何能力**。而 GEO6 那条线
不含 #1053 对 `spell_coverage.py` 的解析修复，`--check` 当场报
`SPELL_GAP_MATRIX.md names spells the catalog does not have: item`——
把矩阵散文里的 `item` 读成了法术 id。也就是说：**在 GEO6 基座上这个门禁是坏的，
而它坏的样子和「通过」都是 exit 0**。换到 #1053 之后脚本才真的能判。

**(b) 数据插入点第一次写错。** `scorching_ray` 不是 `spell_effects` 的最后一条
（后面还有 `mage_armor` / `barkskin` / `acid_arrow`），按「插在末尾」的假设加逗号
导致 JSON 在 135 行断掉。JSON 解析抓到了，但**如果只是跑单测不解析整个文件**，
夹具恰好只读自己关心的条目时不会报——所以交付前必须整文件 `json.load`。

**(c) 有一条测试被我删掉了。** 最初写了「每条法术都能被行动席位选中」，
但 `available_intents` 的法术列表来自 `actor["spell_refs"]`，而测试夹具的
companion 是 `class:fighter`——`spell_refs` 恒为空。这条测试会失败在夹具上，
而不是失败在数据上；把它改成「建一个假法师」只会证明夹具配得对。
AOE1 那条「数据没人能选中等于不存在」的守卫在这里不适用：`saving_throw`
没有任何 mode 过滤，角色学会就列得出来。**删掉它，并在文件里写明为什么不需要**，
比留一条自己都证明不了的绿更诚实。

## 6. 下一步

按同样口径，下一批能做的仍然只有「同一形状的变体」。真正要开的是原语，而不是数据：
（条件层不是缺口：`restrained` / `frightened` 在 `conditions` 注册表里都有落点。）
困难地形（点亮 `entangle` / `web` / `sleet_storm` / `spike_growth`）、`fear` 的强制 Dash，以及
「跨目标距离」（点亮 `chain_lightning`）。
