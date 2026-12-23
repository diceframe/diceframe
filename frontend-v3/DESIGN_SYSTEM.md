# DiceFrame V3 设计系统与布局规范

> **唯一维护者设计系统与布局事实来源**：适用于 `frontend-v3/src/**`。所有页面、组件与评审必须遵守本规范，禁止各页面私自发明按钮尺寸、页头结构、弹窗外观或裸标签全局 CSS。
> 多人协同工程契约（PR 流程、所有权与门禁现状）见 [docs/FRONTEND_V3_COLLABORATION_SPEC.md](../docs/FRONTEND_V3_COLLABORATION_SPEC.md)；上手与常用脚本见 [frontend-v3/README.md](README.md)。
> 文中标注「评审约定」的条目当前没有自动化门禁，不得在 PR 或评审里当作机器保证引用；「规划」表示尚未落地。

---

## 1. 尺寸与字号标尺（禁止偏小）

- **根字号**：`html` 保持 `16px`（浏览器标准），正文默认 `15px`（`line-height: 1.6`），禁止在正文/按钮里滥用 `11px`–`12px`。
- **统一控件高度**：
  - `xs`：`32px` (`h-8`, `12.5px`) — 卡片内紧凑辅助按钮、工具条微操作
  - `sm`：`36px` (`h-9`, `13.5px`) — 页头次级操作、筛选条、表格/列表操作
  - `md`：`40px` (`h-10`, `14px`) — **全站标准默认尺寸**，与 `DfInput` (`h-10`) 严格等高对齐
  - `lg`：`44px` (`h-11`, `15px`) — Hero 主行动按钮、登录主按钮、创建开局主按钮
- **页面容器宽度**：
  - 宽屏画廊/列表/工作台：`max-w-[1520px]`，左右内边距 `px-6 md:px-10`，上下 `py-7`
  - 聚焦表单/阅读页：`narrow` 模式 `max-w-[1200px]`

---

## 2. Token、主题与皮肤

- 颜色、状态色、背景、边框、文字、阴影、圆角、字体与动效使用语义 token（定义于 `src/styles/app.css`）；SFC 不新增硬编码 hex/rgba。例外：主题定义、受控 SVG、Canvas/3D 及游戏主题内部。
- `app.css` 已有 `@theme inline`，把 42 个 `:root` token 中的 21 个颜色变量与 3 个字体变量桥接为 Tailwind 工具类；其余 token 仍以 `bg-[var(--token)]` 等 arbitrary value 引用。**现有写法属于兼容现状**，不做无行为收益的批量改写，新代码优先保持同文件风格；缺失桥接按 [FRONTEND_V3_COLLABORATION_SPEC.md §四 T-1](../docs/FRONTEND_V3_COLLABORATION_SPEC.md) 逐步补齐。
- **多题材可换皮的华丽装饰架构（非单一奇幻特化）**：
  - DiceFrame 面向奇幻、调查恐怖、赛博朋克、武侠仙侠、现代都市等多题材，**禁止在业务组件中写死某一题材专属的装饰贴图或固定金色**。
  - 所有「华丽感」材质统一抽离为 Token（定义于 `src/styles/app.css`）：
    - `--btn-primary-bg` / `--btn-primary-shadow`（金属/流光主按钮渐变与镜面投影）
    - `--title-gradient`（衬线大标题与核心指标光感渐变）
    - `--frame-inner-ring`（双层微光折射内框）
    - `--ambient-orb-1` / `--ambient-orb-2`（动态氛围双光晕）
    - `--medallion-bg`（重点图标徽章底座）
  - 内置 6 套跨题材肤色（`midnight` 星海秘典、`royal` 王廷鎏金、`jade` 翡翠远境、`crimson` 绯红余烬、`cyber` 霓虹赛博、`eldritch` 迷雾黄铜，经 `html[data-skin="..."]` 覆盖），未来扩展任何新主题或插件主题只需覆盖上述 CSS Token 即可全站同步切换；暗色与 Light（暖羊皮纸）双模式都必须可读。
- **英文装饰眉标规则**：仅在中文/日文（`zh-CN` / `ja`）下渲染西文装饰眉标；英文/德语/俄语下自动隐藏，避免重复与“未翻译感”。
- **iOS 液态玻璃铁律（严禁叠加）**：
  - `.df-liquid-glass` / `.df-liquid-pill` **只允许**用于直接悬浮在原画、棋盘或暗幕之上的顶层浮层（登录/加入卡片、`DfModal`、`CommandPalette`、Toast、Hero 指标胶囊、战术棋盘悬浮 HUD、回到底部胶囊）。
  - **严禁**在已有模糊背景的容器内部再套一层液态玻璃或重模糊卡片，也禁止给弹窗遮罩层叠第二层 `backdrop-blur`。
- `features/town` 使用独立的 `--tw-*` / `tw-*` 命名空间与引擎样式，不把 town 的样式复制回通用页面。

---

## 3. z-index 层级表（按实际值登记）

各层级的实际值集中定义为 `src/styles/app.css` `:root` 中的 CSS 自定义属性（`--z-*`），组件使用 Tailwind v4 arbitrary value 引用，如 `z-[var(--z-modal)]`。禁止为新层级直接写 `z-[N]` / `z-N` 数字工具类；新增层级前先对照本表登记语义并补 token。`DfModal`、`DfPopover`、`DfToastHost`、`ContextualGuide` 的层级 token 变更时须同步本表。

| 层级 token | 当前实际值 | 现有用途 |
| --- | --- | --- |
| `--z-drawer-mobile` | `30` | `PlayPage` 移动抽屉遮罩（非 Teleport，待迁移到规划的 `DfDrawer` 后归并；`PlayPage` 暂时保留字面量 `z-30`） |
| `--z-overlay` | `40` | `AppShell` 网络忙碌条、`PlayPage` 移动抽屉面板（暂时保留字面量 `z-40`）、`Dnd2024CombatStage`、`DfAgentShell` 悬浮球 |
| `--z-modal` | `50` | `DfModal`、`AppShell` 移动抽屉、`ThemePanelDrawer`、`CommandPalette`、`DfImageLightbox`、`DfAgentShell` 窗口 |
| `--z-banner` | `60` | `UpdateReadinessBanner`、`UpdateApplyConfirmModal` 倒计时条 |
| `--z-inspect` | `70` | `BadgeInspectModal` 放大层 |
| `--z-guide` | `80` | `ContextualGuide` 遮罩与高亮框 |
| `--z-guide-card` | `81` | `ContextualGuide` 导览卡片 |
| `--z-toast` | `85` | `DfToastHost`（优先级高于导览遮罩 `80` 与导览卡片 `81`，Toast 不再被导览卡片盖住） |
| `--z-popover` | `90` | `DfPopover`（含 `DfMoreMenu` 菜单） |

层级优先级约定：`--z-toast (85)` 高于 `--z-guide (80)` / `--z-guide-card (81)`，确保导览进行中触发的 Toast 始终可见；Popover `90` 位于最顶层。

---

## 4. 公共组件（Df*）

`src/components/ui/` 当前共 **20 个** `Df*` 组件。下列原语优先/按需复用，不得在页面手写重复样式。

| 原语组件 | 职责 | 铁律 |
| :--- | :--- | :--- |
| `DfPageShell` | 全站非沉浸页面的统一外框与页头（眉标 + 衬线大标题 `28–32px` + 副标题 + 右侧操作区）；支持 `dense`（紧凑内边距/间距与更紧页头节奏，供 IDE/工作台）与 `fullBleed`（去掉 `max-width` 与水平内边距、保留垂直内边距，供全宽画布/地图类页面，通常配合 `hide-header` 或页面自管页头） | 除 `/login`、`/join`、`/play` 沉浸全屏页外，**所有标准顶层页面必须使用 `DfPageShell`**；`hide-header` 仅用于已登记的自定义 hero/工作台页面；紧凑/全宽需求走 `dense` / `fullBleed` 变体，禁止页面再用 `!py-*` / `!px-*` / `!space-y-*` 覆盖页壳 |
| `DfButton` | 全站所有行动按钮（`primary` / `accent-soft` / `default` / `outline` / `ghost` / `danger`，`xs`/`sm`/`md`/`lg`/`icon`） | **同一排按钮必须全部使用 `DfButton` 且统一 `size`**，禁止手写 `<button class="h-10 ...">` 与 `DfButton` 混排；图标按钮必须有可访问名称 |
| `DfInput` | 单行输入框（`h-10`, `14px`, `rounded-xl`） | 与 `DfButton size="md"` 等高；保留 focus 样式，禁止裸 `outline-none` |
| `DfTextarea` | 多行文本框（与 `DfInput` 同风格、`rows` 控制初始高度） | 与 `DfInput` 保持同一视觉标尺；保留 focus 样式 |
| `DfSelect` | 统一原生 `<select>` 外观与焦点样式（`xs`/`sm`/`md`，默认 `sm`） | 新增下拉优先使用；保留 focus 样式与 `aria-label` |
| `DfSwitch` | 布尔开关（Reka `SwitchRoot`） | 统一尺寸与主题色；使用 `defineModel()` 双向绑定 |
| `DfTabs` | 标签切换（Reka `TabsRoot`，`role=tab`） | 统一 `defineModel()` 双向绑定 |
| `DfModal` | 全站弹窗容器（Reka Dialog：焦点陷阱/恢复、Esc、遮罩、滚动锁定） | 禁止自定义遮罩和散装弹窗头部/底部 |
| `DfPopover` | 下拉浮层/菜单容器（Reka Popover，`z-[var(--z-popover)]`） | 禁止手写 `window.addEventListener('click')` 关闭浮层 |
| `DfFilePicker` | 文件选择（拖拽/点击） | `file` + `change` 是文件选择事件，登记为单向数据原语例外 |
| `DfAlert` | 统一 info/success/warning/danger 提示条（`role=alert/status/note`） | 用变体表达语义，danger/warning 默认断言式 live 语义 |
| `DfBadge` | 状态、计数徽标（`variant` / `size` / `dot`） | 不手写同款胶囊样式 |
| `DfEmptyState` | 无数据/无结果空态（图标 + 标题 + 说明） | 与 `DfLoadingState` 分工明确，不用散装骨架替代 |
| `DfField` | label + hint + error + required 表单字段包装 | 表单字段统一复用 |
| `DfMoreMenu` | 基于 `DfPopover` 的「更多」菜单（文字或图标触发器、分隔线、禁用/危险项） | 页头/行内更多操作收进菜单，不复制浮层模板 |
| `DfSegmented` | 分段切换（`defineModel()`、`aria-pressed`、`ariaLabel`） | 替代手写分段按钮 |
| `DfLoadingState` | 加载态展示 | 与 `DfEmptyState` / `DfAlert` 分工明确，不用散装骨架替代 |
| `DfProgressBar` | 进度展示 | 用于安装/下载等长任务进度 |
| `DfToastHost` | 全局 Toast 与确认弹窗宿主 | 破坏性确认走 `toast.confirm`（评审约定） |
| `DfSectionLink` | 区块标题 + 跳转/编辑按钮 | 禁止在页面内手写不同字号/边框的跳转小按钮 |

**`DfCard` 已删除**：该组件在生产代码中零使用（仅组件单测引用）且与页面实际卡片写法脱节，现已移除组件与测试覆盖；不得再引用 `DfCard`，若未来需要卡片容器再按实际需求重建。`features/town` 中 `exportNpcToDfCard` 等是角色卡 API 命名，与已删除的组件无关。

**控件与可访问性底线**：

- 交互控件优先使用上表原语；存量原生 `<select>` / `<input>` / `<textarea>` / `<button>` 不强制一次性清理，但新增代码不应增加（当前实测债务见 §7）。
- 图标按钮必须有可访问名称；可点击卡片用 `<button>` / `<RouterLink>`，不用裸 `<div @click>`；表单控件保留 focus 样式，禁止裸 `outline-none`。
- 切换类控件用 `aria-pressed`（或 Reka 等价语义）；页签用 `role=tab` / `aria-selected`。
- 弹窗/抽屉/浮层必须基于 Reka 封装（`DfModal` / `DfPopover` / 规划中的 `DfDrawer`）；禁止新增 `Teleport + fixed inset-0` 手写层。Esc 关闭、点击遮罩、焦点进入/恢复、`aria-modal`、滚动锁定由原语统一提供。
- **双向绑定**：新组件统一 `defineModel()`（`DfInput` / `DfSelect` / `DfSwitch` / `DfTabs` / `DfSegmented` 已使用）；`DfModal` 保留 `open` + `close`/`update:open` 显式事件语义；`DfFilePicker` 登记为单向数据原语例外。
- **`DfModal` 宽度**：承认 `width="max-w-*"` 为现有规范写法，常用档位为 `max-w-sm` / `max-w-md` / `max-w-lg` / `max-w-xl` / `max-w-2xl` / `max-w-3xl`；确需更大或定宽时用 `max-w-4xl` 或显式 CSS 长度（如 `680px`），不要随手新增任意数值。`size` 为可选简写（`sm`/`md`/`lg`/`xl`/`2xl`）；若要统一到 `size`，先补齐 `max-w-md` / `max-w-xl` / `max-w-3xl` 档位并另开迁移。
- **`DfModal` / `DfToastHost` / `DfButton` 可访问语义**：`DfModal` 关闭按钮与隐藏标题/描述走 i18n（`t('close')` / `t('dialogTitle')` / `t('dialogContent')`）；`DfToastHost` 按语义设置 `role=alert|status` 与 `aria-live`；`DfButton` 加载态设置 `aria-busy`。
- **更多菜单**：页头/行内的「更多」操作统一收进基于 `DfPopover` 的 `DfMoreMenu`（支持文字或自定义图标触发器、图标、分隔线、禁用/危险项与尾部插槽）；页面只提供数据，不复制浮层模板。不为它追加专属机器红线。

**规划新增的原语**（落地前先复用现有原语 + 复核实际需求）：

| 组件 | 解决的问题 |
| --- | --- |
| `DfDrawer` / `DfSheet` | 统一移动抽屉/侧滑层：Reka Dialog 语义、Esc、焦点陷阱/恢复；替换 6 处手写固定层与 `PlayPage` 移动抽屉 |
| `DfPill` | 统一胶囊标签（状态/计数徽标已由 `DfBadge` 提供） |
| `DfViewToggle` | 替代手写网格/列表切换，补齐 `role=tab` / `aria-pressed` |

---

## 5. 页面布局与交互约定

### 5.1 标准页面

- 标准页统一 `DfPageShell`；`hide-header` 仅用于确有自定义 hero/工作台的页面，并在此登记原因：`OverviewPage`（自定义总览 hero）、`SettingsPage`（分类导航 + 吸顶保存条）、`CreatorStudioPage`（IDE 工作台）。
- 页头 `#actions` 建议可见 2–4 个，高频主动作放右侧 primary / accent-soft，其余统一收进 `DfMoreMenu`；破坏性操作放分隔线下方、danger 样式并走 `toast.confirm`（**评审约定**，不做机器门禁）。
- `CreatorStudioPage` 已改用 `<DfPageShell hide-header dense>`；紧凑/全宽需求统一走 `DfPageShell` 的 `dense` / `fullBleed` 变体，禁止逐页用 `!py-*` / `!px-*` / `!space-y-*` 覆盖页壳。`fullBleed` 仅面向全宽画布/地图类页面，不强制迁移常规页面。

### 5.2 数据态与异步状态

- 加载/空态/错误态统一使用 `DfLoadingState` / 规划中的 `DfEmptyState` / `DfAlert`；加载失败不得用 `.catch(() => [])` 静默清空列表。
- 重复的 `loading/loaded/loadError + peekApiCache + try/catch/finally` 逻辑规划抽为 `useCachedResource`（新代码强制、存量逐步迁移）。
- `useAsyncAction`（已有定义与单测，当前业务零消费）用于统一 busy/防重入/错误处理，新页面优先使用。
- 成功/失败提示使用语义正确的词条，禁止复用「设置已保存」给创建/克隆/导入等动作（**评审约定**）。

### 5.3 未保存保护

- 现有基础设施：`composables/useBeforeUnloadGuard.ts`（目前仅 `SettingsPage` 使用，且已有 `onBeforeRouteLeave`）；`LorebookPage` 已有 `onBeforeRouteLeave`，其 `useLorebookWorkspace` 自己注册了 `beforeunload`。
- 规划在 `useBeforeUnloadGuard.ts` 之上封装 `useUnsavedGuard({ isDirty, save, discard })`，不新建第三套机制；首批接入当前完全无保护的 **Creator Studio（`CreatorStudioPage`）、角色卡编辑弹窗（`CharacterCardEditorModal`）、内容审校弹窗（`ContentTextReviewModal`）、Create 向导（`CreatePage`）**；`SettingsPage` / `LorebookPage` 改为复用统一封装。
- 弹窗关闭前确认、关闭后清理草稿，避免重开看到上一个文件/草稿。

### 5.4 响应式与无障碍

- 触控目标 ≥ 40–44px（桌面紧凑按 §1 标尺）；图标按钮必须有可访问名称；切换类 `aria-pressed`；页签 `role=tab` / `aria-selected`。
- 抽屉/全屏 HUD 补 Esc 与焦点进入/恢复；`index.html` 已设置 `viewport-fit=cover`，安全区使用 `env(safe-area-inset-*)`（`AppShell` 移动抽屉已预留上/下安全区）；`prefers-reduced-motion` 统一处理。
- 明暗双主题必检：新增卡片、弹层与文字对比度必须在 Dark 与 Light（暖羊皮纸）双模式下可读且无发黑死影（**评审约定**）。

### 5.5 国际化与文案

- 面向用户文案必须走 `vue-i18n` 五语词条 `src/i18n/locales/{zh-CN,en,ja,de,ru}.json`；禁止界面文案使用 `locale.startsWith('zh') ? ... : ...` 或内联中英三元。
- **区分界面文案与内容语言解析**：
  - 界面文案：必须走 `t()`。
  - 内容字段解析：已新增共享函数 `resolveLocalizedField(field, locale)`（`src/lib/localizedField.ts`）：`zh*` locale 优先取 `zh` 再回退 `en`，其它 locale 优先取 `en` 再回退 `zh`，空字符串（含纯空白）视为缺失。`HonorsCampaignCarousel.vue` 的 `title_zh` / `title_en` 分支已迁移到该函数；其余仅提供中英的内容字段（如 `builderHelper`、`creatorTemplates`、`moduleAdders`、`ruleDisplay` 等）逐步迁移，不按界面文案门禁误伤。
- 内容语言与界面语言分离；`usePlayChronicleMotion` 等过滤逻辑改用服务端事件类型/结构化字段，不依赖中文/英文字符串比较。
- 英文错误兜底改 `t()`；五语 QA 逐步补齐 `ja` / `de` / `ru` 与英文相同的非专有名词条目。

---

## 6. 特殊布局登记表

例外必须显式登记；下列区域允许特殊布局，但仍遵守弹层、焦点、i18n、z-index 与未保存保护等底线。

| 类型 | 页面/区域 | 允许特殊点 | 仍必须遵守 |
| --- | --- | --- | --- |
| 沉浸式 | `LoginPage` / `JoinPage` / Play（路由入口 `features/rulesets/PlayEntryPage.vue`，渲染 `pages/play/PlayPage.vue`） | 自管页壳与视觉 | 弹层/焦点/i18n/主题 token |
| 全屏 HUD | `Dnd2024CombatStage.vue` / `TacticalBoardPanel.vue` | 自定义舞台、画布、拖拽 | Esc/焦点可达、z-index 语义、移动安全区 |
| 向导 | `CreatePage.vue` | 左侧步骤轨 + 内容区 | 未保存保护、表单原语、按钮层级 |
| 主从工作台 | `LorebookPage.vue` | 双栏编辑与小操作区 | 弹窗/菜单/i18n/focus |
| IDE | `CreatorStudioPage.vue` | 三栏可拖宽、诊断抽屉 | 页壳变体、未保存保护、i18n/a11y |
| 设置 | `SettingsPage.vue` | 分类导航 + 吸顶保存条 | 表单原语、未保存保护 |
| 画布 | `MapPage.vue` / `TacticalSceneEditorPage.vue` | SVG/Canvas 编辑 | 加载/错误态、i18n、键盘可达 |
| 独立子系统 | `features/town/**` | 独立 token/样式/引擎 | 新功能先拆域并登记棘轮；新文件 ≤ 500 行、存量只降不增 |

---

## 7. 现状登记（当前基线实测）

以下数字用于避免凭印象评审；行数棘轮与计数债务基线已是机器门禁（见 §8），其余为评审约定。

- 源码约 **787** 个 `.vue/.ts/.css` 文件 / **156,962** 行；Vitest **172** 个测试文件 / **842** 个用例；五语词条各 **6,469** 键，`locales:check` 校验 **4,788** 处静态 `t()` 引用；`ja` / `de` / `ru` 与英文相同的值分别为 **1,542 / 1,629 / 1,740** 条。
- `components/ui/` 共 **19** 个 `Df*` 组件（`DfCard` 已删除）；`useAsyncAction` 业务消费 **0**。
- 自造固定浮层 **6** 处：`CommandPalette`、`ThemePanelDrawer`、`AppShell` 移动抽屉、`DfImageLightbox`、`BadgeInspectModal` 放大层（以上 5 处为 `Teleport + fixed inset-0` 手写层），以及 `ContextualGuide`（fixed 固定层，已有 role/tabindex 但焦点未真正移入）；另有 `PlayPage` 移动抽屉使用 `fixed inset-0 z-30` 但非 Teleport，单独列入迁移清单。
- 原生控件、硬编码颜色、任意数值 z-index、图标按钮缺可访问名称的实测数与非 town 口径见 §8「计数债务基线」；`features/town/**`、`i18n/**`、测试与 `components/ui/**` 不计入计数债务。

---

## 8. 自动化门禁与行数基线

提 PR 前在 `frontend-v3/` 执行 `npm run check`（`typecheck + lint + test + locales:check + audit:ui`）与 `npm run build`。

`scripts/audit_v3_design_system.py` 自动拦截：

- 引入 `naive-ui`、`@vicons/ionicons5` 或旧版全局样式（`forbidden-import`）
- 在 `.vue` 中编写非 `scoped` 的 `<style>` 造成全局裸标签污染（`unscoped-style`）
- 内联双语三元 `zh/isZh/isChinese ? '中文' : ...`（`inline-i18n-ternary`；反向分支暂未覆盖）
- 标准页面跳过 `DfPageShell` 自造页头与外框（`missing-page-shell`，仅扫 `pages/` 下 `*Page(s).vue`）
- 单文件行数超过上限（`file-too-large`）
- 原始 Unicode Emoji（`forbidden-emoji`，覆盖 `U+1F300–U+1FAFF`；`features/town/**` 与 `i18n/**` 仍豁免 Emoji 检查）
- 计数设计债务超过只降不增上限（`design-debt`，口径见 §8「计数债务基线」）
- 基线文件（town 行数 / 计数债务）存在但不可读、不是合法 JSON 或字段类型不合法时，审计与 `--update-baseline` 均非零退出且不改写任何文件（fail-closed）

### 行数棘轮（只降不增）

- 任何**新** `.vue` / `.ts` / `.css` 文件不得超过 **500** 行（含新增的 `features/town/**` 文件）；`i18n/**` 词条目录豁免行数检查。
- 非 town 存量超限文件由 `FILE_LINE_RATCHET` 锁定（16 条）；表中「上限」是棘轮天花板，「实测」是当前基线行数，二者不要混写。拆瘦后应下调或移除对应条目。

| 非 town 文件 | 上限 | 实测 |
| --- | ---: | ---: |
| `api/types.ts` | 602 | 599 |
| `features/play-panels/PlayDeepPanelsModal.vue` | 588 | 420 |
| `features/rulesets/RulesetPlayDrawer.vue` | 764 | 359 |
| `pages/characters/CharactersPage.vue` | 854 | 601 |
| `pages/overview/OverviewPage.vue` | 665 | 609 |
| `pages/play/PlayChronicle.vue` | 624 | 620 |
| `pages/play/PlayPage.vue` | 805 | 805 |
| `pages/play/PlaySidebar.vue` | 727 | 626 |
| `pages/play/PlayToolsModals.vue` | 574 | 502 |
| `pages/play/TacticalBoardPanel.vue` | 917 | 879 |
| `pages/settings/ExperiencePanes.vue` | 611 | 603 |
| `pages/settings/InfraPanes.vue` | 730 | 607 |
| `pages/settings/ModelsPane.vue` | 533 | 421 |
| `pages/workspace/ContentPages.vue` | 694 | 524 |
| `peer/game/bridge.ts` | 638 | 638 |
| `styles/app.css` | 730 | 692 |

- `features/town/**` 存量 > 500 行的 **16** 个文件由 [scripts/v3_design_system_baseline.json](../scripts/v3_design_system_baseline.json) 的 `town_file_lines` 锁定（只降不增）：当前最大热点为 `store.ts`（2556）、`Hd2dCanvas.vue`（1499）、`registry.ts`（1277）、`TownLobbyView.vue`（1221）、`TownScene.ts`（1219）、`types.ts`（1058）、`WorldForgeModal.vue`（1050）、`BookModal.vue`（1039）；完整 16 条见 JSON。`NewTownWizardModal.vue`（3177→145）与 `TownHud.vue`（2750→107）已拆分到 500 行以下，已从基线移除；`copy.ts` 已拆分为 `copy/*`。基线条目当前值等于实测行数（即棘轮上限）。
- `python scripts/audit_v3_design_system.py --update-baseline` 同时维护 town 行数基线与 §8「计数债务基线」：JSON 不存在时首次运行会记录当前实测（town 记录 >500 行文件），已有基线后只做**只降不增**更新——变矮则下调上限，文件删除或回到 ≤ 500 行（计数归零/指标退役）则移除条目/键，**不会上调**已存在指标的上限，也**不会**把新增的超大 town 文件纳入豁免（新 town 文件始终受 500 行限制）。计数债务中新增的指标键按实测值首次登记。任一份基线文件已存在但解析失败或类型非法时直接报错退出，不写回文件。

### 计数债务基线（只降不增）

[scripts/v3_design_system_debt_baseline.json](../scripts/v3_design_system_debt_baseline.json) 的 `debt_counts` 记录非 town 界面存量债务上限；当前实测超过上限即失败（`design-debt`）。口径：只看 `frontend-v3/src`，排除 `features/town/**`、`i18n/**`、`__tests__/**` 与 `*.spec.*`、`components/ui/**`（Df* 原语本身合法包装原生控件）。

| 指标键 | 规则 | 上限（=实测） |
| --- | --- | ---: |
| `raw-select` | `.vue` 模板中小写原生 `<select` 开始标签数（去掉 `<script>`、`<style>`、HTML 注释；`<DfSelect>` 等组件不计） | 110 |
| `raw-input` | 同上，原生 `<input` | 197 |
| `raw-textarea` | 同上，原生 `<textarea` | 67 |
| `raw-button` | 同上，原生 `<button` | 496 |
| `hand-rolled-overlays` | 同时含 `<Teleport to="body">` 与 `class`/`:class` token 中 `fixed` + `inset-0`/`inset-y-0` 的 `.vue` 文件数 | 6 |
| `arbitrary-z-index` | `.vue`/`.ts`/`.css` 中 `z-[<整数>]` 出现次数（`z-[var(--...)]` 不计） | 0 |
| `hardcoded-colors` | `.vue` 的 `<template>` 与 `<style>` 中 `#rgb`/`#rrggbb`/`#rrggbbaa` 与 `rgb(`/`rgba(` 出现次数（`<script>` 不计） | 98 |
| `icon-buttons-missing-label` | 模板中仅含图标（`<svg>` 或大写组件）、无可见文本或 `{{ }}` 插值，且标签缺少 `aria-label`/`:aria-label`/`aria-labelledby`/`title`/`:title` 的 `<button>` 数 | 57 |

- 硬编码颜色排除绘制类文件（`COLOR_EXCLUDED_*`）：`features/rulesets/dnd2024/combat/**`、`features/map/**`（Canvas/SVG 棋盘与地图）、`pages/play/TacticalBoardPanel.vue`、`features/assistant/AssistantOrbAvatar.vue`（装饰光球）、`components/common/DfQrCode.vue`（SVG 二维码）、`features/honors/BadgeInspectModal.vue`（SVG 勋章放大层）；token/主题定义在 `.css`/`.ts`（如 `styles/app.css`、`lib/theme.ts`），不在 `.vue` 扫描范围内。
- 界面文案内联双语仍由硬规则 `inline-i18n-ternary`（`ZH_TERNARY_RE`）拦截，不单独计为债务指标；`startsWith('zh')`、`title_zh`/`title_en` 等当前出现于内容语言解析（`resolveLocalizedField`、`builderHelper`、`ruleDisplay` 等），属于内容字段解析而非界面文案，避免误判故不纳入计数。

---

## 9. 非目标

- 不把 `frontend-v2` 拉回设计系统，不为 V2 做视觉统一。
- 不强制所有页面使用完全相同的布局/卡片数量/视觉风格。
- 不做没有行为收益的类名/token 批量改写。
- 不为单个组件/单个页面临时新增专属机器红线；破坏性确认、更多菜单收纳、语义 toast 等无法可靠自动检查的保留为评审约定。
- 不将内部实现词/迁移过程/PR 编号写进玩家可见 UI 文案。
