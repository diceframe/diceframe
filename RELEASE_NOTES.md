# DiceFrame v5.0.7

5.0.7 新增免公网好友直连与节点连通诊断、OneBot v11/v12 通用机器人底座、游玩页体验与回合收束修复、系统提示词自定义与世界资料防剧透强化、Agent V2 创作助手升级，以及 D&D 2024 传奇动作、法术裁决与魔法物品扩展。旧存档、角色卡、插件和内容包继续兼容。

## 中文

### 好友联机与免公网直连（P2P）
- 新增免公网好友直连（基于 Nostr 发现与 WebRTC）与客户端内客场游玩：好友可在本地客户端内直接加入房间，复用本地角色卡库并随时一键返回本地大厅；支持双步手动口令配对与多 STUN / 自备 TURN 配置（#1447 / #1452 / #1454）。
- 邀请弹窗主推网页链接，好友直连收至第二页签并明示穿透受限说明。
- 提升跨网节点重合率与可观测性：自动测活目标扩至 8 个节点并验证 Nostr 临时信令就绪；房主跨页或刷新自动全局保活，遇到短暂断网或节点波动保留旧口令并支持一键重连；房主与玩家均可展开查看各信号节点的实时绿/黄/红状态、一键复制已连通节点，并在 NAT 穿透受限时即时显示排查提示，玩家端支持一键检测本地可用节点发给房主（#1457）。

### 游玩体验、提示词、防剧透与更新
- 修复流式输出结束收束时的卡片上下错位、短暂闪回、思考卡片误显与尾随重复片段，保持回合日志严格顺序（#1456）。
- 游玩页恢复中文段落首行缩进、对话与重点样式高亮以及队友专属色框，修复房间多人联机复制链接无响应的问题（#1437）。
- 新增系统提示词自定义与 GM 风格管理，强化世界资料词条可见性防剧透（#1437）。
- 内容包集市新增语言优先排序，以及「最新发布」「最多下载」推荐货架，并补充创作者提交指引（#1437 / #1440）。
- 设置页新增主程序自动更新开关（与前端界面资源包热更新解耦，前端改动继续独立弹窗确认）；修复同主版本号下内置新版界面被旧版界面包覆盖回退的问题（#1437 / #1453）。
- 单人游玩检定文案跟随当前语言；修复重置或重开本局时的进阶与自定义设置继承（#1438 / #1439）。

### OneBot 机器人与通用聊天核心
- 抽离多平台通用聊天核心 `bridge_core` 与 OneBot v11/v12 协议传输层，同时支持正向与反向 WebSocket，兼容 NapCat、SnowCatQQ（雪猫）、SnowLuma、Lagrange 等协议端；支持实时 SSE 推送、完整跑团指令，并统一治理私密检定可见性、检定序号一致性、切换绑定清理与断线跨回合补发（#1450 / #1455）。
- 配套插件更名为 **OneBot**（`v1.5.0`，要求 `DiceFrame >= 5.0.7`）。

### AI 助手（Agent V2）
- 升级创作工坊与桌面助手的 Agent 架构，改进防重复空转机制与多轮执行稳定性（#1441）。

### D&D 2024 规则引擎与内容包沙盒
- 新增怪物传奇动作与传奇抗性：完整契约、动作池、GM 决策窗口、攻击/施法/豁免结算及前端战斗阶段交互（#1405 / #1407）。
- 补全 CR≤5 怪物能力规则与声明式特性（MM-Next A/B/C/C2/C3）（#1414 / #1420 / #1423 / #1427 / #1432）。
- 新增开放法术裁决管线与前端探索/战斗施法交互（OPEN-S1 / OPEN-S2）（#1431 / #1434）。
- 扩展魔法物品武器命中/暴击附伤、同调校验与加速药水等自动结算（IT-20 / IT-21 / IT-22）（#1428 / #1430 / #1433）。
- 新增矮人石艺（Stonecunning）与半身人移动/体型空间规则（#1435 / #1436）。
- 落地内容包 L3a 沙盒机制内核与规则中立效果词表（#1429）。
- 修复打包环境下本地向量模型的推理探针检测（#1448）。

### 升级说明
- 本版本同步发布 Windows 安装版、便携版、源码包、托管 Docker 更新包，以及 Docker 镜像 `5.0.7` 与 `latest` 标签。
- 升级前建议先停服并备份完整的 `data/` 文件夹；升级不会删除存档与配置。
- 如使用 QQ / OneBot 机器人插件，请先完成 DiceFrame 5.0.7 升级，再在插件页将插件更新至 **OneBot v1.5.0**。

## English

5.0.7 introduces hubless friend direct connect with live relay diagnostics, a shared OneBot v11/v12 chat-bridge core, play-chronicle turn settlement and reading upgrades, customizable system prompts and lorebook spoiler protection, Agent V2 improvements, and major D&D 2024 expansions (Legendary Actions, open spell adjudication, magic items, and species traits). Existing saves, character cards, plugins, and content packs remain compatible.

### Multiplayer and Hubless Direct Connect (P2P)
- Added hubless peer-to-peer Direct Connect (Nostr discovery + WebRTC) and in-app guest play, allowing friends to join inside the desktop client with access to their local character vault and one-click return to their local lobby, plus two-step manual pairing codes and multi-STUN / custom TURN support (#1447 / #1452 / #1454).
- Invite dialogs keep Web Invite Links as the primary tab, with Direct Connect in the second tab and clear NAT traversal expectations.
- Improved cross-network relay overlap and observability: auto-probing now selects 8 relays verified with Nostr `REQ/EOSE` ephemeral subscription readiness; host rooms auto-restore globally across routes and refreshes without wiping saved passes on transient network blips; both host and guests can inspect per-relay live status pills, copy reachable relays, receive immediate NAT/TURN diagnostics on WebRTC failure, and run a one-click guest relay self-probe (#1457).

### Play Experience, Prompts, Spoiler Guard, and Updates
- Fixed card misordering, brief flash-back, phantom thinking skeletons, and trailing duplicate live chunks when a turn settles in the play chronicle (#1456).
- Restored Chinese first-line paragraph indentation, inline dialogue/emphasis styling, per-teammate color frames, and copy-link behavior in multiplayer rooms (#1437).
- Added customizable system prompts and GM style controls, and hardened lorebook visibility against spoilers (#1437).
- Added language-priority sorting, "Newest" and "Most Downloaded" recommendation shelves, and creator submission guidance in the Content Pack Market (#1437 / #1440).
- Added an app auto-update toggle in Settings (decoupled from frontend UI hot-update bundles) and fixed newer built-in UI bundles being overwritten by older cached bundles under the same app version (#1437 / #1453).
- Aligned solo check copy with the active language and fixed advancement/setup preservation when resetting or restarting a run (#1438 / #1439).

### OneBot and Shared Chat Bridge Core
- Extracted the multi-platform `bridge_core` and OneBot v11/v12 transport supporting both forward and reverse WebSocket (compatible with NapCat, SnowCatQQ, SnowLuma, Lagrange, etc.), real-time SSE push, full tabletop commands, and consistent handling for private check visibility, check index binding, rebinding isolation, and reconnect catch-up (#1450 / #1455).
- Renamed the companion plugin to **OneBot** (`v1.5.0`, requires `DiceFrame >= 5.0.7`).

### AI Assistant (Agent V2)
- Upgraded the Creator Studio and desktop assistant agent loop with better anti-spin guards and multi-turn execution reliability (#1441).

### D&D 2024 Rules Engine and Content Pack Sandbox
- Added monster Legendary Actions and Legendary Resistance with full contracts, action pools, GM decision windows, attack/spell/save settlement, and combat UI (#1405 / #1407).
- Completed CR<=5 monster ability rules and declarative traits (MM-Next A/B/C/C2/C3) (#1414 / #1420 / #1423 / #1427 / #1432).
- Added the open spell adjudication pipeline and field/combat spell UI (OPEN-S1 / OPEN-S2) (#1431 / #1434).
- Expanded magic-item weapon hit/crit riders, attunement validation, and timed potions such as Potion of Speed (IT-20 / IT-21 / IT-22) (#1428 / #1430 / #1433).
- Implemented Dwarf Stonecunning and Halfling movement / creature-space rules (#1435 / #1436).
- Landed the L3a sandboxed mechanics runtime kernel and ruleset-neutral effect vocabulary (#1429).
- Fixed packaged local embedding inference probing (#1448).

### Upgrade Notes
- Published as Windows installer, portable zip, source package, managed Docker update package, and Docker images tagged `5.0.7` and `latest`.
- Stop the server and back up your `data/` directory before upgrading; saves and settings are preserved.
- If you use the QQ / OneBot plugin, upgrade DiceFrame to `5.0.7` first, then update the plugin to **OneBot v1.5.0**.

## Downloads

- **Windows 安装包 / installer**（按当前用户安装，不需要管理员权限） · `DiceFrame-v5.0.7-windows-setup.exe`
- **Windows 便携版 / portable**（解压后运行 `DiceFrame.exe`，也可覆盖旧目录升级） · `DiceFrame-v5.0.7-windows-portable.zip`
- **托管 Docker 更新包 / managed Docker update**（在 Docker 部署中执行版本内更新） · `DiceFrame-v5.0.7-docker-update-linux-amd64.zip`
- **源码包 / source package**（从源码运行或自行构建） · `DiceFrame-v5.0.7-windows.zip`
- **校验和 / checksums** · `SHA256SUMS`
