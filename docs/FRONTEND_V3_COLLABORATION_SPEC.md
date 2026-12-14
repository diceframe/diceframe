# DiceFrame Frontend V3 多人协同开发与质量规范

> 本文档是 `frontend-v3/` 的正式工程契约，适用于所有参与协作的开发者与 AI 编码助手。
> 配套自动化门禁位于 [scripts/audit_v3_design_system.py](../scripts/audit_v3_design_system.py)，每次提 PR 前必须全绿通过。

---

## 一、六条不可逾越的工程铁律

### 1. 设计系统与视觉统一（零 CSS 屎山）
- **禁止**引入 `naive-ui`、`@vicons/ionicons5` 或 `frontend-v2/src/styles/*`。
- **禁止**在任何 `.vue` 文件写非 `scoped` 的 `<style>` 块；常规布局与颜色一律使用 Tailwind v4 + `src/styles/tokens.css` 语义变量（`var(--bg-surface-*)`、`var(--text-*)`、`var(--accent-*)`、`var(--border-*)`）。
- **禁止**在业务文案与按钮中使用 Emoji（统一使用 `lucide-vue-next` 图标）。
- **所有标准顶层页面**（除全屏沉浸路由 `LoginPage`、`JoinPage`、`PlayPage`）必须包裹在 `DfPageShell` 中，复用 `src/components/ui/Df*.vue` 原语，不得自造私有弹窗、私有按钮高度或私有页宽。
- **明暗双主题必检**：新增卡片、弹层与文字对比度必须在 Dark 与 Light（暖羊皮纸）双模式下可读且无发黑死影。

### 2. 禁止 `<pre>` 原始 JSON 糊弄用户
- 面向玩家的业务数据（战斗遭遇、休整选项、角色进阶、任务/战役状态、经济提案等）**必须渲染为结构化交互组件**。
- `<pre>` 仅允许用于开发者显式切入的「JSON 源码编辑态」或创作工坊终端日志输出。

### 3. 单文件体积红线（防屎山棘轮）
- **任何新增业务 `.vue` / `.ts` 文件不得超过 500 行**（超过即触发 `audit:ui` 失败）。
- 存量超限文件受 [scripts/audit_v3_design_system.py](../scripts/audit_v3_design_system.py) 中的 `FILE_LINE_RATCHET` 锁定：**只准缩小拆出，不准继续膨胀**；每拆瘦一个文件，顺手下调棘轮上限。
- 页面文件（`pages/*Page.vue`）只做编排与状态组合，复杂面板、表单和领域逻辑必须下沉到同目录或 `features/<domain>/` 子组件。

### 4. 后端契约先核实、后写码、必实测
- 新增或修改任何接口调用前，**必须先阅读对应的 `src/webui/routes/*.py` 与 `src/webui/services/*.py`**，核对真实路径、HTTP 方法、请求字段名、必填校验头（`X-TRPG-Confirm` 等）及返回结构，**禁止猜测字段名**。
- 涉及写接口（创建/修改/删除/提交意图）的改动，**必须对着真实后端运行一次 HTTP 写操作验证**，不能只靠 `vite build` 编译通过就宣称“全部好了”。

### 5. 反硬编码与国际化红线
- **禁止**在 `.vue` / `.ts` 中新增 `zh ? '...' : '...'` 内联双语三元或硬编码中文/英文面向用户文案，一律走 `t('key')`（`src/lib/v3Messages.ts` 或域内 `copy.ts`）。
- **禁止**在通用引擎/通用前端组件中硬编码具体规则名（如 `D&D`、`CoC`、`DM`、`KP`），一律读取规则元数据（`gm_title`、`resolveRuleTitle`）与服务端投影。

### 6. 前端独立热更新与用户自改保护契约
- 前端独立热更新遵循 [ADR-0018](adr/0018-frontend-bundle-hot-update.md)：使用 `python scripts/build_ui_bundle.py --version <semver>` 打包 `ui-manifest.json` + `sha256sums.json`。
- 若新增接口破坏了旧前端兼容性，必须同步递增后端 `UI_API_CONTRACT_VERSION`（[src/webui/services/ui_bundles.py](../src/webui/services/ui_bundles.py)），禁止在未升级契约版本号的情况下静默破坏旧版 UI 包。

---

## 二、多人并行协同规则（避免合并冲突）

### 1. 按域认领目录所有权（Ownership Map）
| 协作域 | 专属目录 | 负责人约定 |
| --- | --- | --- |
| 游玩与叙事流 | `frontend-v3/src/pages/play/` | 新弹窗/抽屉单独建文件，不往 `PlayPage.vue` 堆代码 |
| 权威规则/战斗/休整 | `frontend-v3/src/features/rulesets/` | 按功能拆 `Encounter*` / `Rest*` / `Combat*` 组件 + 独立 `api.ts` |
| 角色库与专业建卡 | `frontend-v3/src/pages/characters/` | 头像、导入、建卡器各自独立组件 |
| 新建冒险与世界资料 | `frontend-v3/src/pages/create/`、`pages/lorebook/`、`pages/workspace/` | 新建逻辑拆步骤子组件 |
| 内容包与插件生态 | `frontend-v3/src/features/modules/`、`pages/plugins/` | API 放 `features/modules/api.ts` |
| 设置与系统维护 | `frontend-v3/src/pages/settings/` | 新功能卡片单独建 `*Card.vue` 再挂入对应 Pane |
| 共享原语与主题 | `frontend-v3/src/components/ui/`、`src/styles/` | **公共基础层，改动前先在群内对齐，单独提小 PR** |

### 2. 减少热点文件冲突的约定
- **新域 API 不要继续塞进 `src/api/endpoints.ts`**：优先在 `src/features/<domain>/api.ts` 定义，调用统一的 `api()` / `apiBlob()` 客户端。
- **不要把 `frontend-v2` 改动和 `frontend-v3` 改动混在同一个 PR**：`v2` 维护 PR 与 `v3` 开发 PR 严格分分支、分 PR。
- **不要手工编辑 `static-v3/`**：`static-v3/` 始终由 `cd frontend-v3 && npm run build` 自动生成；多人协作时建议仅在发版或合入 `main` 前统一重建产物，减少构建哈希冲突。

---

## 三、提 PR 前必跑清单（全部通过方可 Review / 合入）

```powershell
# 1. frontend-v3 设计系统 + 体积棘轮 + 类型检查 + 生产构建
Set-Location frontend-v3
npm.cmd run audit:ui
npm.cmd run build
Set-Location ..

# 2. 仓库级硬编码 / 本地化 / 架构边界审计
python scripts/audit_frontend_hardcoding.py
python scripts/audit_localization.py
python scripts/audit_architecture.py

# 3. 相关自动化测试（含静态预览与 UI 资源包热更新）
python -m pytest tests/test_static_cache_policy.py tests/test_v3_preview_routes.py tests/test_ui_bundles.py -q
```

### PR 描述模板要求
1. **改动域与目的**：1–3 句说明解决什么问题，不跨多个无关域。
2. **后端契约核对**：列出涉及的接口路径及核对过的后端 route 文件。
3. **实测证据**：说明实际跑过哪些按钮/写接口（不要只写“编译通过”），UI 改动附明暗模式截图。
4. **未覆盖边界**：诚实注明需要真实 AI Key / 外网的未测路径。
