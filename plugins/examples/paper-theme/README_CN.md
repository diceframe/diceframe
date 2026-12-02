# Paper Theme 示例主题

中文 | [English](README_EN.md)

这是 DiceFrame 的主题示例插件，演示 `theme` 插件如何贡献安全 CSS 变量。

## 打包

```powershell
python scripts\package_plugin.py plugins\examples\paper-theme --overwrite
```

安装并启用后，可以在 WebUI 的“管理 → 插件 → 主题”里选择 `Paper Theme`。

本示例只使用 v2 的 CSS 变量能力。需要完整样式表与主题资源时，请参考 `plugins/examples/tactical-hud-theme/` 的 schema_version 3 契约，并声明 `theme.style` 权限；主题插件仍然不支持脚本或 Vue 组件。
