# DiceFrame v5.0.8

5.0.8 带来全模式一键安装 Kokoro 离线语音运行时（便携版与精简 Docker 无需 `pip`）、DF Agent 2.0 升级与细粒度报错/会话自动恢复、游玩页全链路诊断与对局工坊修复、回合状态一致性与撤销/重试四阶段加固，以及自定义思考力度、规则来源筛选与插件更新提示等 V3 体验提升。旧存档、角色卡、插件和内容包继续兼容。

## 中文

### 游玩页体验、状态一致性与失败诊断
- **回合失败诊断可视化，停止静默撤回**：当模型中转站或 LLM 接口发生超时、限流、5xx 或断连时，游玩页直接展示清晰的失败原因与重试入口，不再静默回滚丢失输入（#1473）。
- **状态一致性与撤销/重试四阶段加固**：统一目标权限校验、伤害依据、资源策略与 Swipe 购买隔离；收敛道具事件、禁止无道具治疗与零数量不一致；隔离 Swipe 预览分支与权威叙事并过滤无凭据确认事实；补齐 XP、等级、NPC 与独立线索的完整快照，支持更稳健的回合撤销与 Swipe 回退（#1475 / #1476 / #1477 / #1478）。
- **游玩页支付提案、对局工坊与全链路修复**：补齐 V3 游玩页支付提案交互、修复对局工坊 7 个标签页与结团态接入；全面修复游玩页核心交互、观战身份、编年史、侧栏与弹层、GM 权限、暂停/恢复、战术棋盘、D&D 休整/战斗/旅途以及发送清空与失败恢复行为（#1462 / #1469 / #1470 / #1471 / #1472）。

### 离线语音与 AI 助手（DF Agent 2.0）
- **全模式一键安装 Kokoro 离线语音运行时**：新增纯 Python PEP 503/427 wheel 安装器与多镜像轮换（支持清华 / 阿里云 / PyPI 与应用内代理），强制校验 SHA-256 摘要并安全解压至隔离运行时目录；Windows 便携包嵌入式 Python 与精简 Docker 环境无需 `pip` 也可一键安装，彻底告别按钮灰掉与手动 `pip` 死胡同（#1488）。
- **DF Agent 2.0 升级**：明确创作者助手边界、支持审批通过后自动续跑后续步骤、新增运行中任务级插话（Steering）与创作者工坊联动体验升级（#1480）。
- **消除笼统的「Agent 拒绝了此次请求」**：补齐 `MODEL_UNAVAILABLE` 及 13 类精准错误码（覆盖 SSE 与全部 REST 接口），并在前端遇到过期或切换后的旧会话时自动无感重建重试（同时保护已上传附件与高权限授权不被静默丢弃）（#1488）。

### 前端 V3 体验与更新机制
- **工作流与筛选优化**：新增模型自定义思考力度配置、插件检查更新提示与安装后一键启用、创建冒险规则系统/内容包/模组的内置与玩家创建来源筛选、创作者工坊「全部添加」、内容集市一键翻译与 SSE 指数退避重连（#1459 / #1464）。
- **P2P 直连提示本地化与前端包兼容性保护**：补齐好友直连 HTTPS/代理提示与 WebRTC 信令报错多语本地化（#1461）；加固远端前端 UI 热更新包清单探测与兼容性缓存持久化，防止不兼容包被误拉取（#1490）。

### 升级说明
- 提供 Windows 安装包、Windows 便携版、源码包、托管 Docker 更新包及 `5.0.8` / `latest` Docker 镜像，内嵌新版 `frontend-v3`（`3.4.3`）。
- 升级前建议先停止服务并备份 `data/` 目录；原有存档、角色卡、设置与插件均保留兼容。

## English

### Play Experience, State Consistency, and Diagnostics
- **Visible round-failure diagnostics without silent rollbacks**: When an LLM relay or provider times out, returns 5xx, or disconnects, the Play view now surfaces clear failure diagnostics and retry controls instead of silently reverting the turn (#1473).
- **Four-phase state consistency and rollback hardening**: Unified target authorization, damage basis, resource policy, and Swipe purchase barriers; converged planner/narration item events, blocked no-item healing, and unified zero-quantity handling; isolated Swipe previews from canonical narration and filtered unbacked confirmed facts; added full XP/level/NPC/clue snapshots for reliable rollback and Swipe rewind (#1475 / #1476 / #1477 / #1478).
- **Payment proposals, game workbench, and Play fixes**: Landed V3 payment proposals, fixed all 7 Game Workbench tabs and campaign completion state, and resolved P0/P1 issues across core Play interactions, viewer identity, chronicle, sidebar/modals, GM permissions, pause/resume, tactical board, D&D rest/combat/travel, and composer clear/restore behavior (#1462 / #1469 / #1470 / #1471 / #1472).

### Offline TTS and DF Agent 2.0
- **Universal one-click Kokoro offline TTS runtime install**: Added a pure-Python PEP 503/427 wheel installer with multi-mirror fallback (TUNA / Aliyun / PyPI + app proxy), mandatory SHA-256 verification, interpreter ABI detection, and isolated extraction — enabling one-click runtime installation across Windows portable embedded Python, Docker, and source installs even when `pip` is unavailable (#1488).
- **DF Agent 2.0**: Upgraded Creator Studio copilot boundaries, post-approval automatic task continuation, mid-run task steering, and workspace UX (#1480).
- **Eliminated vague "The agent rejected this request" errors**: Mapped `MODEL_UNAVAILABLE` and 13 specific `AGENT_*` rejection codes across SSE and REST endpoints, and added transparent single-retry session recovery for expired or mismatched sessions while protecting freshly uploaded attachments and elevated grants (#1488).

### Frontend V3 and Update Reliability
- **Workflow & discovery upgrades**: Added custom reasoning-effort configuration, plugin update alerts and post-install enable prompts, built-in vs. user-created filters for rulesets/packs/modules, Creator Studio "Add All", marketplace translation, and SSE backoff (#1459 / #1464).
- **P2P localization & UI bundle compatibility gate**: Localized direct-connect HTTPS/proxy hints and WebRTC signaling errors (#1461), and gated remote UI bundle manifest fetches with persistent compatibility caching (#1490).

### Upgrade Notes
- Published as Windows installer, portable zip, source package, managed Docker update package, and Docker images tagged `5.0.8` and `latest`, bundling `frontend-v3` `3.4.3`.
- Stop the server and back up your `data/` directory before upgrading; saves, characters, settings, and plugins remain compatible.

## Downloads

- **Windows 安装包 / installer**（按当前用户安装，不需要管理员权限） · `DiceFrame-v5.0.8-windows-setup.exe`
- **Windows 便携版 / portable**（解压后运行 `DiceFrame.exe`，也可覆盖旧目录升级） · `DiceFrame-v5.0.8-windows-portable.zip`
- **托管 Docker 更新包 / managed Docker update**（在 Docker 部署中执行版本内更新） · `DiceFrame-v5.0.8-docker-update-linux-amd64.zip`
- **源码包 / source package**（从源码运行或自行构建） · `DiceFrame-v5.0.8-windows.zip`
- **校验和 / checksums** · `SHA256SUMS`
