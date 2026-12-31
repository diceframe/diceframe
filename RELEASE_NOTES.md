# DiceFrame v5.1.2

DiceFrame 5.1.2 修复 Windows 桌面端生成换机码与整机备份的 HTTP 500 问题，并改进局域网扫码传存档的连通性与双端状态反馈；同时延续 5.1 系列的扫码传存档/整机换机、移动端全面整修、跨设备加密接力同步与 Android 客户端同步更新，以及外部 AI 接入（CLI / Skill / 无状态 MCP）、自定义社区内容商店、内容包 WASM 沙箱与局内视图、聊天核心卡片渲染升级、大量 D&D 2024 规则补全和进阶 CoC 7e 独立运行时与通用调查系统。旧存档、角色卡、配置与插件继续兼容；升级前请先备份 `data/` 目录。

## 中文

### 5.1.2 修复与改进

- **修复 Windows 桌面端生成换机码 / 导出整机备份报 HTTP 500**：整机备份与恢复边界现已排除桌面启动器与 WebView2 运行目录（`data/_launcher/`）、本机宿主凭证（`access_token.txt` / `.android_local_owner_token`）及系统缩略图文件（`Thumbs.db` / `.DS_Store`）；对 `.db` 文件先校验 SQLite 文件头并对路径进行 URI 编码后再热备，底层 I/O 异常统一返回结构化错误提示（#1599）。
- **改进局域网扫码传输连通性与双端反馈**：当主服务已监听局域网端口（如 Windows 桌面版 / Docker 默认 `0.0.0.0:18000`）时，扫码传输改为直接复用主端口进行一次性局域网加密领取（`DFQR2`，并向下兼容 `DFQR1`），避免随机临时端口被 Windows 防火墙拦截；补齐发送端与接收端的醒目成功/失败提示，并移除 Android 原生扫码时的空白预览框（#1599）。

### 5.1.1 新增扫码传存档与整机换机

两台设备都升级到 5.1.2 并连接同一局域网后，打开「设置 → 跨端接力同步」。Android 请先进入本机模式。

- **接着玩同一场战役**。在「存档接力」里选择战役，点「生成存档码」。另一台设备点「扫码接收存档」，核对战役、轮次和长期记忆后再导入。两边进度有分叉时，默认另存为副本，保留两份进度。
- **换一台设备**。在「整机备份 / 换机」里，旧设备点「生成换机码」，新设备点「扫码接收整机备份」。核对清单并确认恢复后重启。默认不迁移 AI 配置和密钥，如需一并迁移，请设置备份口令。
- 二维码只能领取一次，5 分钟后失效。文件通过局域网加密直传，请只向可信设备展示二维码。无法直连时，仍可导出文件后手动导入。

## 5.1 系列更新回顾

### 移动端体验、跨设备同步与 Android 同步更新
- **Android 客户端同步更新**：基于稳定版标签构建并发布 `diceframe-android` 正式版 APK（支持保留本地存档与配置的原地覆盖升级）；设置页「应用更新」委托原生 APK 更新，并支持摇一摇掷骰；关于页下载入口统一指向 `diceframe.com/#download`（#1495 / #1496 / #1498 / #1517）。
- **跨设备接力同步**：新增局间存档对比与加密 WebDAV 中继，恢复为事务性操作并带写锁保护（#1493 / #1510）。
- **移动端全面整修**：优化外壳、游玩页、各页面与城镇的布局、触屏手势、安全区适配与重型工作台降级；自由文本规则不再触发 `available-actions` 409；各页面与设置卡片重复的刷新按钮收归至顶栏（#1494 / #1497 / #1499）。

### 外部 AI 接入与创作者工坊
- **外部 AI 接入（CLI / `SKILL.md` + 无状态 MCP）**：支持外部 AI 客户端接入 DiceFrame，并在 V3 设置页提供可视化配置（#1531）。
- **多轮对话式 AI 规则共创台（阶段 1）**：支持多轮对话共创规则与能力清单校验（#1546）。
- **创作者工坊与创建向导优化**：新增草稿实时预览、基于内容类型声明自动生成可视化录入表单、新建冒险向导分区底板与「世界观：」世界书分组优化（#1526 / #1553 / #1584）。

### 社区商店、内容包生态与聊天桥接
- **自定义社区内容商店（Opt-in）**：支持按需添加第三方/社区商店源，与官方商店独立隔离交互（#1572）。
- **商店与应用更新体验**：新增内容包更新横幅、已安装更新徽标与仓库直达按钮；应用内「立即应用并重启」确认弹窗直接展示本版更新日志（#1492 / #1543 / #1545）。
- **内置插件版本优先级与防降级守卫**：确保新版主程序内置插件优先于旧本地副本生效，防止旧商店包覆盖并准确识别已批准更新（#1574）。
- **内容包生态闭环（WASM 沙箱、自定义类型、局内视图与存档锁）**：支持 L3–L5 内容包契约、自定义内容类型、Rust WASM 沙箱机制运行、局内挂载视图与 `action_bar` 动作投影；启用机制内容包需显式沙箱确认，导出需显式声明协议，并新增按存档只读锁定（#1442 / #1479 / #1485 / #1487 / #1503 / #1521 / #1523 / #1527–#1529 / #1540 / #1541 / #1544 / #1547–#1549 / #1552 / #1554 / #1577）。
- **本地内容包开发工具链（`df_content`）**：新增 Plan 脚手架、`doctor` 校验打包、Rust WASM 客体编译冒烟以及 Foundry 提取草案与作者 Skill（#1561 / #1562 / #1569 / #1571）。
- **聊天核心与机器人桥接升级**：升级战报卡片/角色卡渲染器、扩展底座、支付提案幂等保护与英文回退支持（#1573）。

### D&D 2024 规则引擎补全
- **建卡与角色成长**：四层建卡防死胡同护栏、1 级战斗风格选择器与切换职业/预设清理过期选项；支持多子职进阶与成长原型组装，补齐歌利亚强壮体格/负重派生与侏儒血统（#1445 / #1451 / #1511 / #1520 / #1579 / #1580 / #1581）。
- **法术与复活体系**：实装 *Wish*、复活惩罚管线（*Raise Dead / Resurrection* 与遗体召唤一致性）、*Bane / Lesser Restoration*、*Plant Growth* 与可选施法时间模式、施法伤害类型选择、幻象造物、24 个 SRD 叙事法术与种族戏法裁决，以及解离术致死后的物品损失与复活限制（#1468 / #1474 / #1504 / #1507 / #1516 / #1533 / #1534 / #1556 / #1565 / #1566 / #1570 / #1576 / #1586）。
- **怪物与战斗机制**：新增吞咽/附着与擒抱台账、场景光照与暗影隐匿、数据卡传送、触发式免费攻击/狂暴、状态链与长休折磨、弱化吐息、世界效果、物体事实、通讯链路与直线冲锋前提（#1444 / #1446 / #1465–#1467 / #1484 / #1489 / #1500–#1502 / #1512 / #1559 / #1563 / #1567 / #1568 / #1578 / #1587）。
- **魔法物品与 GM 裁决**：扩展穿戴属性（含技能加值、黑暗视觉与针对特定状态的豁免优势）、豁免激活物品（毒药瓶、麻痹魔杖等）、无甲 AC 与秘银甲覆盖、防守方劣势与复合状态激活，以及 GM 物品句柄（#1443 / #1449 / #1460 / #1463 / #1505 / #1514 / #1555 / #1560 / #1564 / #1575 / #1585）。

### 进阶 CoC 7e 与通用调查系统
- **CoC 7e 独立运行时与通用调查系统**：支持线索、证据、笔记、分享预览与调查目标绑定（无调查内容时不打扰玩家）；补齐 7e 战斗/追逐游玩页交互面板并防止进行中的遭遇被误重启（#1481 / #1506 / #1535 / #1551）。
- **专业机制与个人感知层**：个人感知线索仅对本人可见（#1482）。
- **多人叙事与真人 KP 工作流**：新增 NPC 日程、分队独立时钟、真人守秘人（KP）审稿与长团评测（#1483）。
- **7e 战斗、追逐、神话与声明式机关**，并支持个人结团复盘（#1486）。

### 国际化与稳定性修复
- **语言中立化与翻译解耦**：统一 AI 单语种契约与语言中立边界，解耦 PR 与多语言词条维护（#1519 / #1530 / #1537）。
- **界面与核心链路修复**：修复世界志大厅与 3D 游戏页高度塌缩问题、移除游玩偏好设置中重复的房间密码入口（#1509 / #1583）。
- **回合结算、导入器、冒险与规则契约修复**：收敛活跃规则查找、单人掷骰推迟、GM 审稿重载、世界书识别、新手冒险与 CoC 7e / D&D 2024 规则运行权威视图对齐（#1588 / #1589 / #1590 / #1591）。

### 升级说明
- 提供 Windows 安装包、Windows 便携版、源码包、托管 Docker 更新包，以及标注 `5.1.2` 与 `latest` 的 Docker 镜像。
- **Android 正式版 APK** 将由 `diceframe/diceframe-android` 基于本标签同步构建发布，支持保留本地存档与配置的原地覆盖升级。
- 升级前请先停止服务并备份 `data/` 目录；旧存档、角色卡、配置与插件均保持兼容。

## English

DiceFrame 5.1.2 fixes an HTTP 500 error when generating whole-device migration QR codes or exporting full backups on Windows desktop, and improves LAN QR transfer connectivity and feedback on both devices. It builds on the 5.1 series with QR save transfers and device migration, a full mobile UX overhaul, encrypted cross-device handoff sync, and a synced Android client release, alongside external AI access (CLI / Skill / stateless MCP), opt-in community content stores, a WASM sandbox & in-game views content-pack ecosystem, upgraded bot bridge card/sheet renderers, extensive D&D 2024 rules expansions, and the independent CoC 7e runtime with a generic investigation system. Existing saves, characters, settings, and plugins remain compatible; please back up `data/` before upgrading.

### Fixed & Improved in 5.1.2

- **Fixed Windows desktop HTTP 500 on migration QR / full backup export**: excluded the desktop launcher & WebView2 runtime directory (`data/_launcher/`), host-local tokens (`access_token.txt` / `.android_local_owner_token`), and OS metadata (`Thumbs.db` / `.DS_Store`) from full backup export and restore pruning; verified SQLite headers and URI-encoded paths before hot-copying `.db` files; wrapped I/O failures as structured errors (#1599).
- **Improved LAN QR transfer reliability & dual-device feedback**: when the main server already listens on LAN (such as Windows desktop or Docker on `0.0.0.0:18000`), QR transfers now reuse that port via a LAN-only, one-shot encrypted claim endpoint (`DFQR2`, keeping `DFQR1` compatibility), avoiding Windows Firewall blocks on ephemeral ports; added clear alert/toast feedback on both sender and receiver and removed the blank video placeholder during native Android scanning (#1599).

### New in 5.1.1 — QR save transfers and device migration

Update both devices to 5.1.2, connect them to the same local network and open Settings → Cross-Device Handoff. On Android, start in local mode.

- **Continue a campaign.** Choose a campaign and select “Share save by QR”. On the other device, select “Scan to receive save” and review the campaign, round and memory count before importing. If progress has diverged, the app selects a separate copy by default so you can keep both versions.
- **Move to a new device.** Open “Full Backup & Migrate”. Choose “Share backup by QR” on the old device and “Scan to receive backup” on the new one. Review the contents, confirm the restore and restart. AI settings and secrets are excluded by default. Set a backup passphrase to include them.
- Each code works once and expires after five minutes. Files travel directly over the local network with encryption. Show the code only to trusted devices. If a direct connection is unavailable, you can still transfer the file manually.

## Highlights from the 5.1 series

### Mobile UX, Cross-Device Sync, and Synced Android Release
- **Synced Android release**: each stable version ships with a signed `diceframe-android` APK (supporting in-place upgrades while preserving local saves and settings); Settings delegates app updates to the native APK updater with shake-to-roll dice; About page downloads now point to `diceframe.com/#download` (#1495 / #1496 / #1498 / #1517).
- **Cross-device handoff sync**: save comparison between devices and an encrypted WebDAV relay with transactional, write-locked restore (#1493 / #1510).
- **Mobile overhaul**: refined layout, touch gestures, safe areas, and graceful workbench degradation across the shell, Play view, pages, and Town; eliminated `available-actions` 409s on free-text rules and moved redundant refresh buttons into the top bar (#1494 / #1497 / #1499).

### External AI Access and Creator Studio
- **External AI access (CLI / `SKILL.md` + stateless MCP)**: connect external AI clients directly to DiceFrame with V3 Settings UI configuration (#1531).
- **Conversational AI Rule Co-Creation Studio (Stage 1)**: multi-turn rule authoring with capability manifest validation (#1546).
- **Creator Studio & wizard refinements**: draft preview, visual record forms generated from content-kind declarations, and Create Adventure wizard section panels (#1526 / #1553 / #1584).

### Community Stores, Content-Pack Ecosystem, and Bot Bridge
- **Opt-in community content stores**: add third-party/community store feeds with independent browsing and clean isolation (#1572).
- **Marketplace & updater UX**: content-pack update banners, installed update badges, repository links, and release notes directly inside the update confirmation modal (#1492 / #1543 / #1545).
- **Built-in plugin version precedence & downgrade guard**: newer bundled plugins take precedence over older local copies while preserving approved store updates (#1574).
- **Content-pack ecosystem (WASM sandbox, custom kinds, in-game views & save lock)**: L3–L5 content-pack contracts, custom kind records, Rust WASM sandbox mechanics, in-game mounted views, and `action_bar` action projection; explicit sandbox confirmation for mechanics packs, explicit export licenses, and per-save read-only locks (#1442 / #1479 / #1485 / #1487 / #1503 / #1521 / #1523 / #1527–#1529 / #1540 / #1541 / #1544 / #1547–#1549 / #1552 / #1554 / #1577).
- **Local content-pack toolchain (`df_content`)**: Plan scaffold, `doctor` gate & verified packaging, Rust WASM guest compile/smoke tests, and Foundry extraction draft & author skill (#1561 / #1562 / #1569 / #1571).
- **Bot bridge & card/sheet renderers**: upgraded card/sheet renderers, shared extension base, payment idempotency, and English fallback (#1573).

### D&D 2024 Rules Engine
- **Character builder & progression**: 4-layer dead-end guardrails, level-1 fighting style picker, stale choice cleanup, multi-subclass progression & growth prototype composition, Goliath Powerful Build / carrying capacity, and Gnomish Lineage (#1445 / #1451 / #1511 / #1520 / #1579 / #1580 / #1581).
- **Spells & revival**: *Wish*, revival penalty pipeline (*Raise Dead / Resurrection* & corpse/summon consistency), *Bane / Lesser Restoration*, *Plant Growth* & selectable casting time modes, spell damage-type choices, illusion creation, 24 SRD narrative spell adjudications, species cantrip adjudications, and item loss and revival restrictions when *Disintegrate* kills a creature (#1468 / #1474 / #1504 / #1507 / #1516 / #1533 / #1534 / #1556 / #1565 / #1566 / #1570 / #1576 / #1586).
- **Monsters & combat**: swallow/attach & grapple ledger, scene lighting & Shadow Stealth, stat-block teleportation, triggered free attacks / Rampage, condition failure chains & long-rest afflictions, Weakening Breath, world effects, object facts, communication links, and straight-line movement requirements for charge effects (#1444 / #1446 / #1465–#1467 / #1484 / #1489 / #1500–#1502 / #1512 / #1559 / #1563 / #1567 / #1568 / #1578 / #1587).
- **Magic items & GM arbitration**: expanded worn effects (skill bonuses, darkvision, and advantage on saves against specific conditions), save-based activations (*Potion of Poison*, *Wand of Paralysis*), unarmored AC & mithral overrides, defender-side disadvantage, composite condition activations, and GM item handles (#1443 / #1449 / #1460 / #1463 / #1505 / #1514 / #1555 / #1560 / #1564 / #1575 / #1585).

### Advanced CoC 7e and Investigation System
- **Independent CoC 7e runtime & generic investigation system**: clues, evidence, notes, share previews, and bound investigation targets (hidden when a session has no investigation content); added 7e combat/chase Play UI and guards against restarting active encounters (#1481 / #1506 / #1535 / #1551).
- **Specialist mechanics & personal perception layer**: personal perceptions remain visible only to their owner (#1482).
- **Multiplayer narrative & human KP workflow**: NPC schedules, independent party-split clocks, human Keeper (KP) draft review, and long-campaign evaluation (#1483).
- **7e combat, chases, Mythos, declarative hazards**, and personal campaign wrap-up (#1486).

### Localization and Stability Fixes
- **Locale neutralization & decoupled i18n workflow**: single-language AI contracts and decoupled PR translation maintenance (#1519 / #1530 / #1537).
- **UI & core fixes**: fixed Town / 3D Play shell height collapse and removed duplicate room password entry (#1509 / #1583).
- **Round, importer, adventure & ruleset contract fixes**: aligned active rule lookup, solo roll deferral, GM review reload, lorebook detection, starter adventure fixes, and CoC 7e / D&D 2024 LLM authority views (#1588 / #1589 / #1590 / #1591).

### Upgrade Notes
- Published as Windows installer, Windows portable zip, source package, managed Docker update package, and Docker images tagged `5.1.2` and `latest`.
- **Android stable APK** is synced and published from this tag via `diceframe/diceframe-android` with in-place upgrade support preserving local saves and settings.
- Stop the server and back up your `data/` directory before upgrading; existing saves, characters, settings, and plugins remain compatible.

## Downloads

- **Windows 安装包 / installer**（按当前用户安装，不需要管理员权限） · `DiceFrame-v5.1.2-windows-setup.exe`
- **Windows 便携版 / portable**（解压后运行 `DiceFrame.exe`，也可覆盖旧目录升级） · `DiceFrame-v5.1.2-windows-portable.zip`
- **托管 Docker 更新包 / managed Docker update**（在 Docker 部署中执行版本内更新） · `DiceFrame-v5.1.2-docker-update-linux-amd64.zip`
- **源码包 / source package**（从源码运行或自行构建） · `DiceFrame-v5.1.2-windows.zip`
- **校验和 / checksums** · `SHA256SUMS`
