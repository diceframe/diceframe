# Tactical HUD Theme Sample

[中文](README_CN.md) | English

This is the official sample of DiceFrame's **v3 full theme contract**. Unlike `paper-theme`, which only sets CSS custom properties, it demonstrates how a theme uses the `theme.style` permission to ship a real stylesheet and packaged assets for a game-style interface beyond the built-in skins.

## Capabilities

- `theme.tokens`: any custom property, used as the stylesheet's palette input.
- `theme.style`: `.css` stylesheets inside the package that may override any app surface (panels, buttons, navigation, scrollbars, and more).
- `theme_assets`: SVG, font, or bitmap resources referenced by the stylesheet and served same-origin from `/api/plugins/assets/<plugin_id>/...`.
- `copy`: per-locale overrides for existing i18n keys (consent, security, confirmation, and destructive labels are host-owned).
- `layout`: hide or reorder whitelisted host regions (`overview.guide`, `overview.stats`, `overview.featured`, `overview.library`, and so on) without injecting DOM.

The theme applies while the user has it selected; switching or clearing the theme removes its stylesheets.

## Package and install

```powershell
python scripts\package_plugin.py plugins\examples\tactical-hud-theme --overwrite
```

After installation and enablement, select `Tactical HUD` under **Management → Plugins → Themes**.

## Security model

A full stylesheet shares the main app origin, so it is trusted code: it can restyle every surface, make outbound requests through `url()` / `@font-face`, and overlay real controls. Therefore:

- Verify the author before installing a theme from an untrusted source.
- Themes distributed through the official marketplace still go through artifact-hash review.
- The theme capability never includes JavaScript; a theme cannot read account data or execute scripts.

## Layout

```
tactical-hud-theme/
├── plugin.json              # declares theme.style and theme_assets contributions
└── theme/
    ├── theme.json           # schema_version 3: tokens + styles
    ├── tactical-hud.css     # the full stylesheet
    └── hud-grid.svg         # texture referenced by the stylesheet
```