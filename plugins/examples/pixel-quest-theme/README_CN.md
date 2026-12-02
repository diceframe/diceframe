# Pixel Quest Theme 像素冒险主题

中文 | [English](README_EN.md)

DiceFrame v3 完整主题契约的像素 RPG 样板：硬朗 3px 边框、错位像素阴影、抖动纹理、任务板式文案覆盖与白名单区块重排。

## 能力

- `theme.tokens`：8-bit 调色板与等宽标题字体。
- `theme.style`：完整样式表，覆盖面板、按钮、输入框、滚动条与总览页视觉。
- `theme_assets`：样式表引用的像素抖动/网格 SVG。
- `copy`：中英文覆盖总览标题、副标题与“冒险档案”文案。
- `layout`：隐藏新手指引卡，并把统计块排到精选冒险之前。

主题不包含脚本：文案只能覆盖已存在的 i18n key，布局只能操作宿主白名单区块。

## 打包与安装

```powershell
python scripts\package_plugin.py plugins\examples\pixel-quest-theme --overwrite
```

安装并启用后，在 **管理 → 插件 → 主题** 里选择 `Pixel Quest`。

## 安全模型

完整样式表与主应用同源，等价于可信代码：它能改变全部界面外观并发起外链请求。安装来源不明的主题前请确认作者可信；官方市场分发的主题仍按 artifact 哈希审核。主题能力不包含 JavaScript。

## 目录结构

```
pixel-quest-theme/
├── plugin.json
└── theme/
    ├── theme.json          # schema_version 3：tokens + styles + copy + layout
    ├── pixel-quest.css
    ├── pixel-dither.svg
    └── pixel-grid.svg
```