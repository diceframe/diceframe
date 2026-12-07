# ADR-0017：世界纪（Worlds）独立 AI 小镇运行时与生态桥接边界

- 状态：Accepted（本地实现，尚未发布）
- 日期：2026-12-06
- 关联：ADR-0005、ADR-0013、ADR-0015

## 背景

DiceFrame 现有的核心运行模型围绕 TRPG 回合制会话（`GameInstance`、`src/engine/`、`src/rulesets/` 与 `src/gameplays/`）构建。当引入「世界纪（Diceframe Worlds）」这一 2.5D 连续时间、空间网格移动、离线/在线多主体自治（农耕、垂钓、矿洞、自营店铺、商队逆向竞标、庆典与契约账本）的 AI 模拟小镇玩法时，出现了两条可选架构路径：

1. 将小镇塞进 `src/gameplays/` 与 `GameInstance` 的回合制事件循环中。
2. 将小镇作为独立模块 `src/town/`（独立 SQLite WAL 存档、独立权威仿真内核、独立 `/api/town/*` 与 `/ws/town/*` 通道、独立前端全屏游戏外壳 `/town`），仅通过只读桥接与公共服务商配置目录复用地基能力。

## 决策

采用 **路径 2：独立小镇运行时 + 只读生态桥接**。

1. **后端域隔离**：
   - 小镇全部状态与权威规则位于 `src/town/`（`themes/`、`worldgen.py`、`kernel.py`、`storage.py`、`bridges.py`、`service.py`），不 import `src/engine/`、`src/commands/`、`src/rulesets/` 或 `GameInstance`。
   - 每个小镇拥有独立数据库 `data/towns/<town_id>/town.db`（SQLite WAL 模式），与 TRPG `saves/` 和 `lorebook.db` 物理分离，避免任何交叉迁移风险。
   - Web 路由位于 `src/webui/routes/town.py`，挂载于 `/api/town/*` 与 `/ws/town/*`（避开已有 TRPG `/worlds` 世界书管理路由）；`TownService` 以显式 `AppKey`（`TOWN_SERVICE_KEY`）注册到 `aiohttp.web.Application`，不穿透 `api._*` 私有成员。

2. **只读生态桥接与单一 AI 配置契约**：
   - `src/town/bridges.py` 仅以只读方式读取 DiceFrame 既有 `lorebook.db` 与 `character_cards.json`（及导入导出转换），绝不修改 TRPG 存档表结构。
   - 小镇居民对话强制复用 DiceFrame 共享 AI 服务商目录（`src.ai_providers.resolve_provider`），禁止引入任何旧直填密钥或环境变量回退；未配置有效服务商时干净降级到本地结构化规则响应。

3. **单端口联机与免登录分享码**：
   - 多人实时同屏联机复用 DiceFrame 既有单端口（9876 / 现有隧道穿透）与 `/ws/town/<town_id>` 房间广播。
   - 携带 `?share=` 或 `X-Town-Share` 的请求由 `access_control.py` 放行至路由层，并通过 `secrets.compare_digest` 校验当前小镇有效分享码。

4. **前端全屏独立游戏外壳与离线 AI 素材槽**：
   - 前端模块位于 `frontend-v2/src/features/town/`（Phaser 4 画布 + 木质/羊皮纸全屏游戏 UI），与 DiceFrame 管理台 CSS 隔离（所有按钮显式标注 `data-df-ui="town"`）。
   - 普通玩家零生图 API Key 门槛：运行时按主题热加载 `frontend-v2/public/town-assets/<theme_id>/manifest.json` 提供的离线校准 AI 素材包，缺失槽位自动回退到程序化标准纹理。

## 后果

- **正向收益**：TRPG 既有存档、规则集与架构守护测试零风险；小镇可独立演进连续帧动画、WebSocket 多人同步与题材模板（如奇幻晨雾镇与国风武侠青云镇）；角色卡与世界书可双向流通。
- **权衡**：需要维护一套独立于 `GameInstance` 的小镇存档与命令分发层（`src/town/kernel.py`），并在跨模块共享能力（如 AI Provider 解析）变更时同步回归 `tests/test_town_engine.py`。
