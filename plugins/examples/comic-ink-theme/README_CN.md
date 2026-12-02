# Comic Ink Theme 漫画分镜主题

中文 | [English](README_EN.md)

DiceFrame v3 完整主题契约的漫画/动漫分镜样板：粗墨线描边、错位面板阴影、网点纹理与速度线，配连载式文案覆盖与白名单区块重排。不依赖任何外部插画，全部为原创 CSS/SVG。

## 能力

- `theme.tokens`：漫画调色板与圆润标题字体。
- `theme.style`：完整样式表，覆盖面板、按钮、输入框、滚动条与总览页视觉。
- `theme_assets`：网点 SVG。
- `copy`：中英文覆盖总览标题、副标题与“分镜档案”文案。
- `layout`：隐藏新手指引卡，并把统计块排到精选冒险之前。

主题不包含脚本：文案只能覆盖已存在的 i18n key，布局只能操作宿主白名单区块。

## 打包与安装

```powershell
python scripts\package_plugin.py plugins\examples\comic-ink-theme --overwrite
```

安装并启用后，在 **管理 → 插件 → 主题** 里选择 `Comic Ink`。

## 安全模型

完整样式表与主应用同源，等价于可信代码：它能改变全部界面外观并发起外链请求。安装来源不明的主题前请确认作者可信；官方市场分发的主题仍按 artifact 哈希审核。主题能力不包含 JavaScript。