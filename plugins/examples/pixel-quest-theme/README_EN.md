# Pixel Quest Theme

[中文](README_CN.md) | English

A pixel-RPG sample built on DiceFrame's v3 full theme contract: hard 3px frames, offset pixel shadows, dither textures, quest-board copy overrides and whitelisted region reordering.

## Capabilities

- `theme.tokens`: 8-bit palette and a monospace display face.
- `theme.style`: a full stylesheet covering panels, buttons, inputs, scrollbars and the overview surface.
- `theme_assets`: the pixel dither/grid SVGs referenced by the stylesheet.
- `copy`: zh/en overrides for the overview title, subtitle and archive-stats label.
- `layout`: hides the getting-started card and orders stats above the featured adventure.

The theme ships no script: copy can only override existing i18n keys, and layout can only touch host-whitelisted regions.

## Package and install

```powershell
python scripts\package_plugin.py plugins\examples\pixel-quest-theme --overwrite
```

After installation and enablement, select `Pixel Quest` under **Management → Plugins → Themes**.

## Security model

A full stylesheet shares the main app origin, so it is trusted code: it can restyle every surface and make outbound requests. Verify the author before installing a theme from an untrusted source; marketplace distribution still goes through artifact-hash review. The theme capability never includes JavaScript.

## Layout

```
pixel-quest-theme/
├── plugin.json
└── theme/
    ├── theme.json          # schema_version 3: tokens + styles + copy + layout
    ├── pixel-quest.css
    ├── pixel-dither.svg
    └── pixel-grid.svg
```