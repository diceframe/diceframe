# Tactical HUD Theme 样板主题

中文 | [English](README_EN.md)

这是 DiceFrame **v3 完整主题契约**的官方样板插件。与只允许 CSS 变量的 `paper-theme` 不同，它演示主题如何通过 `theme.style` 权限携带完整样式表与主题资源，做出官方内置皮肤之外的游戏化外观。

## 能力

- `theme.tokens`：任意 `--*` 自定义属性，作为样式表的调色板输入。
- `theme.style`：插件包内的 `.css` 样式表，可覆盖应用内任意界面样式（面板、按钮、导航、滚动条等）。
- `theme_assets`：样式表引用的 SVG / 字体 / 位图资源，通过 `/api/plugins/assets/<plugin_id>/...` 同源下发。
- `copy`：按语言覆盖已存在的 i18n 文案（不能覆盖授权、安全、确认与删除类文案）。
- `layout`：在宿主白名单区块上声明隐藏与顺序（`overview.guide` / `overview.stats` / `overview.featured` / `overview.library` 等），不注入任意 DOM。

主题在用户选中期间生效，切换到其它主题或清除主题时会移除样式表。

## 打包与安装

```powershell
python scripts\package_plugin.py plugins\examples\tactical-hud-theme --overwrite
```

安装并启用后，在 **管理 → 插件 → 主题** 里选择 `Tactical HUD`。

## 安全模型

完整样式表与主应用同源，等价于可信代码：它能改变全部界面外观，也能通过 `url()` / `@font-face` 发起请求，甚至遮挡真实控件。因此：

- 安装来源不明的主题前请确认作者可信；
- 经由官方市场分发的主题仍走审核哈希；
- 主题能力不包含 JavaScript，插件不能借此读取账号数据或执行脚本。

## 目录结构

```
tactical-hud-theme/
├── plugin.json              # 声明 theme.style 权限与 theme_assets 贡献
└── theme/
    ├── theme.json           # schema_version 3：tokens + styles
    ├── tactical-hud.css     # 完整样式表
    └── hud-grid.svg         # 样式表引用的纹理资源
```