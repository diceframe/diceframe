# Architecture Decision Records

ADR 用来记录“为什么做出一个长期架构决定”，不是所有 PR 的审批流程。状态表示记录的决策状态；`Accepted` 不等于已经发布。

## 已接受的长期决策

已接受的剧情表现决策见 [ADR-0006：共享结构化剧情片段](0006-structured-story-presentation.md)。

内核状态、可选对局偏好与 44→45 存档拆分见 [ADR-0007：运行时状态归属](0007-runtime-state-ownership.md)（本地实现，尚未发布）。

自由计划、幕间成长、只读结团与 45→46 读者隔离见 [ADR-0008](0008-run-plans-and-finales.md)（本地实现，尚未发布）。

规则中立 Adventure 包（graph v2 运行时契约）见 [ADR-0009：规则中立冒险包](0009-universal-adventures.md)（本地实现，尚未发布）。

资源恢复 authority 见 [ADR-0012：资源恢复的服务端 authority](0012-resource-recovery-authority.md)（本地实现，尚未发布）。

DF Agent 的统一应用动作目录、动态 descriptor、有限服务端授权与领域 authority 边界见 [ADR-0011：应用动作与 Agent 委托](0011-application-actions-and-agent-delegation.md)（`Accepted`，本地实现，尚未发布）。ADR-0011 的行为契约即公开权威边界；更细的实现与演进记录属于维护者内部文档，不随本仓库分发。

[ADR-0010：GAL 作为第一个非跑团玩法](0010-gal-first-non-trpg-gameplay.md) — `Accepted`；gal 立项与八项边界决策（定位、组合式实现、好感度模块、推进模式、节点权威、transport 声明、立绘资产、合规边界）。施工顺序记录于维护者内部轨道计划，不随本仓库分发。

[ADR-0013：玩法包边界](0013-gameplay-packages.md) — `Accepted`；gal、经营等玩法独立成 `src/gameplays/<mode>` 包，玩法注册表、回合驱动与 `/play` 视图按玩法分发；修订 ADR-0010 §2 / §4 的落点。

[ADR-0015：后端本地化契约](0015-backend-localization-contract.md) — `Accepted (local implementation; unreleased)`；后端用户可见文本的四条语言轴、身份与 display 分离、渲染边界、错误文案单一 authority，以及 verdict 词表码化。已落地：`check_verdict` code + 渲染边界 + 叙事一致性校验结构化（verdict 阶段一，`modules.checks` 仍 v1）；错误码单一 authority（§4，`error_payload`，`ERROR_CODE_MAP` 冻结，`worlds.py` / `characters.py` 已迁移）；两道 ratchet（§8，`audit_error_codes.py` 与 `audit_localization.py`）。未落地：verdict 阶段二（`verdict_code` 转必需 + `modules.checks` v1→v2 / instance schema 48→49）；剩余约 382 处逐模块错误码迁移。

[ADR-0017：世界志（Worlds）独立 AI 小镇运行时与生态桥接边界](0017-worlds-independent-town-runtime.md) — `Accepted (local implementation; unreleased)`；AI 模拟小镇采用独立 `src/town/` SQLite WAL 运行时、`/town` 全屏游戏外壳与只读 DF 角色卡/世界书桥接，不侵入 TRPG `GameInstance` 与规则集。

[ADR-0019：内容机制沙箱与作者扩展 ABI](0019-content-mechanics-sandbox.md) — `Accepted (L1–L4 implemented; L5 pending)`；统一 mod 贡献模型下的 `mechanics` 贡献、WASM 确定性沙箱（`wasmtime-py` 可选依赖）与 host ABI v1（hooks / 两层状态 / 单一 RNG import / effect envelope / 预算与版本）、信任三档、声明式呈现边界与版权红线。已落地 L1 贡献模型与结构校验、L2 自定义内容 kind、L3 服务端 WASM 沙箱与事务/事件桥接、L4 声明式视图契约与 V3 只读投影；L5（包签名、人工审核、可撤回下架与 `migrate` 钩子）待落地。细化 ADR-0014 的贡献模型与外部运行时事务边界。

[ADR-0020：按局模块内容作用域与显式存档选择](0020-module-content-scope.md) — `Accepted (local implementation; unreleased)`；安装/宿主启用/单局选择三分离，`module_selection` 记录与 `content_pack_lock` 交叉凭据成对落档（schema 49 reader fence），`availability_scope` 隔离旧局全局环境，`content_scope` 使规则目录/组合/升级/休息/仪式/工作台/旅行与资料册/地图/冒险绑定/检索按本局闭包 fail-closed；只读开局预览、确认 revision 与原子显式创建入口默认关闭。

以下记录仍是提案：

- [ADR-0014：扩展包统一贡献模型、定义组合与运行时权威边界](0014-ruleset-mod-layers.md) — `Proposed`（2026-12-29 精简总纲提案）；锁定统一 `.dfplugin` 贡献三轴（`kind`/`target`/`trust`）、确定性定义组合边界与宿主权威边界；更远期规则程序阶段机与完整外部规则集二次扩展协议留待专题 ADR。

- [ADR-0005：通用底座、玩法拼装与具体游戏](0005-composable-game-platform.md) — 拆能力部分 `Accepted`（轨道 R 已落地）；组合层部分保持 `Proposed`，触发条件已满足（见 ADR-0010），契约从实现中归纳。

- [ADR-0016：战术场景与战斗位置归属](0016-tactical-scene-position-authority.md) — `Proposed`；Token 位置按“战斗中 / 非战斗”划分 authority（非战斗归场景槽位，战斗中的参战者归规则集 combat state）；二维坐标采用加法方案（`position_mode: "grid"`、`board`、`spatial_position`），不改旧存档的事件形状；规则集不 import 场景模块。施工计划属于维护者内部工作文档。

## 什么时候需要 ADR

通常只有以下情况值得写：

- 改变主要依赖方向；
- 重新定义 persistence / migration architecture；
- 重新定义 plugin / extension model；
- 重新定义 Content / Ruleset / Adventure 的长期模型；
- 拆分或合并 repository / package；
- 替换一个影响大量后续工作的核心 abstraction；
- 多个长期方案都合理，需要记录为什么选择其中一个。

## 什么时候不需要

以下情况一般不需要 ADR：

- 普通 bug fix；
- UI 调整；
- 小型 refactor；
- 单次 migration；
- 普通新 API；
- 实现细节变化；
- 没有长期设计争议的普通功能。

复杂但只影响当前 PR 的设计，可以直接写在 PR 的 Design Note 中。

## 状态

ADR 使用：

- `Proposed`
- `Accepted`
- `Superseded`
- `Deprecated`

如果新 ADR 取代旧 ADR，不删除历史文件，在旧 ADR 中标注被哪个 ADR supersede。

## 命名

```text
0001-short-title.md
0002-short-title.md
```

编号只表示记录顺序，不表示优先级。

## 原则

ADR 记录的是：

> 当时基于什么上下文，为什么选择这个方向。

它不是：

> 以后永远不能改变。

如果未来条件变化，写一个新的 ADR supersede 旧决策即可。
