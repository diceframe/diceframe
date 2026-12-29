# DiceFrame Frontend V3 多人协同开发与质量规范

> 本文档是 `frontend-v3/` 的正式工程契约，适用于所有参与协作的开发者与 AI 编码助手。
> 新人上手入口见 [frontend-v3/README.md](../frontend-v3/README.md)。
> 界面、布局、公共组件、z-index、特殊布局例外与行数基线的唯一事实来源见 [frontend-v3/DESIGN_SYSTEM.md](../frontend-v3/DESIGN_SYSTEM.md)。
> 配套自动化门禁位于 [scripts/audit_v3_design_system.py](../scripts/audit_v3_design_system.py)（由 `tests/test_audit_v3_design_system.py` 接入 CI）与 [scripts/audit_v3_locales.py](../scripts/audit_v3_locales.py)，本地提 PR 前执行 `cd frontend-v3 && npm run check`。
>
> **先读 §四。** 每条铁律末尾的「由谁拦」说明它是机器门禁还是评审约定。标注为 **评审约定** 的条目当前没有自动化检查，**不得在 PR 描述或评审意见里当作已生效的机器保证引用**。

---

## 一、六条不可逾越的工程铁律

### 1. 设计系统与视觉统一（零 CSS 屎山）
- **禁止**引入 `naive-ui`、`@vicons/ionicons5` 或 `frontend-v2/src/styles/*`。
- **禁止**在任何 `.vue` 文件写非 `scoped` 的 `<style>` 块；常规布局与颜色一律使用 Tailwind v4 + `src/styles/app.css` 定义的语义变量（`var(--bg-surface-*)`、`var(--text-*)`、`var(--accent-*)`、`var(--border-*)`）。
  - 现状：`app.css` 已有 `@theme inline`，桥接 42 个 `:root` token 中的 21 个颜色变量与 3 个字体变量；其余 token 仍以 arbitrary value（`bg-[var(--bg-surface-2)]`）引用，补齐桥接见 §四 T-1。
- **禁止**在业务文案与按钮中使用 Emoji（统一使用 `lucide-vue-next` 图标）。
- **所有标准顶层页面**（除全屏沉浸路由 `LoginPage`、`JoinPage`、`PlayPage`）必须包裹在 `DfPageShell` 中，复用 `src/components/ui/Df*.vue` 原语（其中 `DfModal`、`DfSwitch`、`DfPopover`、`DfTabs` 基于 `reka-ui` 无障碍原语构建），不得自造私有弹窗、私有下拉全局 click 监听器或私有按钮高度；原语职责与例外见 [frontend-v3/DESIGN_SYSTEM.md](../frontend-v3/DESIGN_SYSTEM.md)。
- **Vue 3 规范**：新组件双向绑定统一使用 `defineModel()`（`DfInput` / `DfSelect` / `DfSwitch` / `DfTabs` / `DfSegmented` 已使用；`DfModal` 显式 `open` + `close`/`update:open`、`DfFilePicker` 文件事件例外见设计系统文档），严禁直接修改 `props`（ESLint `vue/no-mutating-props` 为 error）；带 timer / EventSource / listener / Audio 副作用的逻辑必须抽入 `src/composables/` 并在 `onBeforeUnmount` 释放。
- **明暗双主题必检**：新增卡片、弹层与文字对比度必须在 Dark 与 Light（暖羊皮纸）双模式下可读且无发黑死影。

> **由谁拦**：`audit:ui`（CI via `tests/test_audit_v3_design_system.py`）拦 `forbidden-import`、`unscoped-style`、`forbidden-emoji`、`missing-page-shell` 与 `design-debt`（非 town 存量原生控件、手写 Teleport 浮层、任意数值 z-index、硬编码颜色、图标按钮缺可访问名称的只降不增计数基线，口径与上限见 `DESIGN_SYSTEM.md` §8 与 `scripts/v3_design_system_debt_baseline.json`）；ESLint（`npm run lint`，CI `frontend-v3` job）拦 `vue/no-mutating-props` 等 Vue 3 / TS 规则。已知例外：Emoji 正则覆盖 `U+1F300–U+1FAFF`（漏 `✅ U+2705`、`⚠ U+26A0`、`✨ U+2728`）；`features/town/**` 与 `i18n/**` 仍豁免 Emoji 检查，`i18n/**` 豁免行数与计数债务检查，`features/town/**` 中 >500 行的存量文件由只降不增基线锁定（新 town 文件仍受 500 行限制），计数债务排除 `features/town/**`、`i18n/**`、测试与 `components/ui/**`；「双主题可读」与「优先 `DfButton` 而非裸 `<button>`」仍属 **评审约定**（原生控件存量由计数基线约束只降不增）。

### 2. 禁止 `<pre>` 原始 JSON 糊弄用户
- 面向玩家的业务数据（战斗遭遇、休整选项、角色进阶、任务/战役状态、经济提案等）**必须渲染为结构化交互组件**。
- `<pre>` 仅允许用于开发者显式切入的「JSON 源码编辑态」或创作工坊终端日志输出。

> **由谁拦**：**评审约定**。

### 3. 单文件体积红线（防屎山棘轮）
- **任何新增业务 `.vue` / `.ts` / `.css` 文件不得超过 500 行**（超过即触发 `audit:ui` 失败）。
- 非 town 存量超限文件（当前 0 条，全部 ≤500 行）受 [scripts/audit_v3_design_system.py](../scripts/audit_v3_design_system.py) 中的 `FILE_LINE_RATCHET` 锁定；`features/town/**` 中 >500 行的 13 个存量文件受 [scripts/v3_design_system_baseline.json](../scripts/v3_design_system_baseline.json) 的 `town_file_lines` 锁定。两者都**只准缩小拆出，不准继续膨胀**；每拆瘦一个文件，顺手下调或移除棘轮条目（紧贴上限的文件须先减行再改）。
- 非 town 的计数设计债务（原生控件、手写 Teleport 浮层、任意数值 z-index、硬编码颜色、图标按钮缺可访问名称）由 [scripts/v3_design_system_debt_baseline.json](../scripts/v3_design_system_debt_baseline.json) 的 `debt_counts` 锁定，同样只降不增。
- `python scripts/audit_v3_design_system.py --update-baseline` 同时维护 town 行数基线与计数债务基线：JSON 不存在时首次运行记录当前实测；已有基线后执行只降不增更新——变矮则下调上限、删除或回到 ≤500 行的文件移除条目；不会上调已存在指标的上限，也不会豁免新增的超大 town 文件；计数债务新增指标键按实测值首次登记。任一份基线文件已存在但不可读、非合法 JSON 或字段类型非法时，命令非零退出且不改写任何文件（fail-closed）。非 town `FILE_LINE_RATCHET` 仍手工维护。
- 页面文件（`pages/*Page.vue`）只做编排与状态组合，复杂面板、表单和领域逻辑必须下沉到同目录、 `src/composables/` 或 `features/<domain>/` 子组件。

> **由谁拦**：`audit:ui` `file-too-large`（已由 `tests/test_audit_v3_design_system.py` 接入 CI）。注意覆盖面：`i18n/**` 豁免行数检查，`features/town/**` 中存量 >500 行文件由 town 基线约束、新增 town 文件同样受 500 行限制；`features/town/**` 与 `i18n/**` 仍豁免 Emoji 检查。新增棘轮条目或扩大豁免目录属于放松门禁，必须在 PR 描述里单独说明理由（见 §四 T-2）。

### 4. 后端契约先核实、后写码、必实测
- 新增或修改任何接口调用前，**必须先阅读对应的 `src/webui/routes/*.py` 与 `src/webui/services/*.py`**，核对真实路径、HTTP 方法、请求字段名、必填校验头（`X-TRPG-Confirm` 等）及返回结构，**禁止猜测字段名**。
- 涉及写接口（创建/修改/删除/提交意图）的改动，**必须对着真实后端运行一次 HTTP 写操作验证**，不能只靠 `vite build` 编译通过就宣称“全部好了”。

> **由谁拦**：**评审约定** + 后端 pytest 契约测试。

### 5. 反硬编码与国际化红线
- **禁止**在 `.vue` / `.ts` 中新增 `zh ? '...' : '...'` 内联双语三元或硬编码中文/英文面向用户文案，一律走 `t('key')`；`frontend-v3` 拥有完全独立的 5 语词条目录 `frontend-v3/src/i18n/locales/{zh-CN,en,ja,de,ru}.json`，**禁止**重新引入 `@v2-i18n` 跨目录耦合。功能 PR 只需提供贡献者熟悉的一种核心语言（`zh-CN` 或 `en`），缺失的另一核心语种与社区语种由运行时双向回退（`zh-CN <-> en`，社区语 `-> en -> zh-CN`）兜底，发版前由 `npm run locales:check:strict` 强卡中英 100% 齐平。新增词条后必须通过 `npm run locales:check`。
- **禁止**在通用引擎/通用前端组件中硬编码具体规则名（如 `D&D`、`CoC`、`DM`、`KP`），一律读取规则元数据（`gm_title`、`resolveRuleTitle`）与服务端投影。

> **由谁拦**：`npm run locales:check`（[scripts/audit_v3_locales.py](../scripts/audit_v3_locales.py)）在 PR 模式校验五个 JSON 文件可读取、零 `@v2-i18n` 引用与全部静态 `t('...')` 至少在 `zh-CN` 或 `en` 之一存在（并打印非阻塞缺译计数）；发版流水线运行 `npm run locales:check:strict` 强制 `zh-CN`/`en` 100% 键对齐。`audit:ui` `inline-i18n-ternary` 拦 `zh/isZh/isChinese ? '中文' : ...` 写法（反向三元暂不覆盖 v3，见 §四 T-3）。「禁止硬编码规则名/主持人称呼」在 v3 侧为 **评审约定**。

### 6. 前端独立热更新与用户自改保护契约
- 前端独立热更新遵循 [ADR-0018](adr/0018-frontend-bundle-hot-update.md)：UI 语义版本单一来源为 `frontend-v3/package.json`；主程序发布构建把同版本号写入内置 `static-v3/ui-manifest.json`；`python scripts/build_ui_bundle.py` 默认取该版本（显式 `--version` / `ui-v*` 标签必须与之一致）打包 `ui-manifest.json` + `sha256sums.json`。UI 版本与 `api_contract_version` 分开维护，远端检查只安装严格更新版本、不会降级。
- 若新增接口破坏了旧前端兼容性，必须同步递增后端 `UI_API_CONTRACT_VERSION`（[src/webui/services/ui_bundles.py](../src/webui/services/ui_bundles.py)），禁止在未升级契约版本号的情况下静默破坏旧版 UI 包。

> **由谁拦 / 已知缺口（引用本条前必须知道）**：
> - 契约版本号目前在 `src/webui/services/ui_bundles.py`（`UI_API_CONTRACT_VERSION`）与 `scripts/build_ui_bundle.py`（`API_CONTRACT_VERSION`）两处维护，且安装校验仅检上界（`req_contract > host`），收敛单一来源与下界校验见 §四 T-4。
> - `static-v3/` 已进 `.gitignore`；`Dockerfile`（经 `scripts/build_docker_update.py`）与 `scripts/build_release.py` 会构建/打包 `frontend-v3` 并把版本写入内置 `ui-manifest.json`（版本同 `frontend-v3/package.json`，发布产物断言 `static-v3/index.html`、`ui-manifest.json` 与 assets 存在）；`sha256sums.json` 目前仅由 `build_ui_bundle.py` 打进热更包并对经 `install` 装入的热更包生效，内置包无 `sha256sums.json` 基线（见 §四 T-5）。
> - `vite.config.ts` 已设置 `publicDir: false`，静态资源统一来自仓库根 `static-shared/`（开发服务器中间件提供 `/v2-assets` 与 `/shared-assets`），不再复用或打包 `frontend-v2/public`；热更包只含 V3 构建产物。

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
| 共享原语、Composables 与主题 | `frontend-v3/src/components/ui/`、`src/composables/`、`src/styles/` | **公共基础层，改动前先在群内对齐，单独提小 PR** |
| 城镇/世界沙盘 | `frontend-v3/src/features/town/` | 体量较大：存量 >500 行文件由 town 行数基线锁定（只降不增），新 town 文件仍受 500 行限制；新功能须先拆域，优先 bugfix 与拆分 |

> 注：`/play` 路由实际渲染 `features/rulesets/PlayEntryPage.vue`（`pages/play/PlayPage.vue` 作为其子组件）；`features/` 下的 `*Page.vue` 不在 `missing-page-shell` 扫描范围内。新增或改动顶层路由时，请以路由表为准核对所有权。

### 2. 减少热点文件冲突的约定
- **API 按域拆分**：`src/api/endpoints.ts` 仅为兼容聚合 barrel（10 行），核心域接口按域维护在 `src/api/modules/*.ts`，新领域专属接口优先建在 `src/features/<domain>/api.ts`，调用统一的 `api()` / `apiBlob()` 客户端。
- **可复用逻辑下沉 Composables**：通用异步防重入用 `useAsyncAction`、表单校验用 `useFormValidation`，页面复杂状态与生命周期副作用抽入 `src/composables/use*.ts` 并配套 Vitest 单测。
- **不要把 `frontend-v2` 改动和 `frontend-v3` 改动混在同一个 PR**：`v2` 维护 PR 与 `v3` 开发 PR 严格分分支、分 PR。
- **静态资产单份存放**：公共图集、立绘与小镇资源统一存放于仓库根 `static-shared/`（`vite.config.ts` 设置 `publicDir: false`，开发服务器中间件挂载 `/v2-assets` 与 `/shared-assets`），不向 `static-v3/` 复制，也不复用 `frontend-v2/public`；业务代码与 i18n 已和 `frontend-v2` 完全解耦。
- **不要手工编辑 `static-v3/`**：`static-v3/` 始终由 `cd frontend-v3 && npm run build` 自动生成。

---

## 三、提 PR 前必跑清单

```bash
# 1. frontend-v3 一键全量质量门禁（typecheck + ESLint + Vitest + 中英键对齐与词条引用校验 + 设计系统与500行棘轮）+ 生产构建
cd frontend-v3
npm run check
npm run build
cd ..

# 2. 仓库级后端审计
python scripts/audit_localization.py
python scripts/audit_architecture.py

# 3. 相关自动化测试（含 v3 设计系统守卫 + 静态预览与 UI 资源包热更新）
python -m pytest tests/test_audit_v3_design_system.py tests/test_static_cache_policy.py tests/test_v3_preview_routes.py tests/test_ui_bundles.py -q
```

> 注：`tests/test_audit_v3_design_system.py` 已随 backend shard 在每个 PR 的 CI 中自动运行；`.github/workflows/ci.yml` 另有独立的 `frontend-v3` job（Python 3.11 + Node 22，`npm ci --legacy-peer-deps` → `npm run check` → `npm run build`）。本地仍应在 PR 描述贴实跑结果。

### PR 描述模板要求
1. **改动域与目的**：1–3 句说明解决什么问题，不跨多个无关域。
2. **后端契约核对**：列出涉及的接口路径及核对过的后端 route 文件。
3. **实测证据**：说明实际跑过哪些按钮/写接口（不要只写“编译通过”），UI 改动附明暗模式截图。
4. **未覆盖边界**：诚实注明需要真实 AI Key / 外网的未测路径。

---

## 四、门禁现状、覆盖范围与待办

本表记录 §一 各条铁律的**真实执行状态**。任何一条从「评审约定」升级为「机器门禁」，或豁免范围变化时，必须在同一 PR 内同步更新本表与 `tests/test_audit_v3_design_system.py`。

| 规范条目 | 机器门禁 | 实际覆盖面 | 状态 |
| --- | --- | --- | --- |
| §一.1 禁 v2/Naive UI 依赖 | `audit:ui` `forbidden-import` | 全量 `src/**`（含 pytest CI） | **CI 生效** |
| §一.1 禁无 scoped `<style>` | `audit:ui` `unscoped-style` | 全量 `.vue`（含 pytest CI） | **CI 生效** |
| §一.1 禁 Emoji | `audit:ui` `forbidden-emoji` | 排除 `features/town/**`、`i18n/**`；覆盖 U+1F300–U+1FAFF | 部分生效（CI） |
| §一.1 统一 `DfPageShell` | `audit:ui` `missing-page-shell` | `pages/` 下 `*Page(s).vue`（含 pytest CI） | 部分生效（CI） |
| §一.1 Vue 3 规则（`no-mutating-props` 等） | `npm run lint`（ESLint 10） | 全量 `src/**/*.{ts,vue}`（排除 `town/`、`i18n/locales/`） | **CI 生效**（`frontend-v3` job） |
| §一.1 复用 `Df*` 原语、双主题可读 | `audit:ui` `design-debt`（仅计数债务） | 非 town、非 `components/ui/**`、非测试的存量原生控件/手写浮层/z-index/硬编码色/图标按钮计数只降不增；双主题可读与 Df* 选用仍为评审约定 | 部分生效（CI） |
| §一.2 禁原始 JSON | — | — | **评审约定** |
| §一.3 500 行红线 | `audit:ui` `file-too-large` | 新文件 ≤ 500 行（含新 town 文件）；非 town 仍由 `FILE_LINE_RATCHET` 兜底（当前 0 条）+ 13 个 town 存量文件由 `scripts/v3_design_system_baseline.json` 锁定（排除 `i18n/` 行数与 town/i18n Emoji）；基线文件非法时 fail-closed | 部分生效（CI） |
| §一.4 后端契约核实 | 人工核对 + pytest | route/service 由人读 | **评审约定** |
| §一.5 五语独立词条与键校验 | `npm run locales:check` / `locales:check:strict` | PR 模式校验 5 JSON + 零 `@v2-i18n` + 静态 `t()` 至少存在于一门核心语；发版 `--strict` 强卡中英 100% 键对齐 | **CI + Release 生效** |
| §一.5 反内联双语三元 | `audit:ui` `inline-i18n-ternary` | 匹配 `zh/isZh/isChinese ? '中文' : ...`（反向写法见 T-3） | 部分生效（CI） |
| §一.6 契约版本 / 自改保护 | `tests/test_ui_bundles.py` | 契约号双写、只验上界、内置包无 `sha256sums.json` 基线（见 T-4 / T-5） | 部分生效（CI） |
| 单元与组件测试 | `npm run test`（Vitest） | 184 个测试文件 / 904 个用例 | **CI 生效**（`frontend-v3` job） |
| 完整 `frontend-v3` Node CI | `.github/workflows/ci.yml` `frontend-v3` job | `npm ci --legacy-peer-deps` → `npm run check` → `npm run build` | **CI 生效** |

### 待办（按优先级；未完成前不得把对应项当作「CI 已保证」）

- **T-1** `src/styles/app.css` 的 `@theme inline` 已桥接 21 个颜色变量与 3 个字体变量（共 42 个 `:root` token）；剩余工作：按需补齐未桥接 token，并逐步收敛 arbitrary value `-[var(--` 写法。
- **T-2** `audit_v3_design_system.py` 已支持 town 行数基线与计数债务基线（`scripts/v3_design_system_debt_baseline.json`）、`--update-baseline` 只降不增更新与基线文件 fail-closed 校验；剩余工作：收紧 Emoji 正则范围、把豁免目录改为显式登记并补充 `features/**/*Page.vue` 壳规则。
- **T-3** 增强 `inline-i18n-ternary` 正则覆盖反向分支，为 `useAppLocale().t()` 补充基于 `locales/zh-CN.json` 的键名类型提示；追踪 `ja`/`de`/`ru` 真实翻译率（当前与英文相同的值分别为 1,542 / 1,629 / 1,740，含专有名词）而非英文兜底。
- **T-4** 契约版本号收敛为单一来源（`build_ui_bundle.py` 直接 import 后端常量）+ 补 `UI_API_CONTRACT_MIN` 下界校验。
- **T-5** 内置 `static-v3` 已由发布脚本写入 `ui-manifest.json` 并断言产物存在；剩余工作：为内置包生成 `sha256sums.json` 基线或明示内置包保护边界。
- **T-8** `scripts/run_v3_e2e.py` + `frontend-v3/e2e/shell.spec.ts` 已提供 V3 Playwright 运行入口（`npm run test:e2e`），当前仅覆盖登录外壳与项目语言；剩余工作：补齐双主题与核心游玩主链路回归并接入 CI。

### 已落地（保留编号便于历史引用）

- **T-6** `vite.config.ts` 已设置 `publicDir: false`，静态资源由仓库根 `static-shared/` 单份提供（开发服务器挂载 `/v2-assets`、`/shared-assets`），不再复用或打包 `frontend-v2/public`。
- **T-7** `.github/workflows/ci.yml` 已新增 `frontend-v3` job（`npm ci --legacy-peer-deps` → `npm run check` → `npm run build`）。

---

## 五、防重复造轮子：共享域组件唯一归属表

多人并行迭代时，**禁止**在不同页面复制粘贴第二套同类交互组件；必须直接复用下列唯一归属实现，如需增强则在源组件内通过 props/slot 扩展：

| 共享能力 | 唯一归属组件 / 模块 | 禁止行为 |
|---|---|---|
| 角色头像显示 | `src/components/PortraitImage.vue` | 禁止在对话气泡、侧边栏、入桌页手写首字母圆圈或重复拼接 `/avatars/` URL |
| 角色头像上传/预设/AI生成 | `src/pages/characters/PortraitPickerModal.vue` | 禁止在游玩页、受邀页、角色页各写一套上传/预设弹窗 |
| 角色卡基础/属性/技能表单 | `src/components/character/CharacterSheetForm.vue` | 禁止在 `JoinPage` 和 `PlayCharacterModal` 各自重写属性/技能/背景表单 |
| 区块标题 + 跳转编辑按钮 | `src/components/ui/DfSectionLink.vue` | 禁止在页面内手写不同字号/边框的跳转小按钮 |
| 权威规则建卡发现与终结 | `src/features/rulesets/builderHelper.ts` | 禁止硬编码 `dnd5e` / `5e_2024` 建卡分支或手造 `ruleset_character` |
| 软件与前端热更新双轨状态 | `src/stores/useUpdateStore.ts` + `src/components/shell/UpdatePromptModal.vue` | 禁止在单个设置页私自维护孤立的 `updateInfo` 副本 |
| 荣誉勋章 SVG/图鉴渲染 | `src/features/honors/badgeArtwork.ts` + `src/pages/settings/HonorsPane.vue` | 禁止用普通图标替代勋章图鉴或直接把 `LocalizedText` 对象插值到模板 |

### 三类角色卡编辑的严格边界（必须分清）
1. **受邀入桌建角（`JoinPage.vue`，`mode="join"`）**：
   - 未进局前先过房间密码门槛（`has_room_password && !getRoomToken`）；带 `?seat=` 令牌优先恢复老席位；
   - 支持共享角色卡加载 + 权威规则预设快建（`discoverRuleBuilder` / `finalizeAuthoritativeCharacter`） + 自由规则完整表单（复用 `CharacterSheetForm`）。
2. **局内角色编辑（`PlayCharacterModal.vue`）**：
   - **权威规则角色（`mode="play-authoritative"`）**：仅允许通过 `PATCH /api/games/{gk}/character/{user_id}/profile` 修改展示信息（姓名、头像），机械字段（属性/HP/职业/等级/背景）严禁直改，由权威进阶与提案通道结算；
   - **自由规则角色（`mode="play-free"`）**：通过 `PUT /api/games/{gk}/character/{user_id}` 完整编辑基础信息、属性、技能与背景。
3. **全局共享角色库（`CharactersPage.vue`）**：管理跨战役角色卡 CRUD 与本地保险箱，同样复用 `PortraitPickerModal` 与 `builderHelper`。

---

## 六、后端契约核实铁律（禁止猜测字段）

写任何前端接口调用或数据展示前，**必须先打开对应后端 `src/webui/routes/*.py` 与 `src/webui/services/*.py` 核实真实请求/响应结构**（下列例子均已逐条核实后端代码；角色卡路径为单数 `character/{user_id}`，见 `src/webui/routes/games.py`）：
- 严禁猜测返回字段（如 `HonorsStateResponse.catalog` 才是全量勋章、`name/description` 是 `LocalizedText` 字典而非字符串）；
- 严禁凭印象拼装写接口体（如 `book_bindings` 必须传规范 `ref: { source_kind, source_id, kind: 'lorebook', id, digest }`；`POST /api/system/update/download` 的 `kind` 在 query string 而非 body）；
- 禁止在前端通过 `<pre>{{ JSON.stringify(...) }}</pre>` 直接向用户倾倒后端原始调试 JSON。
