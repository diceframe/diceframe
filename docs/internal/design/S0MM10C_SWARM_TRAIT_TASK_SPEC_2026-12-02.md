# S0-MM10C：Swarm 特质

> 任务书。2026-12-02。基线：`main`（#989 #990 #992 已合；#1007 在评审）。

## 1. 问题

六只群体怪（bats / rats / insects / piranhas / venomous snakes / crawling claws）
各有一条 `Swarm` 特质，全文同一个模板：

```
The swarm can occupy another creature's space and vice versa, and the swarm can
move through any opening large enough for a Tiny bat. The swarm can't regain Hit
Points or gain Temporary Hit Points.
```

引擎里没有 `swarm` 这个特质 id，于是六只全部记为缺口。

## 2. 事实（先查，再写）

三句话，三种处境，不能一起处理：

| 原文 | 引擎现状 | 本片态度 |
|---|---|---|
| can occupy another creature's space and vice versa | 网格移动有占据判定（`spatial.check_move` 会拒绝目标格被占），剧场模式没有占据概念 | **实现**：双方都能共享格子 |
| can't regain Hit Points or gain Temporary Hit Points | 敌人的临时血量本来就 fail closed（`apply_temp_hp_change` 只接受 player/companion）；敌人的 HP 提升没有任何路径 | 半条已成立；另半条在归约处 fail closed |
| can move through any opening large enough for a Tiny X | 引擎没有"开口尺寸/门"模型，墙体一律阻挡 | **不实现**，如实登记为语义缺口 |

第二条**不是不可达的**：圣疗（Lay On Hands）与 Preserve Life 都不限制阵营，群体是
合法治疗目标。所以这条规则按既有的 `cannot_regain_hp` 约定落地——把 delta 归零并在
事件上写 `blocked_by`，而不是抛错：一次多目标治疗不该被一只群体废掉整批。

## 3. 契约

- 新特质 id `swarm`，无参数（`TRAIT_PARAMS["swarm"] = frozenset()`）。
- 只对**敌人档案**生效：`combat["enemies"][id]["traits"]`。

## 4. 网格占据

`check_move` 目前收集其它 actor 占用的格子，目标格落在其中即拒绝。改两条：

1. 移动者自己是 swarm → 跳过占据检查（它可以走进别人的格子）；
2. 占用者是 swarm → 那一格不算被占（别人可以走进它的格子）。

"vice versa" 就是第 2 条，不是同一句话的两种说法。

体型不同怎么叠？规则没有附加条件，所以不加：swarm 与任何体型共享格子。

## 5. 回血

`reducer_health.apply_hp_change` 的敌人分支目前无条件执行
`hp = clamp(before + delta)`。加一条：目标是 swarm 且 `delta > 0` → delta 归零，并在事件上写
`blocked_by: "cannot_regain_hp"`（与既有的再生抑制同一个词表）。

不抛错：抛错会让同批次里队友的那份治疗一起回滚，而治疗意图本身是合法的。

## 6. 导入器

`_TRAIT_IDS["swarm"] = "swarm"`。仅此一处——特质的形状是名字映射，不解析正文。
`can move through any opening` 不产生参数。

## 7. 验收

- 目录 173 → **175**：crawling claws 与 venomous snakes 此前被整条拒收，现在入；
  bats / rats / insects / piranhas 从 `incomplete` 变完整；ravens 仍卡在别处；
- 网格：swarm 走进被普通怪占据的格子 → 通过；普通怪走进 swarm 的格子 → 通过；
  普通怪走进普通怪的格子 → 仍然拒绝（不能顺手放宽）；
- 归约：给 swarm 敌人注入正 delta 的 `resource.changed` → 整批拒绝；
  同一个事件打到非 swarm 敌人 → 照旧应用；
- 剧场模式（一维）不受影响：没有占据概念，`positions` 仍是整数；
- 目录回归用例固定这六只带 `swarm`。

## 8. 不做

- `can move through any opening large enough for a Tiny X`：没有开口模型。
- Swarm 的"半血后伤害减半"（2024 版里由 `Bloodied` 相关规则承担，SRD 这一版
  的 Swarm 正文没有这句）：正文没写的不加。
- 与包抄/夹击的交互：本规则集没有夹击规则。
