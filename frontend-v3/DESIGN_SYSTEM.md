# DiceFrame v3 UI 设计系统与编码规范

> **唯一视觉事实来源**：所有 `frontend-v3/src/pages/` 下的页面必须遵守本规范，禁止各页面私自发明按钮尺寸、页头结构、弹窗外观或裸标签全局 CSS。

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

## 2. 必须使用的标准原语（禁止页面手写重复样式）

| 原语组件 | 职责 | 铁律 |
| :--- | :--- | :--- |
| `DfPageShell` | 全站非沉浸页面的统一外框与页头（眉标 + 衬线大标题 `28–30px` + 副标题 + 右侧操作区） | 除 `/login`、`/join`、`/play` 沉浸全屏页外，**所有页面必须使用 `DfPageShell`** |
| `DfButton` | 全站所有行动按钮（`primary` / `accent-soft` / `default` / `outline` / `ghost` / `danger`） | **同一排按钮必须全部使用 `DfButton` 且统一 `size`**，禁止手写 `<button class="h-10 ...">` 与 `DfButton` 混排 |
| `DfInput` | 单行输入框（`h-10`, `14px`, `rounded-xl`） | 与 `DfButton size="md"` 等高 |
| `DfCard` | 磨砂琉璃面板容器（`.df-glass-panel rounded-2xl p-5 md:p-6`） | 卡片内不再套多层无意义边框盒（最多 1 层内部分区） |
| `DfModal` | 全站弹窗容器 | 禁止自定义遮罩和散装弹窗头部/底部 |
| `DfSwitch` | 布尔开关 | 统一尺寸与主题色 |

---

## 3. 多题材可换皮的华丽装饰架构（非单一奇幻特化）

- DiceFrame 面向奇幻、调查恐怖、赛博朋克、武侠仙侠、现代都市等多题材，**禁止在业务组件中写死某一题材专属的装饰贴图或固定金色**。
- 所有「华丽感」材质统一抽离为 Token（定义于 `src/styles/app.css`）：
  - `--btn-primary-bg` / `--btn-primary-shadow`（金属/流光主按钮渐变与镜面投影）
  - `--title-gradient`（衬线大标题与核心指标光感渐变）
  - `--frame-inner-ring`（双层微光折射内框）
  - `--ambient-orb-1` / `--ambient-orb-2`（动态氛围双光晕）
  - `--medallion-bg`（重点图标徽章底座）
- 内置 6 套跨题材肤色（`midnight` 星海秘典、`royal` 王廷鎏金、`jade` 翡翠远境、`crimson` 绯红余烬、`cyber` 霓虹赛博、`eldritch` 迷雾黄铜），未来扩展任何新主题或插件主题，只需覆盖上述 CSS Token 即可让全站同步切换华丽质感。
- **英文装饰眉标规则**：仅在中文/日文（`zh-CN` / `ja`）下渲染西文装饰眉标；英文/德语/俄语下自动隐藏，避免重复与“未翻译感”。
- **iOS 液态玻璃铁律（严禁叠加）**：
  - `.df-liquid-glass` / `.df-liquid-pill` **只允许**用于直接悬浮在原画、棋盘或暗幕之上的顶层浮层（登录/加入卡片、`DfModal`、`CommandPalette`、Toast、Hero 指标胶囊、战术棋盘悬浮 HUD、回到底部胶囊）。
  - **严禁**在已有模糊背景的容器内部再套一层液态玻璃或重模糊卡片，也禁止给弹窗遮罩层叠第二层 `backdrop-blur`。

---

## 4. 自动防屎山门禁（每次提交必跑）

在 `frontend-v3/` 目录执行：

```powershell
npm.cmd run audit:ui
npm.cmd run build
```

`scripts/audit_v3_design_system.py` 会自动拦截以下违规：
- 引入 `naive-ui`、`@vicons/ionicons5` 或旧版全局样式
- 在 `.vue` 中编写非 `scoped` 的 `<style>` 造成全局裸标签污染
- 新增内联双语三元（`zh ? '...' : '...'`）
- 标准页面跳过 `DfPageShell` 自造页头与外框
