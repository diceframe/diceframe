# DiceFrame Frontend V3

现代 Vue 3.5 + TypeScript + Vite 8 + Tailwind CSS v4 + Reka UI + Pinia 前端工作区。

> 多人协作前请先完整阅读正式工程契约：[docs/FRONTEND_V3_COLLABORATION_SPEC.md](../docs/FRONTEND_V3_COLLABORATION_SPEC.md)
> 界面、布局、公共组件与设计系统门禁见：[frontend-v3/DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)（修改 V3 界面前先读）
> 架构与热更新规范参考：[docs/ARCHITECTURE_CN.md](../docs/ARCHITECTURE_CN.md) · [docs/adr/0018-frontend-bundle-hot-update.md](../docs/adr/0018-frontend-bundle-hot-update.md)

---

## 快速开始

```bash
cd frontend-v3
npm install --legacy-peer-deps
npm run dev      # 默认 http://127.0.0.1:5179，API 代理至 http://127.0.0.1:18000
```

> 注：由于 `grid-engine@2.55.1` 声明的 peer 范围滞后于 `phaser@^4.2.1`，安装依赖时请带 `--legacy-peer-deps`。

---

## 常用脚本

| 命令 | 作用 |
| --- | --- |
| `npm run dev` | 启动 Vite 开发服务器（含 `/api` 与 `/ws` 代理） |
| `npm run check` | **提 PR 前一键全量门禁**：`typecheck` + `lint` + `test` + `locales:check` + `audit:ui` |
| `npm run build` | 类型检查并构建生产产物至 `../static-v3/` |
| `npm run lint` / `npm run lint:fix` | ESLint 10（`eslint-plugin-vue` + `typescript-eslint`）静态检查与自动修复 |
| `npm run test` / `npm run test:watch` | 运行 Vitest（`happy-dom` + `@vue/test-utils`）单元与组件测试 |
| `npm run locales:check` | PR 门禁：校验五个 JSON 文件、零 `@v2-i18n` 与 `t('...')` 至少存在于 `zh-CN` 或 `en`（`locales:check:strict` 用于发版前强卡中英 100% 对齐，`locales:missing` 列出待补译键） |
| `npm run audit:ui` | 设计系统守卫（禁 Naive UI / 禁无 scoped 样式 / 禁内联双语 / 禁 Emoji / 500 行棘轮，含 town 存量基线；非 town 存量原生控件、手写 Teleport 浮层、任意数值 z-index、硬编码颜色、图标按钮缺可访问名称按计数债务基线只降不增；`python ../scripts/audit_v3_design_system.py --update-baseline` 只降不增更新两份基线，基线文件损坏时 fail-closed 不改写） |

---

## 目录架构

```text
frontend-v3/
├── eslint.config.js          # ESLint 10 Flat Config (Vue 3 + TS)
├── vitest.config.ts          # Vitest 测试配置 (happy-dom)
└── src/
    ├── api/
    │   ├── client.ts         # 统一 HTTP/SSE/Peer 请求客户端与鉴权令牌管理
    │   ├── types.ts          # 核心领域 DTO 类型定义
    │   ├── endpoints.ts      # 兼容聚合导出入口（10 行 barrel）
    │   └── modules/          # 按业务域拆分 API（games / catalog / lorebook / characters / config / plugins / system / generation / assistant）
    ├── components/
    │   ├── ui/               # 共享无障碍原语（DfButton / DfInput / DfSelect / DfSwitch / DfTabs / DfModal / DfPopover / DfFilePicker / DfLoadingState / DfProgressBar / DfToastHost / DfSectionLink / DfPageShell 等；详见 DESIGN_SYSTEM.md）
    │   ├── character/        # 唯一共享角色卡表单 CharacterSheetForm.vue
    │   └── shell/            # 应用外壳 AppShell / CommandPalette / ThemePanelDrawer / UpdatePromptModal / UpdateReadinessBanner 等
    ├── composables/          # 可复用逻辑与异步/表单/流式/战术棋盘状态（useAsyncAction / useFormValidation / useGameStream / useGameAudio / useSidebarResize / useTacticalSceneState / useOverviewWorkspace / useLorebookWorkspace）
    ├── features/             # 高内聚领域模块（rulesets / play-panels / assistant / honors / modules / tactical-scene / content-review / town）
    ├── i18n/
    │   ├── index.ts          # 独立 vue-i18n 实例与语言自动检测（零 frontend-v2 源码耦合）
    │   └── locales/          # 五语 JSON 词条（zh-CN / en / ja / de / ru）
    ├── pages/                # 路由页面编排（按域分目录，新文件 <= 500 行）
    ├── router/               # 路由与守卫（懒加载）
    ├── stores/               # Pinia 全局状态（useGamesStore / useSettingsStore / useToastStore / useUpdateStore / useInstallTaskStore）
    └── styles/               # app.css 语义 token、@theme 桥接与多题材皮肤（禁止在 SFC 写非 scoped 样式）
```

> 关于静态资源：公共图集、立绘与小镇资源统一存放于仓库根目录 `static-shared/`，由后端 `/v2-assets/` 与 `/shared-assets/` 单份提供（`vite.config.ts` 中 `publicDir: false`，不向 `static-v3/` 重复复制，确保热更新包与安装包精简且后续下线 V2 零耦合）；**业务源码与 i18n 已与 `frontend-v2` 完全解耦**。

---

## Vue 3 最佳实践红线

> 控件尺寸、Df* 原语、弹层、z-index、特殊布局例外与行数基线以 [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) 为唯一事实来源。

1. **交互原语优先 Reka UI**：弹窗用 `DfModal`、开关用 `DfSwitch`、下拉浮层用 `DfPopover`、标签切换用 `DfTabs`，禁止手写 `window.addEventListener('click')` 关闭弹层。
2. **双向绑定用 `defineModel()`**：禁止在子组件中直接修改 `props.*`（`vue/no-mutating-props` 为 error）。
3. **复杂逻辑沉入 `src/composables/`**：页面文件只负责视图编排与事件转发；有副作用（timer / EventSource / listener / Audio）的逻辑必须注册 `onBeforeUnmount` 清理。
4. **API 按域归位**：通用接口放在 `src/api/modules/<domain>.ts`，领域专属接口放在 `src/features/<domain>/api.ts`。
5. **词条写入 `src/i18n/locales/*.json`**：功能 PR 至少提供贡献者熟悉的一种核心语言（`zh-CN.json` 或 `en.json`）并通过 `npm run locales:check`；运行时自动双向回退，正式发版前由 `npm run locales:check:strict` 收口中英 100% 齐平。日德俄翻译可按[翻译维护指南](../docs/zh/translations.md)单独提交。
