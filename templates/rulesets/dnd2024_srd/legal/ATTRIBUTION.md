# Attribution

This work includes material from the System Reference Document 5.2.1 (“SRD 5.2.1”) by Wizards of the Coast LLC, available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the Creative Commons Attribution 4.0 International License, available at https://creativecommons.org/licenses/by/4.0/legalcode.

DiceFrame's original code, original adventures, presets, tutorial copy, translations, and visual assets are governed by their respective repository or asset licenses.

## Spell description text

`content/spell_catalogs/srd_spell_descriptions.json` reproduces the spell
descriptions of SRD 5.2.1. The text was transcribed through the dnd5eapi
mirror (https://www.dnd5eapi.co, `/api/2024/spells`) and is redistributed here
under the same CC-BY-4.0 terms as the SRD itself; the file carries the
attribution and license identifiers in its own header, so a consumer that loads
only this catalog still knows where the prose came from. Regenerate it with
`scripts/rulesets/import_srd_spell_descriptions.py` — never hand-edit prose.

## Adventuring Gear text

`content/equipment_catalogs/srd_adventuring_gear.json` reproduces the
Adventuring Gear entries of SRD 5.2.1 -- the subsection that list, not the
equipment chapter as a whole. Membership, text, price, weight and the pack
contents all come from dnd5eapi's 2024 `adventuring-gear` category and are
redistributed under the same CC-BY-4.0 terms as the SRD. Regenerate with
`scripts/rulesets/import_srd_adventuring_gear.py`.

## Tools text

`content/equipment_catalogs/srd_tools.json` reproduces the Tools table of SRD
5.2.1 (artisan's tools, kits, musical instruments, gaming sets) with the
ability, utilize, craft and contents entries that table declares. Data comes
from dnd5eapi's 2024 `tools` category and is redistributed under the same
CC-BY-4.0 terms as the SRD. Regenerate with
`scripts/rulesets/import_srd_tools.py`.

## Chinese content

The bundled `locales/zh-CN/` overlay carries several kinds of Chinese text in
addition to terminology:

- **Spell descriptions** (`locales/zh-CN/spell_catalogs/srd_spell_descriptions.json`):
  DiceFrame's Simplified Chinese translation and adaptation of the SRD 5.2.1
  spell description prose, distributed under CC-BY-4.0. Changes from the SRD
  text: translated into Simplified Chinese, reflowed into short paragraphs, and
  appended with the higher-level slot paragraph where the SRD has one. The
  English file at `locales/en/spell_catalogs/srd_spell_descriptions.json` is a
  verbatim composition of the catalog's English `desc` and `higher_level`
  paragraphs, carried explicitly so the English bundle overrides the default
  `zh-CN` locale rather than inheriting Chinese text.
- **Class feature summaries** (`locales/zh-CN/class_feature_catalogs/srd_class_features.json`,
  `summaries`): DiceFrame's own concise Chinese presentation summaries written
  against SRD 5.2.1 and the mechanisms this project actually implements. The
  English overlay mirrors the English `summary` rows of the class feature
  catalog.
- **Persona suggestions** (`locales/{zh-CN,en}/backgrounds/*.json`,
  `persona_suggestions`): DiceFrame original inspiration prompts for the four
  persona slots; they are not SRD prose and are surfaced with the source
  reference `original:<background_id>:suggested-characteristics`.
- **Feat summaries, subclass introductions, species trait texts and item
  descriptions** (`locales/{zh-CN,en}/feats/*.json` `summary`;
  `locales/{zh-CN,en}/subclass_catalogs/srd_subclasses.json` `summaries`;
  `locales/{zh-CN,en}/species/*.json` `labels` and `descriptions`;
  `locales/{zh-CN,en}/items/*.json` `name` and `description`): DiceFrame's own
  concise wording written from SRD 5.2.1 facts and the mechanisms this project
  actually implements. They are summaries and presentation copy, not verbatim
  SRD text; the Chinese and English overlays are written separately for each
  locale.

## Chinese terminology

Chinese names for classes, invocations, spells and other rules terms follow the
wording of 《5E不全书》 (https://github.com/DND5eChm/DND5e_chm), the community
Chinese translation compilation, so that players can match this project's
interface against a source they already read. Where the two differ, the 2024
books in that project (`玩家手册2024/`, `城主指南2024/`, `怪物图鉴2025/`) are the
reference, not its older 2014 pages.

This is a terminology alignment and nothing more. No prose from that project is
copied into this repository: every rule description under `locales/zh-CN/` is
written or translated by DiceFrame from SRD 5.2.1 and from the mechanism this
project actually implements. For scale, the whole zh-CN overlay is about 380 KB
across 345 files, and its longest single string is the roughly 1,000-character
Chinese text of the Wish spell description (the translated spell prose described
above, not text taken from that project).

《5E不全书》 distributes its compilation under GPL-3.0. Nothing here is derived
from it at the level of copyrightable expression, and no GPL-3.0 material is
redistributed with DiceFrame. Its license is therefore not reproduced in
`THIRD_PARTY_NOTICES.md`, which covers code dependencies only.

If you add or change a Chinese term, keep it a term aligned with the existing
glossary. Copying a paragraph of that project's text would change the license
position of this repository, not just its wording, and would also break the
SRD-only attribution above.
