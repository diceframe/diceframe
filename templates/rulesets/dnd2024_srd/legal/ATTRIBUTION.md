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

## Chinese terminology

Chinese names for classes, invocations, spells and other rules terms follow the
wording of 《5E不全书》 (https://github.com/DND5eChm/DND5e_chm), the community
Chinese translation compilation, so that players can match this project's
interface against a source they already read. Where the two differ, the 2024
books in that project (`玩家手册2024/`, `城主指南2024/`, `怪物图鉴2025/`) are the
reference, not its older 2014 pages.

This is a terminology alignment and nothing more. No prose from that project is
copied into this repository: every rule description under `locales/zh-CN/` is
written from SRD 5.2.1 and from the mechanism this project actually implements.
For scale, the whole zh-CN overlay is about 400 KB across 247 files and its
longest single string is one sentence of roughly seventy characters -- names and
short phrases, not paragraphs.

《5E不全书》 distributes its compilation under GPL-3.0. Nothing here is derived
from it at the level of copyrightable expression, and no GPL-3.0 material is
redistributed with DiceFrame. Its license is therefore not reproduced in
`THIRD_PARTY_NOTICES.md`, which covers code dependencies only.

If you add or change a Chinese term, keep it a term: a word or a short phrase.
Copying a paragraph of that project's text would change the license position of
this repository, not just its wording, and would also break the SRD-only
attribution above.
