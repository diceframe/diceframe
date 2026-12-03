# Comic Ink Theme

[中文](README_CN.md) | English

A manga/comic-panel sample built on DiceFrame's v3 full theme contract: bold ink outlines, offset panel shadows, halftone dots and speed lines, with serialized copy overrides and whitelisted region reordering. No external artwork; everything is original CSS/SVG.

## Capabilities

- `theme.tokens`: comic palette and a rounded display face.
- `theme.style`: a full stylesheet covering panels, buttons, inputs, scrollbars and the overview surface.
- `theme_assets`: the halftone SVG.
- `copy`: zh/en overrides for the overview title, subtitle and panel-archive label.
- `layout`: hides the getting-started card and orders stats above the featured adventure.

The theme ships no script: copy can only override existing i18n keys, and layout can only touch host-whitelisted regions.

## Package and install

```powershell
python scripts\package_plugin.py plugins\examples\comic-ink-theme --overwrite
```

After installation and enablement, select `Comic Ink` under **Management → Plugins → Themes**.

## Security model

A full stylesheet shares the main app origin, so it is trusted code: it can restyle every surface and make outbound requests. Verify the author before installing a theme from an untrusted source; marketplace distribution still goes through artifact-hash review. The theme capability never includes JavaScript.