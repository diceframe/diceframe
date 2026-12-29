# DiceFrame v5.1.0-beta.1

**预览版 / Preview build.** 5.1.0-beta.1 带来进阶 CoC 7e 独立运行时与调查系统、跨设备接力同步、手机端体验全面整修与 Android 原生宿主桥接。预览版不会覆盖稳定版 `latest` 标签；升级前请先备份 `data/` 目录。

## 中文

### 进阶 CoC 7e 与调查系统
- **CoC 7e 独立运行时与通用调查系统**：线索、证据、笔记与分享预览，没有调查内容时不打扰玩家（#1481）。
- **专业机制与个人感知层**：个人感知只对本人可见（#1482）。
- **多人叙事**：NPC 日程、分队独立时钟、真人守秘人（KP）审稿与长团评测（#1483）。
- **7e 战斗、追逐、神话与声明式机关**，以及个人结团复盘（#1486）。
- 绑定调查目标并加固游玩生命周期守卫（#1506）。

### 跨设备与 Android
- **跨设备接力同步**：局间存档对比与加密 WebDAV 中继，恢复为事务性操作并带写锁保护（#1493）。
- **Android 宿主桥接**：设置页「应用更新」委托原生 APK 更新，并支持摇一摇掷骰（#1495）。
- **关于页下载入口**统一指向官方 `diceframe.com/#download`（#1498）。

### 手机端与界面体验
- **手机端全面整修**：外壳、游玩页、各页面与城镇的布局、触屏手势、安全区，以及重型工作台降级（#1499）。
- **游玩输入区**：自由文本规则不再触发 `available-actions` 409，输入区与抽屉在手机上更紧凑（#1494）。
- **统一刷新入口**：各页面与设置卡片里重复的刷新按钮收归到顶栏（#1497）。
- **更新确认弹窗**：「立即应用并重启」时直接展示本版更新日志（#1492）。

### D&D 2024
- 施法时可选择伤害类型，并在 V3 与服务端投影中保留（#1507）。

### 升级说明
- 提供 Windows 安装包、Windows 便携版、源码包、托管 Docker 更新包与 `5.1.0-beta.1` Docker 镜像（不会更新 `latest`）。
- Android 预览版 APK 由 `diceframe/diceframe-android` 基于本标签构建并发布为预览版。

## English

**Preview build.** 5.1.0-beta.1 brings the advanced CoC 7e runtime and investigation system, cross-device handoff sync, a full mobile UX overhaul, and native Android host bridging. Preview builds never replace the stable `latest` tag; back up `data/` before upgrading.

### Advanced CoC 7e and Investigation
- **Independent CoC 7e runtime and generic investigation system**: clues, evidence, notes and share previews; players see nothing extra when there is no investigation content (#1481).
- **Specialist mechanics and personal perception layer**: personal perception is visible only to its owner (#1482).
- **Multiplayer narrative**: NPC schedules, independent party-split clocks, human Keeper (KP) draft review and long-campaign evaluation (#1483).
- **7e combat, chases, Mythos and declarative hazards**, plus a personal campaign wrap-up (#1486).
- Bound investigation targets and hardened play lifecycle guards (#1506).

### Cross-Device and Android
- **Cross-device handoff sync**: save comparison between devices and an encrypted WebDAV relay; restore is transactional and write-locked (#1493).
- **Android host bridge**: Settings app updates delegate to the native APK updater, with shake-to-roll dice (#1495).
- **About page downloads** now point to the official `diceframe.com/#download` (#1498).

### Mobile and UI
- **Mobile overhaul**: layout, touch gestures and safe areas across the shell, Play view, pages and Town, with graceful degradation of heavy workbenches (#1499).
- **Play composer**: free-text rules no longer trigger `available-actions` 409s; the composer and drawer are more compact on phones (#1494).
- **Unified refresh**: redundant per-page and per-card refresh buttons moved into the top bar (#1497).
- **Update confirmation modal** now shows this version's release notes before "Apply and restart" (#1492).

### D&D 2024
- Spells can choose a damage type, preserved through V3 and server projections (#1507).

### Upgrade Notes
- Windows installer, Windows portable, source package, managed Docker update package and a `5.1.0-beta.1` Docker image are provided (`latest` is not updated).
- The Android preview APK is built from this tag by `diceframe/diceframe-android` and published as a pre-release.

## Downloads

- **Windows 安装包 / installer**（按当前用户安装，不需要管理员权限） · `DiceFrame-v5.1.0-beta.1-windows-setup.exe`
- **Windows 便携版 / portable**（解压后运行 `DiceFrame.exe`，也可覆盖旧目录升级） · `DiceFrame-v5.1.0-beta.1-windows-portable.zip`
- **托管 Docker 更新包 / managed Docker update**（在 Docker 部署中执行版本内更新） · `DiceFrame-v5.1.0-beta.1-docker-update-linux-amd64.zip`
- **源码包 / source package**（从源码运行或自行构建） · `DiceFrame-v5.1.0-beta.1-windows.zip`
- **校验和 / checksums** · `SHA256SUMS`
