# Codex / AI 协作入口

修改代码前，按任务范围阅读：

1. 架构事实来源：
   - [docs/ARCHITECTURE_CN.md](docs/ARCHITECTURE_CN.md)
   - [docs/ARCHITECTURE_EN.md](docs/ARCHITECTURE_EN.md)
2. 工程修改规则：
   - [docs/ENGINEERING_RULES.md](docs/ENGINEERING_RULES.md)
3. 涉及权限、存档、迁移、多人、规则等高风险行为时：
   - [docs/ENGINEERING_RULES.md](docs/ENGINEERING_RULES.md) 的 Testing 章节（§15）
4. 涉及已有重大架构决策时：
   - [docs/adr/](docs/adr/)
5. 涉及 `frontend-v3/` 多人协同开发、UI 规范或前端热更新包时：
   - [frontend-v3/README.md](frontend-v3/README.md)（快速上手、目录架构与一键门禁）
   - [frontend-v3/DESIGN_SYSTEM.md](frontend-v3/DESIGN_SYSTEM.md)（修改 V3 界面前先读：控件尺寸、Df* 原语、弹层/z-index、特殊布局例外与行数基线）
   - [docs/FRONTEND_V3_COLLABORATION_SPEC.md](docs/FRONTEND_V3_COLLABORATION_SPEC.md)
   - [docs/adr/0018-frontend-bundle-hot-update.md](docs/adr/0018-frontend-bundle-hot-update.md)

关键原则：

- 当前架构是事实来源，不是不可改变的路线图。
- 可以做大型重构、拆分、迁移和 breaking change；必须显式处理受影响的 contract。
- 不要把翻译后的 display name 当作 canonical identity。
- Locale 不得无意改变 mechanics。
- **反硬编码与国际化红线（详见 [docs/ENGINEERING_RULES.md](docs/ENGINEERING_RULES.md) §10.5）**：
  - 前端面向用户文案必须走 `vue-i18n`：`frontend-v3` 走独立五语词条 `frontend-v3/src/i18n/locales/{zh-CN,en,ja,de,ru}.json`（功能 PR 至少提供 `zh-CN` 或 `en` 之一，前后端运行时双向回退；发版前走 `locales:check:strict` 强卡中英 100% 齐平；**禁止**重新引入 `@v2-i18n` 耦合，提 PR 前必须全绿通过 `cd frontend-v3 && npm run check`：`typecheck + lint + test + locales:check + audit:ui`）。`frontend-v2` 已废弃冻结（仅随包保留 `/legacy/` 静态快照，测试已退役，不再改动或新增文案/测试）。**禁止**在任意前端 `.vue` / `.ts` 新增内联 `zh ? '...' : '...'` 双语三元或写死中英字符串。
  - `frontend-v3` Vue 3 工程红线：交互弹层/开关/浮层/标签复用基于 `reka-ui` 的 `DfModal` / `DfSwitch` / `DfPopover` / `DfTabs`；子组件双向绑定使用 `defineModel()`（禁改 props）；含 timer / EventSource / listener / Audio 副作用或跨页复用的逻辑抽入 `src/composables/` 并在 `onBeforeUnmount` 释放。
  - 后端面向用户的报错与提示优先走 `src/localization/messages.t(...)`（`src/localization/locales/**/*.yml`），不得增加 `python scripts/audit_localization.py` 棘轮计数，也不得在已本地化路径中硬编码英文兜底字符串。
  - **AI 单语种契约与语言中立边界**：每次 LLM 调用默认严格使用单一目标语言（禁止默认生成 `*_en` / 中文伴生字段，多语言翻译仅作显式 opt-in；关联已有对局时以 `instance.language` 为权威）。禁止在路由、服务或前端组件里私自硬编码 `"zh-CN"` 回退或手写残缺语言子集白名单，统一走 `request_language` / `resolved_language` / `generation_language`、`SUPPORTED_LANGUAGES`、`getActiveLocale()` 与 `LOCALE_OPTIONS`。任何内部键与持久化枚举（如难度 `easy`/`standard`/`hard`）必须为 ASCII 稳定码，历史显示名兼容仅保留在读兼容边界。提交前必跑 `tests/test_locale_neutralization_guard.py`。
  - 通用引擎、通用 WebUI 服务与通用前端组件不得硬编码具体规则名（如 `D&D`/`CoC`/`5E · 2024 · SRD`）、具体主持人称呼（`DM`/`KP`）或具体规则私有运行时字段（如 `ruleset_runtime["combat"]["enemies"]`），必须通过规则元数据（如 `gm_title`）、`module_hooks` 或服务端权威投影声明式消费。
  - 禁止硬编码猜测后端未声明字段（如不存在的 `expertise_refs` / `derived.skills`）或魔术假尺寸/假默认值；所有规则数值与资源元数据必须核实服务端真实生产路径。
- compatibility 应留在明确边界，不要散回正常业务逻辑。
- **应用 AI 配置只支持新格式**：共享服务商目录 `ai_providers`、独立凭据 `ai_provider_key_<id>` 与能力级 `*_provider_ref`。禁止新增或恢复旧直填地址、密钥、API 格式及旧 AI 环境配置回退；旧字段更新必须明确拒绝，不自动迁移、不猜测创建服务商。
- 缺失或失效的服务商引用应使对应能力保持未配置或停用，不能启用残留旧值；删除服务商时同步清理引用与凭据。TTS `browser`、`edge-tts` 和 ASR `disabled` 无需引用，本地服务商允许空密钥；需要远端地址的 TTS（含 `gpt-sovits`）与 ASR 必须解析有效引用。
- 引用解析后传给服务的内部连接参数仍是合法运行时契约。此新配置规则不取消当前仍有效的存档、规则、插件和业务数据契约；移除其它兼容前须核实上游生产与投影路径，并覆盖拒绝或转换行为。
- **公网下载与镜像策略（详见 [docs/ENGINEERING_RULES.md](docs/ENGINEERING_RULES.md) §10.6）**：所有面向公网的非内容文本/文件下载统一走 `src/net/`（`MirrorManager` + `src/net/downloads.py` 超时策略；镜像列表在 `data/_marketplace/mirrors.json`）；feature 模块不得硬编码零散下载超时。DiceFrame Hub API/信令/事件保留在 `src/hub_client.py`（独立通道，不参与镜像轮换）；公共内容（公告/法务等）保持 `src/webui/services/content.py` 自己的短预算策略。
- specific ruleset 不应反向污染 generic engine。
- migration correctness > migration completeness；无法证明安全时 fail closed。
- 系统模板不得无条件覆盖用户数据。
- AI 可以改架构，但不能靠猜测创造字段、API 或迁移语义。
- 新增行为前先识别 owning module；不要仅因为 central View / route / facade 能拿到所有状态，就把独立职责继续堆进去。
- Orchestrator 负责组合与委托，feature/domain module 负责实现；存量肥大文件是渐进治理对象，不是新代码继续堆积的先例。
- 新 provider / ruleset / plugin / transport 实现优先通过 capability / adapter / registry / public contract 扩展，避免在 generic path 增加具体实现分支。
- 新 route 不得新增 `api._*` / `registry._*` 等私有成员穿透；新 service 优先使用显式依赖，不把完整 `WebAPI` 当 service locator。
- `docs/internal/` 只存放维护者内部资料（施工计划、设计草案、未发布工作文档）：不得从玩家文档、网站、`diceframe-content` 或新增代码注释中链接或引用，也不得当作对外契约；对外事实来源仍是 `docs/` 根下的架构、工程规则、ADR 与内容/插件契约。
- **跨仓文档卫生与防腐烂红线**：
  - 本仓库面向用户的版本绑定文档**只允许**放在 `docs/{zh,en}/<kebab-case>.md`，必须保持中英 1:1 对齐，并同步登记在 `docs/README.md` 与 `src/webui/assistant_knowledge.py`；禁止再新建 `docs/user/`、`docs/archive/` 或根目录用户指南（如 `*_USER_GUIDE_*.md`）。
  - 小功能、配置说明与故障排查优先并入对应主题文档（如 `content-and-play.md`、`ai-settings.md`），不要为单个小改动新开十余行的碎文档。
  - 官网与文档链接统一使用规范路由 `https://diceframe.com/docs/<id>`（英文 `/en/docs/<id>`），禁止新增旧版 `?doc=` 查询参数链接。
  - 跨仓新增文档引用时遵循固定合入顺序：`diceframe-content`（先合正文与 `docs/manifest.json`）→ `diceframe-site`（登记 `src/docs/documents.ts`）→ `diceframe`（软件/主仓再加链接）。提交文档改动前必跑 `pytest tests/test_docs_hygiene.py tests/test_assistant_knowledge.py`。
- 提交前检查最终 changed-file list，确认没有其它任务、其它测试或 AI 工作区残留串入当前 PR。
