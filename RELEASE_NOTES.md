# DiceFrame v4.0.1

4.0.1 是 4.0.0 之后的修补版。**本版本完整包含 4.0.0 的所有特性与修复**，所以从 3.4.0 直接升级也能一次获得全部内容；同时补齐区域结算、主题自动应用、冒险来源、离线语音运行时与行动面板对齐等修复。实例存档 schema 仍为 48；V2 token 主题、旧 .dfplugin、已发布 SDK、外部规则运行时、内容/地图/语音包保持兼容。

## 中文

### 4.0.1 修复与优化

- **区域结算**：区域在自身触发时结算；holder 回合起止只影响 holder 本人（区域外 holder 不结算）；去重按 turn/boundary 而非 round，同批多声明只结算一次；恢复 Evasion（成功 0、失败半伤）与 Careful Spell 零伤语义；直接移动、借机攻击确认/阻止与拖拽共用同一进入结算路径。（#1024）
- **主题应用与外观**：启用主题插件后的自动应用绑定启动时的 owner 上下文与选择代次，不会从公开页/安全模式恢复主题，也不会覆盖用户期间的选择；禁用多主题插件会正确清理当前主题，保存失败不再沿用乐观状态；外观设置保留内置主题真实选中态、主题描述与本地化错误。（#1025、#1026）
- **冒险来源**：创建冒险选择器保留完整 `source_kind / source_id / adventure_id`；旧 `module_id + adventure_id` 深链在唯一匹配时仍可用；同名不同来源不再误判，缺少推荐世界时给出可解释状态，插件来源隔离保持。（#1027）
- **离线语音运行时**：一键安装 sherpa-onnx 改为异步安装任务，不再阻塞 HTTP/SSE、心跳与停止操作；固定版本与 wheel、staging 健康检查后原子切换，不写活动 site-packages；安装后用 worker 同解释器做有界 import/推理探针；运行时位于 `data/runtime/tts`，Docker/便携版/Windows 路径与持久化明确，无安全路径时失败关闭。（#1028）
- **音色 UI**：对 Kokoro 等不支持个人音色的引擎隐藏 My Voices 入口，保留内置 speaker 说明。（#1029）
- **行动面板**：修复“行动面板/行动说明”与右侧工具按钮约 7px 的垂直错位，标题与按钮共用同一中心线。（#1030）
- **D&D 2024 怪物原文**：动作、攻击、反应与特质现在都带印刷原文，GM 通过独立的 `combat.stat_blocks` 读取（玩家侧不出现）；所有文本行统一受 2000 字符上限约束；Hold Breath / Illumination / Sunlight Sensitivity / Web Walker 只声明记录、不假装结算，目录补充四只此前被拒收的生物。（#1031）

### 创作工坊
- **全流程工作台**：竖排流程轨、可拖拽分栏、顶栏收拢与就地子模块编辑；稿件层三态写作、DSL 工具栏、行号 JSON 编辑器与目录树文件管理。（#997、#998、#926）
- **无代码与混合项目**：Schema 驱动的可编辑规则表单、内容包同时贡献冒险与规则、Assets 步骤、试玩回路与本地首页；编译结构摘要与沙箱工具测试端点让作者能在工作台内验证产物。（#940、#941、#944、#948、#936）
- **Agent 与性能**：观察预算、二次方历史成本与重复读取引导修复，打包一键修复与来源/许可保留。（#932、#925、#995）

### 跑团体验
- **Play UX A/B/C**：统一轮询调度与安全窄 SSE、单门顶栏、三组停靠式 GM 工作区、统一弹窗、统一 ScenePanel、内嵌战术板与单一移动抽屉。（#991、#993、#994）
- **流式与助手**：流式叙事的打字光标只出现在最后一段；助手欢迎气泡支持 7 天稍后提醒与更清晰的操作。（#907、#1021）

### 全站视觉与角色中心
- **4.0 视觉体系**：图标纹章、游玩侧栏羽化、主页、角色管理、车卡、战斗控制台、创建冒险、内容库与世界资料统一升级。（#1016）
- **壳层与信息层级**：统一页头、壳层导航、检定结果卡与规则化 GM/DM/KP 称呼。（#996）
- **角色中心**：英雄横幅、概览页存档/技能分区、休息与法术分离、步骤条与未保存修改保护。（#1001）
- **战术场景**：战术板、编辑器工作台与网格战斗视觉升级；一键快速战场、玩家/GM 视角分离与缺底图引导。（#976、#1000）

### D&D 2024
- **怪物与 GM 工具**：MM8/MM9/MM10 动作池、Multiattack 动作部件、多目标豁免与印刷数值；AI GM 可施加条件并发起属性/技能检定；GM 回合末条件正确跨到目标回合。（#977、#989、#990、#992、#919、#930、#929）
- **角色规则**：Grappler 三项收益、Dual Wielder 额外攻击、徒手擒抱/推撞、蜂群共享方格、区域按单位判定、专长来源与参数声明、法术持续时间、四项德鲁伊主动能力。（#973、#935、#958、#1010、#1004、#934、#938、#956）
- **存档动作**：失败豁免可同时造成伤害与擒抱；Constrict 这类动作可声明射程与可见性，独立施放与 Multiattack 共用同一空间校验，旧数据无字段时保持原行为。（#1022）
- **兼容与地图**：FVTT 数据兼容与原生战术场景 M1–M3；检查/遮蔽与位置模型持续收敛。（#909、#951）

### 主题 V3 与插件商店
- **全样式表主题**：同包已声明资源白名单、SVG 被动图形校验、CSP sandbox、样式的原子提交与取消、公开页面持续 suspend、安全模式启动、revision 缓存与失败回退。（#1019）
- **声明式 copy/layout**：宿主白名单文案、核心 overview 区域不可隐藏、严格安装/运行校验与消息语法约束。（#1020）
- **官方样例与商店**：HUD、像素、漫画、合成波四款样例；商店支持 theme.style、完整样式主题 notify 更新与 4.0.0 最低版本门槛。（#1019、#1020、diceframe-plugins #32）

### 国际化
- **ADR-0015**：错误码在抛出点声明、语言不再改变机制、五语言存档等价测试、社区翻译队列、检定成功等级日德俄译文与审阅记录。（#912、#914、#943–#955、#972、#981、#984、#985、#1012）
- **反硬编码**：§10.5 规则与前端 i18n 棘轮审计，后端路由异常透传与错误本地化治理。（#1003、#1008）

### 可靠性与性能
- **一致性**：SAVE-01 原子提交、RECEIPT-01 EventBatch 冲突拒绝与探索回放、TX-01 分阶段事务隔离、READ-01 只读投影纯度、GUARD-01 架构不变量守护。（#965、#966、#967、#971、#969）
- **结构治理**：PLUGIN-01 宿主拆分、DND-01 reducer 按状态所有者拆分、API-01 领域装配、UI-01 play session 生命周期控制器、AGENT-01 助手循环依赖解除。（#979、#978、#975、#982、#974）
- **性能**：PERF-01 O(1) EventBatch 账本、Creator 按项目存储与原子 CAS、Agent 截断请求不再重复付费、观察与历史成本收敛。（#980、#986、#932）
- **大厅投影**：队伍等级对 NaN/Inf/bool/超大值安全降级；单局存档投影异常只降级该局，不再拖垮整个存档列表。（#1016 F03）

### 语音与离线模型
- **按需离线 Kokoro**：音色预设、试听与本地模型下载/启用。（#1005）
- **模型完整性**：固定 Hugging Face revision 与 16 个文件 SHA-256，实际字节校验；不再信任 Xet ETag；旧 INSTALL.json 兼容、加载前校验与 mtime/size 缓存。（#1018）

### 荣誉与客户端
- **荣誉体系**：展示柜与社区墙、Bug Hunter、Stargazer、证书归属与替换审批、战役横幅与客户端荣誉墙入口。（#908、#916、#1002、#1015、#923）
- **客户端门槛**：移动端最低客户端版本升至 0.7.0。（#1013）

### 升级说明
- 可从 3.4.0 或 4.0.0 直接升级；实例存档 schema 保持 48，无强制迁移。
- V2 token 主题、旧 .dfplugin、已发布 SDK、外部规则运行时、内容/地图/语音包与公开 HTTP/SSE 保持兼容；V3 全样式主题需要宿主 4.0.0 与 `theme.style` 权限。
- 商店中的 V3 主题声明 `min_app_version: 4.0.0`，4.0.0 客户端可直接安装；3.4.0 客户端会按最低版本拒绝。
- 升级前请备份整个 `data/` 目录。

## English

### 4.0.1 fixes and polish

- **Area settlement**: zones settle on their own trigger; holder turn start/end affects only the holder (an outside holder settles nothing); dedup is per turn/boundary instead of round and same-batch declarations settle once; Evasion (0 on success, half on failure) and Careful Spell zero damage are restored; direct movement, opportunity-attack confirm/prevent and drag share one entered-zone path. (#1024)
- **Themes and appearance**: automatic selection after enabling a theme plugin is bound to the owner context and selection epoch captured at the start, so it cannot restore a theme on public pages/safe mode or overwrite a user choice made meanwhile; disabling a multi-theme plugin clears the selected theme correctly and a failed save no longer keeps the optimistic state; Appearance keeps the real built-in active state, theme description and localized errors. (#1025, #1026)
- **Adventure sources**: the create-adventure picker preserves the full `source_kind / source_id / adventure_id`; legacy `module_id + adventure_id` deep links still work when unique; same-ID sources are no longer misclassified, a missing recommended world is explainable, and plugin isolation remains. (#1027)
- **Offline speech runtime**: one-click sherpa-onnx install now runs as an async install task and no longer blocks HTTP/SSE, heartbeats or stop actions; pinned version/wheels, staging plus health probe and atomic switch (no active site-packages writes); a bounded import/inference probe runs with the worker interpreter afterwards; the runtime lives in `data/runtime/tts` with explicit Docker/portable/Windows persistence and fail-closed behavior when no safe path exists. (#1028)
- **Voice UI**: My Voices is hidden for engines that cannot use personal voice profiles (Kokoro and similar), while built-in speaker guidance remains. (#1029)
- **Composer**: fixed the ~7px vertical offset between 行动面板/行动说明 and the tool buttons; the title and buttons now share one center line. (#1030)
- **D&D 2024 stat-block text**: actions, attacks, reactions and traits now carry their printed text; the GM reads it from the separate `combat.stat_blocks` projection (never present for players); every text row shares the 2000-character cap; Hold Breath / Illumination / Sunlight Sensitivity / Web Walker are recorded but never pretended to settle, and four previously rejected creatures now enter the catalog. (#1031)

### Creator studio
- End-to-end workbench with a vertical flow rail, draggable panes, consolidated top bar and in-place sub-module editing; three-state manuscript writing, DSL toolbar, line-numbered JSON editor and directory-tree file management. (#997, #998, #926)
- Schema-driven editable rule forms, content packs that ship adventure and rules together, an Assets step, a playtest loop and a local home; compiled structure summaries and a sandboxed tool-test endpoint let authors verify builds inside the workbench. (#940, #941, #944, #948, #936)
- Agent observation budgets, quadratic history cost and repeated-read coaching fixes, plus one-click packaging and source/license preservation. (#932, #925, #995)

### Play experience
- Play UX A/B/C: unified poll scheduler with safe narrow SSE refresh, single-door top bar, three-group docked GM workspace, unified modals, unified ScenePanel, embedded tactical board and a single mobile drawer. (#991, #993, #994)
- The streaming narration cursor only renders on the last paragraph; the assistant greeting bubble gains a 7-day snooze and clearer actions. (#907, #1021)

### Visual system and character center
- The 4.0 visual system covers glyphs and emblems, feathered play sidebar, overview, character management, character creation, combat console, adventure creation, content library and world lore. (#1016)
- Unified shell navigation, page headers, check-result cards and ruleset-driven GM/DM/KP titles. (#996)
- Character center overhaul: hero banner, overview save/skill sections, separated rest and spells, steppers and unsaved-change protection. (#1001)
- Tactical scene upgrades for the board, editor workbench and grid combat; one-click quick battlefields, player/GM view separation and missing-background guidance. (#976, #1000)

### D&D 2024
- Monster and GM tooling: MM8/MM9/MM10 action pools, Multiattack action parts, multi-target saves and printed numbers; the AI GM can apply conditions and request ability/skill checks; GM turn-end conditions now survive into the target's own turn. (#977, #989, #990, #992, #919, #930, #929)
- Character rules: Grappler's three benefits, Dual Wielder's extra attack, unarmed Grapple/Shove, swarms sharing a square, area membership judged per unit, feat provenance and parameter declarations, spell durations and four druid actives. (#973, #935, #958, #1010, #1004, #934, #938, #956)
- Save actions: a failed save can both wound and grapple; actions such as Constrict may declare range and sight, enforced by the same spatial gate for standalone and Multiattack entry points while undeclared legacy data keeps its old behavior. (#1022)
- FVTT data compatibility and native tactical scene M1–M3, with continued check/obscurement and position-model convergence. (#909, #951)

### Theme v3 and plugin store
- Full-stylesheet themes with same-package declared asset allowlists, passive SVG validation, CSP sandbox, atomic style commit/cancel, persistent suspension on public pages, safe-mode startup, revision cache and failure fallback. (#1019)
- Declarative copy/layout with host-owned copy allowlists, non-hideable core overview regions and strict install/runtime validation including message syntax. (#1020)
- Four official samples (HUD, pixel, comic, synthwave); the store accepts `theme.style`, uses notify updates for full-style themes and enforces a 4.0.0 minimum. (#1019, #1020, diceframe-plugins #32)

### Internationalization
- ADR-0015: error codes declared at the raise site, language no longer changes mechanics, five-language save-equivalence tests, a community translation queue, and Japanese/German/Russian verdict labels with review records. (#912, #914, #943–#955, #972, #981, #984, #985, #1012)
- Anti-hardcoding rules (§10.5) with frontend i18n ratchets, plus backend route error passthrough and localization governance. (#1003, #1008)

### Reliability and performance
- SAVE-01 atomic commits, RECEIPT-01 EventBatch conflict rejection and exploration replay, TX-01 staged transaction isolation, READ-01 pure read projections and GUARD-01 architecture invariants. (#965, #966, #967, #971, #969)
- PLUGIN-01 host decomposition, DND-01 reducer split by state owner, API-01 domain assembly, UI-01 play-session lifecycle controllers and AGENT-01 assistant cycle removal. (#979, #978, #975, #982, #974)
- PERF-01 O(1) EventBatch ledger, per-project Creator storage with atomic CAS, no double payment for truncated tool calls, and bounded agent observations/history cost. (#980, #986, #932)
- Lobby projection hardening: party levels safely degrade for NaN/Inf/bool/huge values; a single corrupt save degrades its own row instead of failing the whole archive list. (#1016 F03)

### Voice and offline models
- On-demand offline Kokoro with voice presets, previews and local model download/enable. (#1005)
- Pinned Hugging Face revision and 16 per-file SHA-256 values with real byte verification; Xet ETags are no longer trusted, legacy INSTALL.json stays compatible, and files are verified before loading with mtime/size caching. (#1018)

### Honors and clients
- Honors showcase and community wall, Bug Hunter, Stargazer, plaque ownership and replacement approval, campaign banner and client honors-wall links. (#908, #916, #1002, #1015, #923)
- Mobile minimum client version raised to 0.7.0. (#1013)

### Upgrade notes
- Direct upgrade from 3.4.0 or 4.0.0 is supported; the instance save schema stays at 48 with no mandatory migration.
- V2 token themes, existing .dfplugin packages, the published SDK, external ruleset runtimes, content/map/voice packs and the public HTTP/SSE surface remain compatible. V3 full-style themes require host 4.0.0 and the `theme.style` permission.
- Store V3 themes declare `min_app_version: 4.0.0`; 4.0.0 clients can install them, while 3.4.0 clients reject them by the minimum-version gate.
- Back up the entire `data/` directory before upgrading.

## Downloads

- Windows 安装包 / installer · `DiceFrame-v4.0.1-windows-setup.exe`
- Windows 便携版 / portable · `DiceFrame-v4.0.1-windows-portable.zip`
- 源码包 / source package · `DiceFrame-v4.0.1-windows.zip`
- 托管 Docker 更新包 / managed Docker update · `DiceFrame-v4.0.1-docker-update-linux-amd64.zip`
- 校验和 / checksums · `SHA256SUMS`