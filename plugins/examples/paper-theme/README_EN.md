# Paper Theme Example

[中文](README_CN.md) | English

This DiceFrame example demonstrates how a `theme` plugin contributes safe CSS custom properties.

## Package

```powershell
python scripts\package_plugin.py plugins\examples\paper-theme --overwrite
```

After installation and enablement, select `Paper Theme` under **Management → Plugins → Themes**.

This sample uses the v2 CSS-variable capability only. For full stylesheets and theme assets, see the schema_version 3 contract in `plugins/examples/tactical-hud-theme/` and declare the `theme.style` permission; theme plugins still cannot inject scripts or Vue components.
