# DiceFrame Frontend V3 多人协同开发与质量规范

> 本文档是 `frontend-v3/` 的正式工程契约，适用于所有参与协作的开发者与 AI 编码助手。
> 配套自动化门禁位于 [scripts/audit_v3_design_system.py](../scripts/audit_v3_design_system.py)（`cd frontend-v3 && npm run audit:ui`）。
>
> **先读 §四。** 每条铁律末尾的「由谁拦」说明它是机器门禁还是评审约定。标注为 **评审约定** 的条目当前没有自动化检查、也不在 CI 中执行，**不得在 PR 描述或评审意见里当作已生效的保证引用**。

---

## 一、六条不可逾越的工程铁律

### 1. 设计系统与视觉统一（零 CSS 屎山）
- **禁止**引入 `naive-ui`、`@vicons/ionicons5` 或 `frontend-v2/src/styles/*`。
- **禁止**在任何 `.vue` 文件写非 `scoped` 的 `<style>` 块；常规布局与颜色一律使用 Tailwind v4 + `src/styles/app.css` 的语义变量（`var(--bg-surface-*)`、`var(--text-*)`、`var(--accent-*)`、`var(--border-*)`，定义在 `app.css` 的 `:root` 暗色块与亮色覆盖块中）。
  - 现状：这些变量目前只能以 arbitrary value 形式引用（`bg-[var(--bg-surface-2)]`，全仓约 3.6k 处），Tailwind v4 的 `@theme` 尚未声明，因此没有 `bg-surface-2` 这类一等工具类、写错变量名不会报错。收敛到 `@theme` 见 §四 T-1。
- **禁止**在业务文案与按钮中使用 Emoji（统一使用 `lucide-vue-next` 图标）。
- **所有标准顶层页面**（除全屏沉浸路由 `LoginPage`、`JoinPage`、`PlayPage`）必须包裹在 `DfPageShell` 中，复用 `src/components/ui/Df*.vue` 原语，不得自造私有弹窗、私有按钮高度或私有页宽。
- **明暗双主题必检**：新增卡片、弹层与文字对比度必须在 Dark 与 Light（暖羊皮纸）双模式下可读且无发黑死影。

> **由谁拦**：`forbidden-import` 拦 `naive-ui` / `@vicons/ionicons5` / `frontend-v2/src/styles`；`unscoped-style` 拦无 `scoped` 的 `<style>`；`forbidden-emoji` 拦 Emoji；`missing-page-shell` 拦缺 `DfPageShell`。两条例外必须知道：Emoji 正则只覆盖 `U+1F300–U+1FAFF`（漏 `✅ U+2705`、`⚠ U+26A0`、`✨ U+2728`、ZWJ 组合），且 `features/town/**` 与 `lib/v3Messages.ts` 整体不检 emoji 与行数。「复用 `Df*` 原语」与「双主题可读」是 **评审约定**（现况参考：全仓 571 个裸 `<button>` 对 479 个 `<DfButton>`，无门禁）。

### 2. 禁止 `<pre>` 原始 JSON 糊弄用户
- 面向玩家的业务数据（战斗遭遇、休整选项、角色进阶、任务/战役状态、经济提案等）**必须渲染为结构化交互组件**。
- `<pre>` 仅允许用于开发者显式切入的「JSON 源码编辑态」或创作工坊终端日志输出。

### 3. 单文件体积红线（防屎山棘轮）
- **任何新增业务 `.vue` / `.ts` 文件不得超过 500 行**（超过即触发 `audit:ui` 失败）。
- 存量超限文件受 [scripts/audit_v3_design_system.py](../scripts/audit_v3_design_system.py) 中的 `FILE_LINE_RATCHET` 锁定：**只准缩小拆出，不准继续膨胀**；每拆瘦一个文件，顺手下调棘轮上限。
- 页面文件（`pages/*Page.vue`）只做编排与状态组合，复杂面板、表单和领域逻辑必须下沉到同目录或 `features/<domain>/` 子组件。

> **由谁拦**：`file-too-large`，但覆盖面有限，引用本条时须同时说明占比：`features/town/**`（约 31.8k 行）与 `lib/v3Messages.ts` 完全豁免行数检查，另有 22 个存量文件由 `FILE_LINE_RATCHET` 锁定（约 16.4k 行）——两者合计约占 `frontend-v3/src` 的 72%，**500 行红线实际只管到约 28% 的源码**。新增棘轮条目或扩大豁免目录属于放松门禁，必须在 PR 描述里单独列出并说明理由；`audit:ui` 目前不提供 `--update-baseline`，改基线即改脚本（见 §四 T-2）。

### 4. 后端契约先核实、后写码、必实测
- 新增或修改任何接口调用前，**必须先阅读对应的 `src/webui/routes/*.py` 与 `src/webui/services/*.py`**，核对真实路径、HTTP 方法、请求字段名、必填校验头（`X-TRPG-Confirm` 等）及返回结构，**禁止猜测字段名**。
- 涉及写接口（创建/修改/删除/提交意图）的改动，**必须对着真实后端运行一次 HTTP 写操作验证**，不能只靠 `vite build` 编译通过就宣称“全部好了”。

### 5. 反硬编码与国际化红线
- **禁止**在 `.vue` / `.ts` 中新增 `zh ? '...' : '...'` 内联双语三元或硬编码中文/英文面向用户文案，一律走 `t('key')`（`src/lib/v3Messages.ts` 或域内 `copy.ts`）。
- **禁止**在通用引擎/通用前端组件中硬编码具体规则名（如 `D&D`、`CoC`、`DM`、`KP`），一律读取规则元数据（`gm_title`、`resolveRuleTitle`）与服务端投影。

> **由谁拦**：只有 `audit:ui` 的 `inline-i18n-ternary`，且它的正则要求变量名恰为 `zh`/`isZh`/`isChinese` 且中文出现在 `?` 之后的第一个字面量里——`lang === 'zh' ? a : '中文'`、模板字符串、反向分支写法都会漏过。`scripts/audit_frontend_hardcoding.py` 的扫描根目录是 `frontend-v2/src`，**对 `frontend-v3` 零覆盖**；「禁止硬编码规则名/主持人称呼」在 v3 侧是 **评审约定**。
> 国际化现状：`src/lib/v3Messages.ts` 只有 `zh-CN` 与 `en` 两块（约 1.87k 个 key）；`ja`/`de`/`ru` 在 `src/lib/i18n.ts` 中以 `{ ...v3Messages.en, ...ja }` 兜英文，即 v3 新增文案在社区语言里恒为英文，且没有 `locales:check` 一类的 parity 报告（v2 有，v3 未接）。`useAppLocale().t(key: string)` 不做 key 类型校验，缺 key 只在运行时暴露（见 §四 T-3）。

### 6. 前端独立热更新与用户自改保护契约
- 前端独立热更新遵循 [ADR-0018](adr/0018-frontend-bundle-hot-update.md)（属于后端 PR #1122，未合入前本链接在当前分支不可达）：使用 `python scripts/build_ui_bundle.py --version <semver>` 打包 `ui-manifest.json` + `sha256sums.json`。
- 若新增接口破坏了旧前端兼容性，必须同步递增后端 `UI_API_CONTRACT_VERSION`（[src/webui/services/ui_bundles.py](../src/webui/services/ui_bundles.py)），禁止在未升级契约版本号的情况下静默破坏旧版 UI 包。

> **由谁拦 / 已知缺口（引用本条前必须知道）**：
> - 契约版本号目前是**两份硬编码**：`src/webui/services/ui_bundles.py` 的 `UI_API_CONTRACT_VERSION` 与 `scripts/build_ui_bundle.py` 的 `API_CONTRACT_VERSION`。递增前者而忘记后者，打出的包仍标着旧版本号，门禁不会拦截（§四 T-4）。
> - 安装校验只做上界（`req_contract > host` 才拒）：契约过旧的包依然能安装并激活，即新后端配旧 UI 不会被挡（§四 T-4）。
> - **`static-v3/` 目前不在任何发布产物里**：它已进 `.gitignore`，而 `Dockerfile`、`scripts/build_release.py`、`.github/workflows/release.yml` 都只构建 `frontend-v2` → `static-v2`。未安装过热更包的环境访问 `/v3-preview/` 会拿到 `404 static-v3 not built`，「异常自动回退内置 `static-v3/`」在正式产物中缺兜底物（§四 T-5）。
> - 用户自改保护依赖 `sha256sums.json` 基线；`inspect_modifications()` 在基线文件缺失时直接返回「干净」。`npm run build` 产出的 `static-v3/` 没有基线，因此**内置包上的本地/AI 改动不会被检测**，保护只对经 `install` 装入的包成立（§四 T-5）。
> - 打包链目前会把 `frontend-v2/public`（约 41 MB，来自 `vite.config.ts` 的 `publicDir`）一并复制进 `static-v3/` 再打进热更 zip，所以「轻量静态包」实际体积很大，且每次 `custom-backup-*` 快照会再复制一份（§四 T-6）。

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
| 城镇/世界沙盘 | `frontend-v3/src/features/town/` | 体量约占 `src` 的 48%，且豁免 §一.3 全部检查：**只收 bugfix**，新功能须先拆域并登记棘轮 |

> 本表按目录声明所有权，但 `audit:ui` 的页面壳判定与真实路由并不总是吻合：例如 `/play` 渲染的是 `features/rulesets/PlayEntryPage.vue`，而 `src/pages/play/PlayPage.vue` 只是它的子组件；`features/` 下的 `*Page.vue`（`PlayEntryPage`、`ModulesStorePage`、`Dnd5eImportPage`、`TacticalSceneEditorPage`）不在 `missing-page-shell` 的扫描范围内。**新增或改动顶层路由时，所有权与豁免以路由表为准登记，不要依赖目录名**。

### 2. 减少热点文件冲突的约定
- **新域 API 不要继续塞进 `src/api/endpoints.ts`**：优先在 `src/features/<domain>/api.ts` 定义，调用统一的 `api()` / `apiBlob()` 客户端。
- **不要把 `frontend-v2` 改动和 `frontend-v3` 改动混在同一个 PR**：`v2` 维护 PR 与 `v3` 开发 PR 严格分分支、分 PR。
- **不要手工编辑 `static-v3/`**：`static-v3/` 始终由 `cd frontend-v3 && npm run build` 自动生成；多人协作时建议仅在发版或合入 `main` 前统一重建产物，减少构建哈希冲突。
- **v2 → v3 的两处受控例外**（必须显式承认，不能当作「没有耦合」）：`vite.config.ts` 用别名 `@v2-i18n` 直接 import `frontend-v2/src/i18n/messages/*` 五个语言包，并把 `publicDir` 指向 `frontend-v2/public`。因此「v2、v3 严格分 PR」只是改动纪律，**不代表 v3 可独立构建**：删改 v2 的语言包 key 或 `public/` 资产会静默破坏 v3（§一.5 的正则拦不住这类耦合，见 §四 T-6）。

---

## 三、提 PR 前必跑清单（全部通过方可 Review / 合入）

```bash
# 1. frontend-v3 设计系统 + 体积棘轮 + 类型检查 + 生产构建
cd frontend-v3
npm run audit:ui     # 唯一针对 v3 的自动化门禁（覆盖范围见 §一.3 / §四）
npm run build        # vue-tsc --noEmit && vite build
cd ..

# 2. 仓库级审计（注意：第一条只扫 frontend-v2/src，对 v3 零覆盖）
python scripts/audit_localization.py
python scripts/audit_architecture.py

# 3. 相关自动化测试（含静态预览与 UI 资源包热更新）
python -m pytest tests/test_static_cache_policy.py tests/test_v3_preview_routes.py tests/test_ui_bundles.py -q
```

> **本清单目前完全依赖作者本地执行。** `.github/workflows/ci.yml` 的 `frontend` job 工作目录是 `frontend-v2`，`release.yml` 与 `Dockerfile` 也只构建 v2；`frontend-v3` 的 `audit:ui`、`vue-tsc`、`build` **在 PR 上不会自动运行**，只有推送 `ui-v*` tag 时 `release-ui-bundle.yml` 会跑一次。PR 描述里的 “0 violations / build passed” 属自报，未过 CI 前不得当作合并依据（§四 T-7）。
>
> **前置依赖（第 3 步在 v3 分支上跑不起来）**：本文件引的 `docs/adr/0018-frontend-bundle-hot-update.md`、`scripts/build_ui_bundle.py`、`src/webui/services/ui_bundles.py`、`src/webui/routes/ui_bundles.py`、`tests/test_ui_bundles.py`、`tests/test_v3_preview_routes.py` 与 `.github/workflows/release-ui-bundle.yml` 全部只存在于后端 PR #1122（`feat/v3-backend-foundation`）。在 #1122 合入前，§一.6 在本分支上既不可阅读也不可执行，§三.3 的 pytest 命令会因收集不到文件而失败。§二 的「v2/v3 分 PR」只是改动纪律，**不等于 v3 可独立验收**。

### PR 描述模板要求
1. **改动域与目的**：1–3 句说明解决什么问题，不跨多个无关域。
2. **后端契约核对**：列出涉及的接口路径及核对过的后端 route 文件。
3. **实测证据**：说明实际跑过哪些按钮/写接口（不要只写“编译通过”），UI 改动附明暗模式截图。
4. **未覆盖边界**：诚实注明需要真实 AI Key / 外网的未测路径。

---

## 四、门禁现状、覆盖范围与待办

本表是 §一 各条铁律的**执行事实**，而非新的要求。任何一条从「评审约定」升级为「机器门禁」，或任何豁免范围发生变化，都必须同时更新本表与对应脚本，否则文档视为过期。

| 规范条目 | 机器门禁 | 实际覆盖面 | 状态 |
| --- | --- | --- | --- |
| §一.1 禁 v2/Naive UI 依赖 | `audit:ui` `forbidden-import` | 全量 `src/**` 字符串匹配 | 生效（仅本地，CI 不跑） |
| §一.1 禁无 scoped `<style>` | `audit:ui` `unscoped-style` | 全量 `.vue` | 生效（仅本地） |
| §一.1 禁 Emoji | `audit:ui` `forbidden-emoji` | 排除 `features/town/**`、`lib/v3Messages.ts`；漏 U+2600–27BF | 部分生效 |
| §一.1 统一 `DfPageShell` | `audit:ui` `missing-page-shell` | 仅 `pages/` 目录下的 `*Page(s).vue` | 部分生效（`features/` 入口页不在范围） |
| §一.1 复用 `Df*` 原语、双主题可读 | — | — | **评审约定** |
| §一.2 禁原始 JSON | — | — | **评审约定** |
| §一.3 500 行红线 | `audit:ui` `file-too-large` | 约 28% 源码（town + 22 个棘轮条目在外） | 部分生效 |
| §一.4 后端契约核实 | 无（靠人工 + pytest） | route/service 由人读 | **评审约定** |
| §一.5 反内联双语三元 | `audit:ui` `inline-i18n-ternary` | 正则可被绕；`audit_frontend_hardcoding.py` 不扫 v3 | 部分生效 |
| §一.6 契约版本 / 自改保护 | `tests/test_ui_bundles.py` | 版本号双写、只验上界、内置包无基线 | 部分生效 |
| 全部 v3 检查的执行 | `ci.yml` **无 frontend-v3 job** | 本地自觉 + `ui-v*` tag 触发 | **缺口，见 T-7** |

### 待办（按依赖顺序；对应项未完成前，下表中的条目不得被引用为「CI 已保证」）

- **T-1** `src/styles/app.css` 建 `@theme` 区块，把语义变量注册为 Tailwind v4 一等工具类；`audit:ui` 增加「新文件出现 `-[var(--` 即 fail，存量棘轮」。
- **T-2** `audit_v3_design_system.py` 支持 `--update-baseline` 输出棘轮 diff、逼近上限预警，并把豁免目录改为显式登记 + PR 说明。
- **T-3** `t()` 按 `v3Messages['zh-CN']` 推导 key 类型；`locales:check` 接入 v3 并报告 `ja`/`de`/`ru` 未覆盖 key 数（棘轮递减）。
- **T-4** 契约版本号收敛为单一来源（打包脚本 import 后端常量）+ 一致性测试；补 `UI_API_CONTRACT_MIN` 下界与 fail-closed 行为。
- **T-5** `Dockerfile` / `build_release.py` / `release.yml` 接入 `static-v3` 构建与产物断言；为内置包生成 `sha256sums.json` 基线，或在 ADR-0018 明示内置包不受自改保护。
- **T-6** 切断 v2 资产耦合：`publicDir` 改指 `frontend-v3/public`、热更包剔除可缓存大体积资产；`@v2-i18n` 若保留则加 key 存在性校验。
- **T-7** `ci.yml` 增 `frontend-v3` job（`npm ci` → lint → audit:ui → typecheck → build → test）并设为必需检查。
- **T-8** 补 v3 缺失的工程基线：`eslint`（`eslint-plugin-vue` + `typescript-eslint`）、`vitest` + `@vue/test-utils`（当前 0 个测试文件）、复用 `scripts/run_e2e.py` 跑双主题视觉回归；清理零引用依赖（`reka-ui`、`class-variance-authority`、`grid-engine`）或落地其用途。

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
   - **权威规则角色（`mode="play-authoritative"`）**：仅允许通过 `PATCH /api/games/{gk}/character/{uid}/profile` 修改展示信息（姓名、头像），机械字段（属性/HP/职业/等级/背景）严禁直改，由权威进阶与提案通道结算；
   - **自由规则角色（`mode="play-free"`）**：通过 `PUT /api/games/{gk}/character/{uid}` 完整编辑基础信息、属性、技能与背景。
3. **全局共享角色库（`CharactersPage.vue`）**：管理跨战役角色卡 CRUD 与本地保险箱，同样复用 `PortraitPickerModal` 与 `builderHelper`。

---

## 六、后端契约核实铁律（禁止猜测字段）

写任何前端接口调用或数据展示前，**必须先打开对应后端 `src/webui/routes/*.py` 与 `src/webui/services/*.py` 核实真实请求/响应结构**（本节的四个例子已逐个回到 `src/webui/routes/` 比对过；其中角色卡路径早期误写为 `characters/`，已按 `src/webui/routes/games.py:282`、`:294` 修正为单数 `character/`）：
- 严禁猜测返回字段（如 `HonorsStateResponse.catalog` 才是全量勋章、`name/description` 是 `LocalizedText` 字典而非字符串）；
- 严禁凭印象拼装写接口体（如 `book_bindings` 必须传规范 `ref: { source_kind, source_id, kind: 'lorebook', id, digest }`；`POST /api/system/update/download` 的 `kind` 在 query string 而非 body）；
- 禁止在前端通过 `<pre>{{ JSON.stringify(...) }}</pre>` 直接向用户倾倒后端原始调试 JSON。
