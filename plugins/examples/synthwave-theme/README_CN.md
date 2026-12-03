# Synthwave Drive Theme 落日飞驰主题

中文 | [English](README_EN.md)

DiceFrame v3 完整主题契约的合成波/复古波样板：落日渐变、透视霓虹网格、铬合金标题与品红-青色辉光，配夜航式文案覆盖与白名单区块重排。纯 CSS 实现，无外部素材。

## 能力

- `theme.tokens`：合成波调色板与宽体标题字体。
- `theme.style`：完整样式表，覆盖面板、按钮、输入框、滚动条与总览页视觉。
- `copy`：中英文覆盖总览标题、副标题与“夜航档案”文案。
- `layout`：隐藏新手指引卡，并把统计块排到精选冒险之前。

主题不包含脚本：文案只能覆盖已存在的 i18n key，布局只能操作宿主白名单区块。

## 打包与安装

```powershell
python scripts\package_plugin.py plugins\examples\synthwave-theme --overwrite
```

安装并启用后，在 **管理 → 插件 → 主题** 里选择 `Synthwave Drive`。

## 安全模型

完整样式表与主应用同源，等价于可信代码：它能改变全部界面外观并发起外链请求。安装来源不明的主题前请确认作者可信；官方市场分发的主题仍按 artifact 哈希审核。主题能力不包含 JavaScript。