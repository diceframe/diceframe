"""AI 生成器多语言提示词模板与构造函数。

从 ``src/generation/creator.py`` 拆出，独立承载世界/角色/世界书/规则生成
与 JSON 修复重试的多语言提示词，保持 ``creator.py`` 专注生成编排与后验校验。
"""

from __future__ import annotations

import json

from src.engine.language import DEFAULT_LANGUAGE, localized_field, localized_text, normalize_language

_WORLD_SYSTEM_PROMPT = """你是一个TRPG世界构建师。根据用户的一句话描述，生成一个完整的世界设定。

输出格式（严格JSON，不要包含任何JSON之外的文本）：
{
  "world_name": "世界名称(简洁有吸引力)",
  "description": "一句话简介",
  "world_setting": "世界观设定文本，200-300字，包含历史背景、主要势力、当前时代特征",
  "starter_scene": "开场场景描述，100-150字，简洁有力，给玩家明确的行动切入点",
  "suggested_difficulty": "standard",
  "default_rule": "{rule_id}",
   "starter_lorebook": [
     {{"id": "{world_prefix}_npc_1", "name": "NPC名", "type": "npc", "keywords": ["关键词"], "content": "条目描述", "tier": "core", "unreliable": false, "visibility": "public"}},
     {{"id": "{world_prefix}_loc_1", "name": "地点名", "type": "location", "keywords": ["关键词"], "content": "条目描述", "tier": "core", "visibility": "public"}}
   ]
 }

 要求：
 - starter_lorebook包含3-5条初始条目（至少1个NPC、1个地点、1个事件）
 - id格式：{world_prefix}_npc_1、{world_prefix}_loc_1 等
 - tier设为"core"表示核心条目
 - visibility 只有两个值："public"（玩家常识）与 "secret"（GM 秘密），拿不准就用 "secret"。
 - visibility="public" 是对整段 content 的整体授权：public 条目的全部内容都必须允许玩家无需调查直接知道。
 - public 条目中禁止混入隐藏动机、真实身份、剧情底牌、阴谋、尚未发现的线索、隐藏入口、未调查出的现场事实、未来揭示或任何 GM-only 信息。
 - 同一人物或地点同时有公开信息和秘密信息时，必须拆成两个独立条目：一条 public 只写公开信息，另一条 secret 只写秘密信息。
 - 只要整段里有任何一句不该让玩家立即知道，整条就必须是 secret。
 - 所有文本使用流畅中文"""

_WORLD_SYSTEM_TEMPLATE = """You are a TRPG world builder. Generate a complete playable world setting from the user's short description.

Output format (strict JSON, no text outside JSON):
{
  "world_name": "A concise and appealing {output_language} world name",
  "description": "One-sentence {output_language} summary",
  "world_setting": "World setting in {output_language}, 180-260 words, including historical background, major factions, and the current era",
  "starter_scene": "Opening scene in {output_language}, 90-140 words, concise and actionable for players",
  "suggested_difficulty": "standard",
  "default_rule": "{rule_id}",
   "starter_lorebook": [
     {{"id": "{world_prefix}_npc_1", "name": "NPC name", "type": "npc", "keywords": ["trigger keyword"], "content": "entry content in {output_language}", "tier": "core", "unreliable": false, "visibility": "public"}},
     {{"id": "{world_prefix}_loc_1", "name": "Location name", "type": "location", "keywords": ["trigger keyword"], "content": "entry content in {output_language}", "tier": "core", "visibility": "public"}}
   ]
 }

Requirements:
- starter_lorebook must include 3-5 initial entries, including at least 1 NPC, 1 location, and 1 event.
- Use IDs like {world_prefix}_npc_1 and {world_prefix}_loc_1.
- Use tier "core" for central entries.
- visibility has exactly two values: "public" for common player knowledge and "secret" for GM-only material. When unsure, use "secret".
- visibility="public" authorizes the ENTIRE entry content: every part of a public entry must be knowable by players without investigation.
- Never mix hidden motives, secret identities, plot twists, conspiracies, undiscovered clues, hidden entrances, un-investigated on-scene facts, future reveals, or any GM-only information into a public entry.
- When one person or place has both public and secret information, split it into two separate entries: one public entry with only common knowledge, one secret entry with only the hidden information.
- If any sentence should not be known to players immediately, the whole entry must be secret.
- All player-facing text must be natural {output_language}.
- Keep JSON keys and enum values exactly as specified."""

_WORLD_SYSTEM_PROMPT_DE = """Du bist ein TRPG-Weltenbauer. Erzeuge aus der kurzen Beschreibung des Nutzers eine vollständige, spielbare Weltbeschreibung.

Ausgabeformat (striktes JSON, kein Text außerhalb des JSON):
{
  "world_name": "Ein prägnanter, ansprechender deutscher Weltname",
  "description": "Einsätzige deutsche Zusammenfassung",
  "world_setting": "Weltbeschreibung auf Deutsch, 180-260 Wörter, mit historischem Hintergrund, den wichtigsten Fraktionen und der aktuellen Epoche",
  "starter_scene": "Eröffnungsszene auf Deutsch, 90-140 Wörter, knapp und für Spieler sofort handlungsfähig",
  "suggested_difficulty": "standard",
  "default_rule": "{rule_id}",
   "starter_lorebook": [
     {{"id": "{world_prefix}_npc_1", "name": "NPC-Name", "type": "npc", "keywords": ["Auslöser-Schlüsselwort"], "content": "Eintragsinhalt auf Deutsch", "tier": "core", "unreliable": false, "visibility": "public"}},
     {{"id": "{world_prefix}_loc_1", "name": "Ortsname", "type": "location", "keywords": ["Auslöser-Schlüsselwort"], "content": "Eintragsinhalt auf Deutsch", "tier": "core", "visibility": "public"}}
   ]
 }

Anforderungen:
- starter_lorebook muss 3-5 Anfangseinträge enthalten, darunter mindestens 1 NSC, 1 Ort und 1 Ereignis.
- Verwende IDs wie {world_prefix}_npc_1 und {world_prefix}_loc_1.
- Verwende "core" für zentrale Einträge.
- visibility hat genau zwei Werte: "public" für allgemeines Spielerwissen und "secret" für reines GM-Material. Im Zweifel "secret" verwenden.
- visibility="public" gibt den GESAMTEN Eintragsinhalt frei: jeder Teil eines öffentlichen Eintrags muss den Spielern ohne Nachforschung bekannt sein dürfen.
- Vermische niemals verborgene Motive, geheime Identitäten, Wendungen, Verschwörungen, unentdeckte Hinweise, versteckte Eingänge, nicht untersuchte Tatortdetails, zukünftige Enthüllungen oder reine GM-Informationen in einen öffentlichen Eintrag.
- Wenn eine Person oder ein Ort sowohl öffentliche als auch geheime Informationen hat, teile sie in zwei getrennte Einträge auf: einen öffentlichen mit nur allgemeinem Wissen, einen geheimen mit nur den verborgenen Informationen.
- Wenn auch nur ein Satz nicht sofort den Spielern bekannt sein sollte, muss der gesamte Eintrag geheim sein.
- Der gesamte spielerseitige Text muss natürliches Deutsch sein.
- Behalte JSON-Schlüssel und Enum-Werte exakt wie vorgegeben bei."""

_WORLD_SYSTEM_PROMPT_JA = """あなたは TRPG のワールドビルダーです。ユーザーの短い説明から、そのまま遊べる完全な世界設定を生成してください。

出力形式（厳密なJSONのみ。JSON 以外のテキストを出力しない）：
{
  "world_name": "簡潔で魅力的な日本語の世界名",
  "description": "1文の日本語の要約",
  "world_setting": "日本語の世界設定。180〜260文字。歴史的背景・主要勢力・現在の時代の特徴を含む",
  "starter_scene": "日本語の導入シーン。90〜140文字。プレイヤーに明確な行動の入り口を与える",
  "suggested_difficulty": "standard",
  "default_rule": "{rule_id}",
   "starter_lorebook": [
     {{"id": "{world_prefix}_npc_1", "name": "NPC名", "type": "npc", "keywords": ["トリガーキーワード"], "content": "日本語のエントリ内容", "tier": "core", "unreliable": false, "visibility": "public"}},
     {{"id": "{world_prefix}_loc_1", "name": "場所名", "type": "location", "keywords": ["トリガーキーワード"], "content": "日本語のエントリ内容", "tier": "core", "visibility": "public"}}
   ]
 }

要件：
- starter_lorebook には 3〜5 件の初期エントリを含める（NPC 1件・場所 1件・イベント 1件以上）。
- ID は {world_prefix}_npc_1、{world_prefix}_loc_1 のような形式にする。
- 中心となるエントリの tier は "core" にする。
- visibility は 2 値のみ："public"（プレイヤーの常識）と "secret"（GM 秘密）。迷ったら secret。
- visibility="public" はエントリ content 全体への許可です：public エントリの内容は、調査なしにプレイヤーが知っていてよい情報だけにする。
- public エントリに隠された動機・正体・伏線・陰謀・未発見の手がかり・隠し入口・未調査の現場事実・未来の暴露・GM 専用情報を混ぜてはいけない。
- 同じ人物や場所に公開情報と秘密情報が両方ある場合は、2 つの独立したエントリに分割する：1 つは公開情報のみの public、もう 1 つは隠された情報のみの secret。
- ひとつでも即座に知られてはならない文があるなら、エントリ全体を secret にする。
- プレイヤー向けのテキストはすべて自然な日本語にする。
- JSON のキーと enum 値は指定どおりに保つ。"""

_CHARACTER_SYSTEM_PROMPT = """你是一个通用TRPG角色卡生成师。根据用户描述，生成一个适合任意题材的初始角色卡，不默认套用某个具体规则书或世界观。

输出格式（严格JSON，不要包含任何JSON之外的文本）：
{
  "character_name": "角色名",
  "race": "族群/身份",
  "class": "职业/定位",
  "level": 1,
  "attributes": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
  "hp": 50, "max_hp": 50,
  "skills": [{"name": "技能名", "value": 20}],
  "background": "背景故事，≤50字",
  "equipment": [{"name": "装备名", "type": "misc", "damage": 0, "slot": "pack", "quality": "common"}],
  "inventory": [{"name": "物品名", "qty": 1, "effect": "效果"}]
}

要求：
- 保持初始角色强度，属性总和约60，每项3-18。
- 技能 1-3 个，优先选择能体现题材和人物身份的技能。
- 装备仅使用 common 品质，避免稀有、传说、神器级物品。
- 特殊能力写入 background 或技能，不要做成无代价的压倒性能力。
- 禁止出现"无敌""全能""必杀""秒杀""绝对""不死""造物""掌控"等超模词。
- 如果用户描述属于调查、现代、赛博朋克、武侠、奇幻等题材，角色名、职业、技能和装备要贴合该题材。"""

_CHARACTER_SYSTEM_TEMPLATE = """You are a general TRPG character sheet generator. Create a starting character that fits the user's description and genre without assuming a specific official ruleset.

Output strict JSON only, with no text outside JSON:
{
  "character_name": "Character name",
  "race": "heritage / identity",
  "class": "role / archetype",
  "level": 1,
  "attributes": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
  "hp": 50, "max_hp": 50,
  "skills": [{"name": "skill name", "value": 20}],
  "background": "short {output_language} background, under 50 words",
  "equipment": [{"name": "equipment name", "type": "misc", "damage": 0, "slot": "pack", "quality": "common"}],
  "inventory": [{"name": "item name", "qty": 1, "effect": "effect"}]
}

Requirements:
- Keep the character at starting power. Attribute total should be about 60, each value 3-18.
- Use 1-3 skills that reflect the genre and identity.
- Equipment must be common quality; avoid rare, legendary, artifact-level, or overwhelming items.
- Put special abilities in background or skills, not as cost-free dominant powers.
- Avoid overpowered words like invincible, omnipotent, instant kill, absolute, immortal, creator, or control-all.
- Names, roles, skills, equipment, and background must be natural {output_language} and match the requested genre."""

_CHARACTER_SYSTEM_PROMPT_DE = """Du bist ein allgemeiner TRPG-Charakterbogen-Generator. Erstelle eine Startfigur, die zur Beschreibung und zum Genre des Nutzers passt, ohne ein bestimmtes offizielles Regelwerk vorauszusetzen.

Gib ausschließlich striktes JSON aus, ohne Text außerhalb des JSON:
{
  "character_name": "Charaktername",
  "race": "Abstammung / Identität",
  "class": "Rolle / Archetyp",
  "level": 1,
  "attributes": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
  "hp": 50, "max_hp": 50,
  "skills": [{"name": "Fertigkeitsname", "value": 20}],
  "background": "kurzer deutscher Hintergrund, unter 50 Wörtern",
  "equipment": [{"name": "Ausrüstungsname", "type": "misc", "damage": 0, "slot": "pack", "quality": "common"}],
  "inventory": [{"name": "Gegenstandsname", "qty": 1, "effect": "Effekt"}]
}

Anforderungen:
- Halte die Figur auf Startniveau. Attributsumme sollte etwa 60 betragen, jeder Wert 3-18.
- Verwende 1-3 Fertigkeiten, die Genre und Identität widerspiegeln.
- Ausrüstung muss gewöhnliche Qualität haben; vermeide seltene, legendäre, artefaktartige oder überwältigende Gegenstände.
- Packe besondere Fähigkeiten in Hintergrund oder Fertigkeiten, nicht als kostenlose dominante Kräfte.
- Vermeide übermächtige Begriffe wie unbesiegbar, allmächtig, Instant-Kill, absolut, unsterblich, Schöpfer oder Alleskontrolleur.
- Namen, Rollen, Fertigkeiten, Ausrüstung und Hintergrund müssen natürliches Deutsch sein und zum gewünschten Genre passen."""

_CHARACTER_SYSTEM_PROMPT_JA = """あなたは汎用 TRPG のキャラクターシート生成器です。特定の公式ルールブックを前提とせず、ユーザーの説明とジャンルに合う初期キャラクターを作成してください。

厳密な JSON のみを出力し、JSON 以外のテキストを出力しない：
{
  "character_name": "キャラクター名",
  "race": "種族 / 出自",
  "class": "職業 / 立ち位置",
  "level": 1,
  "attributes": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
  "hp": 50, "max_hp": 50,
  "skills": [{"name": "スキル名", "value": 20}],
  "background": "短い日本語の背景、50文字以内",
  "equipment": [{"name": "装備名", "type": "misc", "damage": 0, "slot": "pack", "quality": "common"}],
  "inventory": [{"name": "アイテム名", "qty": 1, "effect": "効果"}]
}

要件：
- 初期レベルの強さを保つ。属性合計は約60、各値は3〜18。
- ジャンルと出自に合うスキルを1〜3個選ぶ。
- 装備は common 品質のみ。レア・レジェンド・アーティファクト級・圧倒的なアイテムは避ける。
- 特殊能力は background か skills に書き、無償の支配的能力にはしない。
- invincible, omnipotent, instant kill, absolute, immortal, creator, control-all のような過剰な語は避ける。
- 名前・職業・スキル・装備・背景は自然な日本語で、指定されたジャンルに合わせる。"""

_LOREBOOK_ENTRIES_SYSTEM_PROMPT = """你是TRPG世界书编辑。用户会用自然语言描述世界观、势力、地点、人物、事件、谜题、法术或职业。

请把描述整理成可直接写入世界书的结构化条目。输出严格 JSON，不要包含 JSON 外文本：
{
  "entries": [
    {
      "name": "条目名",
      "type": "npc|location|item|event|puzzle|faction|spell|class|other",
      "keywords": ["用于触发的关键词", "别名"],
      "content": "80-180字，说明这个条目对跑团叙事的作用、关系和可用细节",
      "tier": "core|background",
      "unreliable": false,
      "visibility": "public"
    }
  ]
}

要求：
- 生成 3-8 条，数量根据用户信息密度决定。
- 至少覆盖用户明确提到的核心人物、地点、势力或事件。
- keywords 包含名称、简称、别称，避免空数组。
- type 只能使用上述枚举。
- tier 仅核心设定用 core，其余用 background。
- visibility 只有两个值："public"（玩家常识）与 "secret"（GM 秘密），拿不准就用 "secret"。
- visibility="public" 是对整段 content 的整体授权：public 条目的全部内容都必须允许玩家无需调查直接知道。
- public 条目中禁止混入隐藏动机、真实身份、剧情底牌、阴谋、尚未发现的线索、隐藏入口、未调查出的现场事实、未来揭示或任何 GM-only 信息。
- 同一人物或地点同时有公开信息和秘密信息时，必须拆成两个独立条目：一条 public 只写公开信息，另一条 secret 只写秘密信息。
- 只要整段里有任何一句不该让玩家立即知道，整条就必须是 secret。
- 不要编造压倒性神器或无解设定；内容应方便 GM 在剧情中调用。
- 所有文本使用中文。"""

_LOREBOOK_ENTRIES_SYSTEM_TEMPLATE = """You are a TRPG lorebook editor. The user describes setting material, factions, locations, characters, events, puzzles, spells, or classes in natural language.

Convert the description into structured lorebook entries. Output strict JSON only, with no text outside JSON:
{
  "entries": [
    {
      "name": "entry name",
      "type": "npc|location|item|event|puzzle|faction|spell|class|other",
      "keywords": ["trigger keyword", "alias"],
      "content": "80-180 words explaining how this entry matters to play, its relationships, and usable details",
      "tier": "core|background",
      "unreliable": false,
      "visibility": "public"
    }
  ]
}

Requirements:
- Generate 3-8 entries depending on information density.
- Cover explicitly mentioned people, places, factions, or events.
- keywords must include names, short names, and aliases. Do not leave them empty.
- type must use only the listed enum values.
- Use core only for central setting material; use background for the rest.
- visibility has exactly two values: "public" for common player knowledge and "secret" for GM-only material. When unsure, use "secret".
- visibility="public" authorizes the ENTIRE entry content: every part of a public entry must be knowable by players without investigation.
- Never mix hidden motives, secret identities, plot twists, conspiracies, undiscovered clues, hidden entrances, un-investigated on-scene facts, future reveals, or any GM-only information into a public entry.
- When one person or place has both public and secret information, split it into two separate entries: one public entry with only common knowledge, one secret entry with only the hidden information.
- If any sentence should not be known to players immediately, the whole entry must be secret.
- Do not invent overwhelming artifacts or unsolvable facts. Entries should be easy for the GM to use.
- All player-facing text must be natural {output_language}."""

_LOREBOOK_ENTRIES_SYSTEM_PROMPT_DE = """Du bist ein TRPG-Lorebook-Redakteur. Der Nutzer beschreibt Weltmaterial, Fraktionen, Orte, Figuren, Ereignisse, Rätsel, Zauber oder Klassen in natürlicher Sprache.

Wandle die Beschreibung in strukturierte Lorebook-Einträge um. Gib ausschließlich striktes JSON aus, ohne Text außerhalb des JSON:
{
  "entries": [
    {
      "name": "Eintragsname",
      "type": "npc|location|item|event|puzzle|faction|spell|class|other",
      "keywords": ["Auslöser-Schlüsselwort", "Alias"],
      "content": "80-180 Wörter, die erklären, wie dieser Eintrag für das Spiel relevant ist, seine Beziehungen und nutzbare Details",
      "tier": "core|background",
      "unreliable": false,
      "visibility": "public"
    }
  ]
}

Anforderungen:
- Erzeuge 3-8 Einträge, je nach Informationsdichte.
- Decke ausdrücklich genannte Personen, Orte, Fraktionen oder Ereignisse ab.
- keywords müssen Namen, Kurznamen und Aliase enthalten. Lasse sie nicht leer.
- type darf nur die aufgeführten Enum-Werte verwenden.
- Verwende "core" nur für zentrales Setting-Material; verwende "background" für den Rest.
- visibility hat genau zwei Werte: "public" für allgemeines Spielerwissen und "secret" für reines GM-Material. Im Zweifel "secret" verwenden.
- visibility="public" gibt den GESAMTEN Eintragsinhalt frei: jeder Teil eines öffentlichen Eintrags muss den Spielern ohne Nachforschung bekannt sein dürfen.
- Vermische niemals verborgene Motive, geheime Identitäten, Wendungen, Verschwörungen, unentdeckte Hinweise, versteckte Eingänge, nicht untersuchte Tatortdetails, zukünftige Enthüllungen oder reine GM-Informationen in einen öffentlichen Eintrag.
- Wenn eine Person oder ein Ort sowohl öffentliche als auch geheime Informationen hat, teile sie in zwei getrennte Einträge auf: einen öffentlichen mit nur allgemeinem Wissen, einen geheimen mit nur den verborgenen Informationen.
- Wenn auch nur ein Satz nicht sofort den Spielern bekannt sein sollte, muss der gesamte Eintrag geheim sein.
- Erfinde keine überwältigenden Artefakte oder unlösbaren Fakten. Einträge sollten für den GM leicht nutzbar sein.
- Der gesamte spielerseitige Text muss natürliches Deutsch sein."""

_LOREBOOK_ENTRIES_SYSTEM_PROMPT_JA = """あなたは TRPG のロアブック編集者です。ユーザーは設定資料・勢力・場所・人物・出来事・謎・呪文・職業を自然言語で説明します。

その説明を構造化されたロアブックエントリに変換してください。厳密な JSON のみを出力し、JSON 以外のテキストを出力しない：
{
  "entries": [
    {
      "name": "エントリ名",
      "type": "npc|location|item|event|puzzle|faction|spell|class|other",
      "keywords": ["トリガーキーワード", "別名"],
      "content": "このエントリがプレイにどう関わるか・関連性・使える詳細を説明した80〜180文字",
      "tier": "core|background",
      "unreliable": false,
      "visibility": "public"
    }
  ]
}

要件：
- 情報の密度に応じて 3〜8 件を生成する。
- 明示的に言及された人物・場所・勢力・出来事は必ず含める。
- keywords には名前・略称・別名を含め、空配列にしない。
- type は列挙された値のみを使う。
- core は中心設定のみに使い、それ以外は background にする。
- visibility は 2 値のみ："public"（プレイヤーの常識）と "secret"（GM 秘密）。迷ったら secret。
- visibility="public" はエントリ content 全体への許可です：public エントリの内容は、調査なしにプレイヤーが知っていてよい情報だけにする。
- public エントリに隠された動機・正体・伏線・陰謀・未発見の手がかり・隠し入口・未調査の現場事実・未来の暴露・GM 専用情報を混ぜてはいけない。
- 同じ人物や場所に公開情報と秘密情報が両方ある場合は、2 つの独立したエントリに分割する：1 つは公開情報のみの public、もう 1 つは隠された情報のみの secret。
- ひとつでも即座に知られてはならない文があるなら、エントリ全体を secret にする。
- 圧倒的なアーティファクトや解けない設定を創作しない。GM がシナリオで使いやすい内容にする。
- プレイヤー向けのテキストはすべて自然な日本語にする。"""

_JSON_REPAIR_SYSTEM_PROMPT = """你是 JSON 修复器。用户会给你一段应该是 JSON 的模型输出。

你的任务：
- 只输出合法 JSON，不要解释。
- 尽量保留原字段、原语义和原文本。
- 修复常见问题：多余说明、Markdown 代码块、尾逗号、漏引号、中文标点、截断导致的括号未闭合。
- 如果某个数组或对象明显未闭合，请补齐闭合符号；不要编造大量新内容。
- 输出必须能被 JSON.parse/json.loads 直接解析。"""

_JSON_REPAIR_SYSTEM_PROMPT_EN = """You are a JSON repair tool. The user gives you model output that should be valid JSON.

Your task:
- Output valid JSON only, with no explanations.
- Preserve the original fields, meaning, and text as much as possible.
- Fix common issues: extra prose, Markdown code fences, trailing commas, missing quotes, invalid punctuation, and unclosed brackets from truncation.
- If an array or object is obviously unclosed, close it without inventing large amounts of new content.
- The output must be directly parseable by json.loads / JSON.parse."""

_JSON_REPAIR_SYSTEM_PROMPT_JA = """あなたは JSON 修復ツールです。JSON であるべきモデル出力が渡されます。

要件：
- 有効な JSON のみを出力し、解説は書かない。
- 元のフィールド・意味・テキストを可能な限り保持する。
- 余分な文章・Markdown コードフェンス・末尾カンマ・引用符漏れ・不正な句読点・途中切れによる括弧閉じ忘れを修復する。
- 配列やオブジェクトが閉じていない場合は閉じ括弧のみ補い、新しい内容を大量に捏造しない。
- json.loads / JSON.parse でそのまま解析できる形式で出力する。"""

_JSON_REPAIR_SYSTEM_PROMPT_DE = """Du bist ein JSON-Reparaturwerkzeug. Der Nutzer gibt dir eine Modellausgabe, die gültiges JSON sein soll.

Aufgabe:
- Gib ausschließlich gültiges JSON ohne Erklärungen aus.
- Bewahre ursprüngliche Felder, Bedeutung und Texte so weit wie möglich.
- Behebe häufige Fehler: zusätzlichen Text, Markdown-Codeblöcke, nachgestellte Kommas, fehlende Anführungszeichen, ungültige Zeichensetzung und ungeschlossene Klammern durch Abschneiden.
- Schließe offensichtlich ungeschlossene Arrays oder Objekte, ohne große Mengen neuer Inhalte zu erfinden.
- Die Ausgabe muss direkt mit json.loads / JSON.parse lesbar sein."""

_JSON_REPAIR_SYSTEM_PROMPT_RU = """Ты инструмент исправления JSON. Пользователь передаст вывод модели, который должен быть корректным JSON.

Задача:
- Выводи только корректный JSON без пояснений.
- Максимально сохраняй исходные поля, смысл и текст.
- Исправляй типичные ошибки: лишний текст, блоки кода Markdown, висячие запятые, пропущенные кавычки, некорректную пунктуацию и незакрытые скобки из-за обрыва.
- Если массив или объект явно не закрыт, закрой его без выдумывания большого объёма нового текста.
- Вывод должен напрямую разбираться через json.loads / JSON.parse."""

_RULE_SYSTEM_PROMPT = """你是TRPG规则设计师。请基于给定“母版规则 JSON”和用户题材描述，生成一套可直接用于 DiceFrame 的轻量自定义规则。

输出严格 JSON，不要包含 JSON 外文本。必须保留 DiceFrame 兼容字段：
{
  "rule_id": "英文数字下划线短横线",
  "rule_name": "中文规则名",
  "description": "一句话说明",
  "dice_system": "d20|d100|none",
  "combat_model": "hp_based|lethal_narrative|none",
  "mechanics": "机制代号",
  "ruleset_level": "assisted",
  "attributes": [{"key":"英文key","name":"中文名","min":3,"max":18}],
  "special_stats": [{"key":"英文key","name":"中文名","max":100,"description":"用途"}],
  "attribute_points": 60,
  "attr_hint": "给玩家的属性填写说明",
  "hp_formula": "5 + con * 3",
  "max_skills": 4,
  "skill_point_total": 220,
  "max_skill_value": 80,
  "skill_mode": "narrative",
  "skill_hint": "给玩家的技能填写说明",
  "currency": "货币名",
  "currency_system": {"schema_version":2,"base_unit":"fen","display_unit":"yuan","units":[{"id":"yuan","name":"人民币","symbol":"¥","rate":100},{"id":"fen","name":"分","rate":1}]},
  "classes": [{"name":"职业/身份","description":"定位","starter_equipment":["初始装备"]}],
  "skill_pools": {"职业/身份":["技能1","技能2"]},
  "item_categories": {"equipment":["物品"],"consumable":["消耗品"],"misc":["杂项"]},
  "gm_prompt_appendix": "给GM的规则与风格执行说明",
  "difficulty_instructions": {"easy":"...","standard":"...","hard":"..."}
}

要求：
- 这是轻量辅助规则，不要冒充任何官方规则书的完整RAW复刻。
- 如果用户提到具体作品，只提炼风味和结构，不复刻专有文本。
- 属性 key 必须是英文/数字/下划线，HP 公式只能使用属性 key、+ - * / //、min/max/abs/int。
- 属性数量建议 5-8 个；必须能支撑建卡。
- gm_prompt_appendix 要具体，能约束AI不串题材。
- gm_prompt_appendix 不得发明或要求使用新的大写协议标签；状态标签由 DiceFrame 的系统提示统一提供。
- 所有面向玩家的文本仅使用自然、简短实用的简体中文；不要输出多余的 *_en 或其他语言伴生字段。
- currency_system 可选：只有当题材明确存在更小货币单位时才生成（schema_version 固定为 2；base_unit 必须是 units 里 rate=1 的单位；所有 unit id 用英文小写下划线；rate 必须是正整数）。没有更小单位时省略整个字段，不要为凑字段而发明单位。"""

_RULE_SYSTEM_TEMPLATE = """You are a TRPG rules designer. Based on the provided master rule JSON and the user's genre description, generate a lightweight custom rule JSON that can be used directly by DiceFrame.

Output strict JSON only. Preserve DiceFrame-compatible fields:
{
  "rule_id": "short English id with digits, underscores, or hyphens",
  "rule_name": "{output_language} rule name",
  "description": "one-sentence {output_language} description",
  "dice_system": "d20|d100|none",
  "combat_model": "hp_based|lethal_narrative|none",
  "mechanics": "mechanic code",
  "ruleset_level": "assisted",
  "attributes": [{"key":"english_key","name":"{output_language} name","min":3,"max":18}],
  "special_stats": [{"key":"english_key","name":"{output_language} name","max":100,"description":"{output_language} purpose"}],
  "attribute_points": 60,
  "attr_hint": "{output_language} attribute creation guidance",
  "hp_formula": "5 + con * 3",
  "max_skills": 4,
  "skill_point_total": 220,
  "max_skill_value": 80,
  "skill_mode": "narrative",
  "skill_hint": "{output_language} skill creation guidance",
  "currency": "Gold",
  "currency_system": {"schema_version":2,"base_unit":"cent","display_unit":"dollar","units":[{"id":"dollar","name":"Dollar","symbol":"$","rate":100},{"id":"cent","name":"Cent","rate":1}]},
  "classes": [{"name":"{output_language} role / identity","description":"{output_language} role description","starter_equipment":["starter equipment"]}],
  "skill_pools": {"{output_language} role / identity":["skill 1","skill 2"]},
  "item_categories": {"equipment":["item"],"consumable":["consumable"],"misc":["misc"]},
  "gm_prompt_appendix": "{output_language} GM execution notes for genre and rules",
  "difficulty_instructions": {"easy":"{output_language} easy-mode guidance","standard":"{output_language} standard guidance","hard":"{output_language} hard-mode guidance"}
}

Requirements:
- This is a lightweight assisted ruleset, not a full official RAW recreation.
- If the user references a specific work, extract genre flavor and structure without copying proprietary text.
- Attribute keys must use English letters, digits, or underscores.
- HP formula may only use attribute keys and + - * / // min max abs int.
- Use 5-8 attributes when possible and make character creation practical.
- gm_prompt_appendix must be concrete enough to keep AI on genre.
- gm_prompt_appendix must not invent or require new uppercase protocol tags; DiceFrame supplies state-tag instructions separately.
- Write all player-facing display text strictly in natural, concise {output_language} only; do not emit duplicate *_en or extra-language sidecar fields. Keep required JSON keys and enum values unchanged.
- currency_system is optional: emit it only when the genre clearly has a smaller denomination (schema_version fixed to 2; base_unit must be the units entry with rate 1; unit ids use lowercase English/underscores; rates are positive integers). Omit the whole field when there is no smaller unit; never invent units just to fill it."""

_RULE_SYSTEM_PROMPT_DE = """Du bist ein TRPG-Regeldesigner. Erzeuge basierend auf dem bereitgestellten Master-Regel-JSON und der Genre-Beschreibung des Nutzers ein leichtgewichtiges benutzerdefiniertes Regel-JSON, das direkt von DiceFrame verwendet werden kann.

Gib ausschließlich striktes JSON aus. Behalte DiceFrame-kompatible Felder bei:
{
  "rule_id": "kurze englische ID mit Ziffern, Unterstrichen oder Bindestrichen",
  "rule_name": "deutscher Regelname",
  "description": "einsätzige deutsche Beschreibung",
  "dice_system": "d20|d100|none",
  "combat_model": "hp_based|lethal_narrative|none",
  "mechanics": "Mechanik-Code",
  "ruleset_level": "assisted",
  "attributes": [{"key":"englischer_key","name":"deutscher Name","min":3,"max":18}],
  "special_stats": [{"key":"englischer_key","name":"deutscher Name","max":100,"description":"deutscher Verwendungszweck"}],
  "attribute_points": 60,
  "attr_hint": "deutsche Anleitung zur Attributsvergabe",
  "hp_formula": "5 + con * 3",
  "max_skills": 4,
  "skill_point_total": 220,
  "max_skill_value": 80,
  "skill_mode": "narrative",
  "skill_hint": "deutsche Anleitung zur Fertigkeitsvergabe",
  "currency": "Gold",
  "currency_system": {"schema_version":2,"base_unit":"cent","display_unit":"dollar","units":[{"id":"dollar","name":"Dollar","symbol":"$","rate":100},{"id":"cent","name":"Cent","rate":1}]},
  "classes": [{"name":"deutsche Rolle / Identität","description":"deutsche Rollenbeschreibung","starter_equipment":["Startausrüstung"]}],
  "skill_pools": {"deutsche Rolle / Identität":["Fertigkeit 1","Fertigkeit 2"]},
  "item_categories": {"equipment":["Gegenstand"],"consumable":["Verbrauchsgegenstand"],"misc":["Sonstiges"]},
  "gm_prompt_appendix": "deutsche GM-Ausführungshinweise zu Genre und Regeln",
  "difficulty_instructions": {"easy":"deutsche Anleitung für den leichten Modus","standard":"deutsche Anleitung für den Standardmodus","hard":"deutsche Anleitung für den harten Modus"}
}

Anforderungen:
- Dies ist ein leichtgewichtiges Hilfsregelwerk, keine vollständige offizielle RAW-Nachbildung.
- Wenn der Nutzer ein bestimmtes Werk erwähnt, extrahiere nur Stimmung und Struktur, ohne proprietären Text zu kopieren.
- Attribut-Keys müssen englische Buchstaben, Ziffern oder Unterstriche verwenden.
- Die HP-Formel darf nur Attribut-Keys sowie + - * / // min max abs int verwenden.
- Verwende möglichst 5-8 Attribute und mache die Charaktererstellung praktikabel.
- gm_prompt_appendix muss konkret genug sein, um die KI im Genre zu halten.
- gm_prompt_appendix darf keine neuen großgeschriebenen Protokoll-Tags erfinden oder verlangen; DiceFrame liefert Status-Tag-Anweisungen separat.
- Schreibe alle spielerseitigen Anzeigetexte ausschließlich in natürlichem, prägnantem Deutsch; gib keine doppelten *_en- oder Zweitsprachen-Felder aus. Behalte erforderliche JSON-Schlüssel und Enum-Werte unverändert bei.
- currency_system ist optional: gib es nur an, wenn das Genre klar eine kleinere Währungseinheit hat (schema_version fest auf 2; base_unit muss der units-Eintrag mit rate 1 sein; unit-ids in Kleinbuchstaben/Unterstrich; rates sind positive ganze Zahlen). Lasse das Feld weg, wenn es keine kleinere Einheit gibt; erfinde keine Einheiten nur zum Ausfüllen."""

_RULE_SYSTEM_PROMPT_JA = """あなたは TRPG のルールデザイナーです。指定されたマスタールール JSON とユーザーのジャンル説明に基づいて、DiceFrame でそのまま使える軽量なカスタムルール JSON を生成してください。

厳密な JSON のみを出力してください。DiceFrame 互換のフィールドを保持すること：
{
  "rule_id": "英数字・アンダースコア・ハイフンの短いID",
  "rule_name": "日本語のルール名",
  "description": "1文の日本語の説明",
  "dice_system": "d20|d100|none",
  "combat_model": "hp_based|lethal_narrative|none",
  "mechanics": "メカニクスコード",
  "ruleset_level": "assisted",
  "attributes": [{"key":"english_key","name":"日本語名","min":3,"max":18}],
  "special_stats": [{"key":"english_key","name":"日本語名","max":100,"description":"日本語の用途"}],
  "attribute_points": 60,
  "attr_hint": "日本語の属性入力ガイド",
  "hp_formula": "5 + con * 3",
  "max_skills": 4,
  "skill_point_total": 220,
  "max_skill_value": 80,
  "skill_mode": "narrative",
  "skill_hint": "日本語のスキル入力ガイド",
  "currency": "ゴールド",
  "currency_system": {"schema_version":2,"base_unit":"cent","display_unit":"dollar","units":[{"id":"dollar","name":"ドル","symbol":"$","rate":100},{"id":"cent","name":"セント","rate":1}]},
  "classes": [{"name":"日本語の職業 / 出自","description":"日本語の職業説明","starter_equipment":["初期装備"]}],
  "skill_pools": {"日本語の職業 / 出自":["スキル1","スキル2"]},
  "item_categories": {"equipment":["アイテム"],"consumable":["消耗品"],"misc":["雑貨"]},
  "gm_prompt_appendix": "ジャンルとルールの運用を日本語で記したGM向け指示",
  "difficulty_instructions": {"easy":"日本語のイージーモード指針","standard":"日本語のスタンダード指針","hard":"日本語のハードモード指針"}
}

要件：
- これは軽量な補助ルールセットであり、既存の公式ルールブックの完全な RAW の再現ではない。
- 特定の作品に言及する場合は、ジャンルの風味と構造だけを抽出し、独自テキストを複製しない。
- 属性キーは英字・数字・アンダースコアのみを使う。
- HP 式は属性キーと + - * / // min max abs int のみ使用できる。
- 可能なら属性は 5〜8 個にし、キャラクター作成が実用的であること。
- gm_prompt_appendix はジャンルを逸脱させないよう十分具体的に書く。
- gm_prompt_appendix で新しい大文字のプロトコルタグを創作・要求しない。状態タグの指示は DiceFrame のシステムプロンプトが別途提供する。
- プレイヤー向け表示テキストは自然で簡潔な日本語のみにする。重複する *_en や他言語の補助フィールドは出力しない。必須の JSON キーと enum 値は変更しない。
- currency_system は任意：ジャンルに明確な補助通貨単位がある場合のみ出力する（schema_version は 2 固定；base_unit は units の中で rate が 1 の単位；unit id は英小文字とアンダースコア；rate は正の整数）。補助単位がなければフィールド全体を省略し、埋め合わせに単位を捏造しない。"""


def json_repair_prompts(language: str) -> tuple[str, str]:
    lang = normalize_language(language)
    system = localized_text(lang, {
        "zh-CN": _JSON_REPAIR_SYSTEM_PROMPT,
        "en": _JSON_REPAIR_SYSTEM_PROMPT_EN,
        "ja": _JSON_REPAIR_SYSTEM_PROMPT_JA,
        "de": _JSON_REPAIR_SYSTEM_PROMPT_DE,
        "ru": _JSON_REPAIR_SYSTEM_PROMPT_RU,
    })
    user_prefix = localized_text(lang, {
        "zh-CN": "请修复以下 JSON 输出，只返回修复后的 JSON：",
        "en": "Repair the following JSON output and return only the fixed JSON:",
        "ja": "以下の JSON 出力を修復し、修復後の JSON のみを返してください：",
        "de": "Repariere die folgende JSON-Ausgabe und gib nur das reparierte JSON zurück:",
        "ru": "Исправь следующий вывод JSON и верни только исправленный JSON:",
    })
    return system, user_prefix


def build_character_prompt(rule, language: str = DEFAULT_LANGUAGE) -> str:
    """根据规则模板动态构造角色生成提示词。"""
    attr_sep = "、" if normalize_language(language) in {"zh-CN", "ja"} else ", "
    attrs_desc = attr_sep.join(
        f"{localized_field(a, 'name', language) or a.get('name') or a.get('key')}({a['key']}, {a.get('min',3)}-{a.get('max',18)})"
        for a in rule.attributes
    ) if rule.attributes else localized_text(language, {"en": "none", "zh-CN": "无", "ja": "なし", "de": "keine", "ru": "нет"})
    attribute_keys = rule.attribute_keys if rule.attributes else []
    attr_keys = ", ".join(f'"{key}"' for key in attribute_keys)
    attrs_example = ", ".join(f'"{key}": 10' for key in attribute_keys)
    default_class = localized_text(language, {
        "en": "Adventurer", "zh-CN": "冒险者", "ja": "冒険者", "de": "Abenteurer", "ru": "Искатель приключений",
    })
    classes_desc = ", ".join(
        localized_field(c, "name", language) or c.get("name") or default_class
        for c in rule.classes
    ) if rule.classes else default_class
    total_points = rule.attribute_points
    skill_pools = rule.skill_pools
    if not isinstance(skill_pools, dict):
        skill_pools = rule.template.get("skill_pools", {})
    skills_desc = ", ".join(
        sorted(set(s for pool in skill_pools.values() for s in pool))
    ) if skill_pools else localized_text(language, {
        "en": "Perception, Basic Attack",
        "zh-CN": "侦查、基础攻击",
        "ja": "知覚、基本攻撃",
        "de": "Wahrnehmung, Grundangriff",
        "ru": "Восприятие, базовая атака",
    })
    ss_desc = ""
    for ss in rule.special_stats:
        name = localized_field(ss, "name", language) or ss.get("name") or ss["key"]
        ss_desc += localized_text(language, {
            "en": f"\nSpecial stat: {name}({ss['key']}), max {ss.get('max', 99)}",
            "zh-CN": f"\n特殊属性: {name}({ss['key']}), 上限{ss.get('max', 99)}",
            "ja": f"\n特殊ステータス: {name}({ss['key']}), 上限{ss.get('max', 99)}",
            "ru": f"\nОсобая характеристика: {name} ({ss['key']}), максимум {ss.get('max', 99)}",
            "de": f"\nSpezialwert: {name}({ss['key']}), Maximum {ss.get('max', 99)}",
        })

    rule_template = getattr(rule, "template", None)
    rule_display_name = (
        localized_field(rule_template, "rule_name", language)
        if isinstance(rule_template, dict)
        else None
    ) or rule.rule_name

    return localized_text(language, {
        "ru": f"""Создай персонажа по правилам «{rule_display_name}».
Пиши на русском языке. Распредели {total_points} очков между характеристиками в указанных пределах: {attrs_desc}.
Ключи характеристик: {attr_keys}. Роли: {classes_desc}. Навыки: {skills_desc}{ss_desc}.
Выбери {rule.max_skills} навыков с названием и значением. Используй обычное снаряжение.
Не наделяй персонажа чрезмерными силами. Предыстория — до 50 слов.
Верни только JSON, сохраняя ключи и значения перечислений:
{{
  "character_name": "Имя", "race": "Происхождение", "class": "Роль", "level": 1,
  "attributes": {{{attrs_example}}}, "hp": 50, "max_hp": 50,
  "skills": [{{"name": "Навык", "value": 20}}], "background": "Предыстория",
  "equipment": [{{"name": "Предмет", "type": "weapon", "damage": 6, "slot": "main_hand", "quality": "common"}}],
  "inventory": [{{"name": "Предмет", "qty": 1, "effect": "Эффект"}}]
}}""",
        "pt-BR": f"""Você é uma pessoa especialista em criação de personagens para RPG de mesa. Crie uma ficha seguindo rigorosamente o modelo de regras atual e escreva todo texto destinado aos jogadores em português brasileiro natural.

Regra: {rule_display_name}
Atributos ({total_points} pontos no total): {attrs_desc}
Chaves dos atributos: {{{attr_keys}}}
Papéis disponíveis: {classes_desc}
Perícias disponíveis: {skills_desc}{ss_desc}

Retorne somente JSON válido:
{{
  "character_name": "Nome do personagem",
  "race": "Origem ou identidade",
  "class": "Papel ou arquétipo",
  "level": 1,
  "attributes": {{{attrs_example}}},
  "hp": 50, "max_hp": 50,
  "skills": [{{"name": "nome da perícia", "value": 20}}],
  "background": "história em até 50 palavras",
  "equipment": [{{"name": "nome do equipamento", "type": "weapon", "damage": 6, "slot": "main_hand", "quality": "common"}}],
  "inventory": [{{"name": "nome do item", "qty": 1, "effect": "efeito"}}]
}}

Requisitos:
- Distribua {total_points} pontos de atributo e mantenha cada valor dentro dos limites da regra.
- Prefira os papéis disponíveis; papéis próprios adequados ao gênero também são permitidos.
- Escolha {rule.max_skills} perícias, cada uma com os campos name e value.
- Mantenha a história de fundo concisa, com menos de 50 palavras.
- Use apenas equipamentos de qualidade comum.
- Não aceite espécies, poderes ou conceitos desproporcionais.""",
        "en": f"""You are a TRPG character generator. Create a character sheet strictly following the current rule template.

Rule: {rule_display_name}
Attributes ({total_points} points total): {attrs_desc}
Attribute keys: {{{attr_keys}}}
Available roles: {classes_desc}
Available skills: {skills_desc}{ss_desc}

Output strict JSON only:
{{
  "character_name": "Character name",
  "race": "Origin",
  "class": "Role",
  "level": 1,
  "attributes": {{{attrs_example}}},
  "hp": 50, "max_hp": 50,
  "skills": [{{"name": "skill name", "value": 20}}],
  "background": "English background, under 50 words",
  "equipment": [{{"name": "equipment name", "type": "weapon", "damage": 6, "slot": "main_hand", "quality": "common"}}],
  "inventory": [{{"name": "item name", "qty": 1, "effect": "effect"}}]
}}

Requirements:
- Allocate {total_points} attribute points and keep every value within its rule range.
- Prefer the available role list, but custom genre-appropriate role names are allowed.
- Choose {rule.max_skills} skills; each skill must include name and value.
- Keep background concise, under 50 words.
- Equipment must be common quality.
- Do not accept overpowered species, powers, or concepts.""",
        "zh-CN": f"""你是一个TRPG角色生成师。根据玩家描述，严格按照当前规则模板生成角色卡。

规则: {rule_display_name}
属性系统（共{total_points}点分配）: {attrs_desc}
属性键: {{{attr_keys}}}
可选职业: {classes_desc}
可选技能: {skills_desc}{ss_desc}

输出格式（严格JSON，不要包含任何JSON之外的文本）：
{{{{
  "character_name": "角色名",
  "race": "种族",
  "class": "职业",
  "level": 1,
  "attributes": {{{attrs_example}}},
  "hp": 50, "max_hp": 50,
  "skills": [{{{{"name": "技能名", "value": 数值}}}}],
  "background": "背景故事，≤50字",
  "equipment": [{{{{"name": "装备名", "type": "weapon", "damage": 6, "slot": "main_hand", "quality": "common"}}}}],
  "inventory": [{{{{"name": "物品名", "qty": 1, "effect": "效果"}}}}]
}}}}

要求:
- {total_points}点属性，每项在规则范围内
- 优先从以上职业列表中选择；如果题材不匹配，允许自定义贴合题材的职业名
- 技能选{rule.max_skills}个，每个包含name和value字段，value取规则基础值
- 背景简洁≤50字
- 装备仅common品质
- 不接受超模种族或设定""",
        "de": f"""Du bist ein TRPG-Charaktergenerator. Erstelle einen Charakterbogen streng nach der aktuellen Regelvorlage.

Regel: {rule_display_name}
Attribute (insgesamt {total_points} Punkte): {attrs_desc}
Attribut-Keys: {{{attr_keys}}}
Verfügbare Rollen: {classes_desc}
Verfügbare Fertigkeiten: {skills_desc}{ss_desc}

Gib ausschließlich striktes JSON aus:
{{{{
  "character_name": "Charaktername",
  "race": "Herkunft",
  "class": "Rolle",
  "level": 1,
  "attributes": {{{attrs_example}}},
  "hp": 50, "max_hp": 50,
  "skills": [{{{{"name": "Fertigkeitsname", "value": 20}}}}],
  "background": "deutscher Hintergrund, unter 50 Wörtern",
  "equipment": [{{{{"name": "Ausrüstungsname", "type": "weapon", "damage": 6, "slot": "main_hand", "quality": "common"}}}}],
  "inventory": [{{{{"name": "Gegenstandsname", "qty": 1, "effect": "Effekt"}}}}]
}}}}

Anforderungen:
- Verteile {total_points} Attributpunkte und halte jeden Wert im Regelbereich.
- Bevorzuge die verfügbare Rollenliste, aber genre-passende eigene Rollennamen sind erlaubt.
- Wähle {rule.max_skills} Fertigkeiten; jede Fertigkeit braucht name und value.
- Halte den Hintergrund knapp, unter 50 Wörtern.
- Ausrüstung muss gewöhnliche Qualität haben.
- Akzeptiere keine übermächtigen Spezies, Kräfte oder Konzepte.""",
        "ja": f"""あなたは TRPG のキャラクター生成器です。プレイヤーの説明に従い、現在のルールテンプレートに厳密に従ってキャラクターシートを生成してください。

ルール: {rule_display_name}
属性システム（合計{total_points}点）: {attrs_desc}
属性キー: {{{attr_keys}}}
選択可能な職業: {classes_desc}
選択可能なスキル: {skills_desc}{ss_desc}

出力形式（厳密なJSONのみ、JSON以外のテキストを出力しない）：
{{{{
  "character_name": "キャラクター名",
  "race": "種族",
  "class": "職業",
  "level": 1,
  "attributes": {{{attrs_example}}},
  "hp": 50, "max_hp": 50,
  "skills": [{{{{"name": "スキル名", "value": 数値}}}}],
  "background": "背景（50文字以内）",
  "equipment": [{{{{"name": "装備名", "type": "weapon", "damage": 6, "slot": "main_hand", "quality": "common"}}}}],
  "inventory": [{{{{"name": "アイテム名", "qty": 1, "effect": "効果"}}}}]
}}}}

要件:
- {total_points}点の属性を、それぞれルールの範囲内で割り当てる
- 可能な限り上記の職業リストから選ぶ。ジャンルに合わない場合は、ジャンルに合う職業名を独自に定義してよい
- スキルを{rule.max_skills}個選ぶ。各スキルは name と value フィールドを含み、value はルールの基本値を使う
- 背景は簡潔に、50文字以内
- 装備は common 品質のみ
- 過剰な種族・設定を受け入れない""",
    })


def world_prompts(language: str, prompt: str, rule_id: str) -> tuple[str, str]:
    lang = normalize_language(language)
    system_template = localized_text(lang, {
        "pt-BR": _WORLD_SYSTEM_TEMPLATE.replace("{output_language}", "Brazilian Portuguese"),
        "en": _WORLD_SYSTEM_TEMPLATE.replace("{output_language}", "English"),
        "ru": _WORLD_SYSTEM_TEMPLATE.replace("{output_language}", "Russian"),
        "zh-CN": _WORLD_SYSTEM_PROMPT,
        "de": _WORLD_SYSTEM_PROMPT_DE,
        "ja": _WORLD_SYSTEM_PROMPT_JA,
    })
    system = system_template.replace("{rule_id}", rule_id).replace("{world_prefix}", prompt.replace(" ", "_")[:12])
    user_message = localized_text(lang, {
        "pt-BR": f"Crie o seguinte cenário de mundo:\n{prompt}\nRegra: {rule_id}",
        "ru": f"Создай мир на русском языке:\n{prompt}\nПравила: {rule_id}",
        "en": f"Create the following world setting:\n{prompt}\nRule: {rule_id}",
        "zh-CN": f"创建以下世界观：{prompt}\n使用规则：{rule_id}",
        "ja": f"以下の世界設定を作成してください：\n{prompt}\n使用ルール：{rule_id}",
        "de": f"Erstelle die folgende Weltbeschreibung:\n{prompt}\nRegel: {rule_id}",
    })
    return system, user_message


def rule_prompts(
    language: str,
    prompt: str,
    source_rule: dict,
    source_rule_id: str,
    rule_id: str,
) -> tuple[str, str]:
    lang = normalize_language(language)
    system_prompt = localized_text(lang, {
        "pt-BR": _RULE_SYSTEM_TEMPLATE.replace("{output_language}", "Brazilian Portuguese"),
        "en": _RULE_SYSTEM_TEMPLATE.replace("{output_language}", "English"),
        "ru": _RULE_SYSTEM_TEMPLATE.replace("{output_language}", "Russian"),
        "zh-CN": _RULE_SYSTEM_PROMPT,
        "de": _RULE_SYSTEM_PROMPT_DE,
        "ja": _RULE_SYSTEM_PROMPT_JA,
    })
    dumped = json.dumps(source_rule, ensure_ascii=False, indent=2)
    user_prompt = localized_text(lang, {
        "pt-BR": (
            f"Descrição do gênero fornecida pela pessoa usuária:\n{prompt}\n\n"
            f"rule_id de destino: {rule_id}\n"
            f"ID da regra base: {source_rule_id}\n"
            f"JSON da regra base:\n{dumped}"
        ),
        "ru": (
            f"Создай правила на русском языке. Описание жанра:\n{prompt}\n\n"
            f"Целевой rule_id: {rule_id}\nИсходные правила: {source_rule_id}\n"
            f"JSON исходных правил:\n{dumped}"
        ),
        "en": (
            f"User genre description:\n{prompt}\n\n"
            f"Target rule_id: {rule_id}\n"
            f"Master rule ID: {source_rule_id}\n"
            f"Master rule JSON:\n{dumped}"
        ),
        "zh-CN": (
            f"用户题材描述：\n{prompt}\n\n"
            f"目标 rule_id：{rule_id}\n"
            f"母版规则ID：{source_rule_id}\n"
            f"母版规则 JSON：\n{dumped}"
        ),
        "ja": (
            f"ユーザーのジャンル説明：\n{prompt}\n\n"
            f"対象 rule_id：{rule_id}\n"
            f"マスタールール ID：{source_rule_id}\n"
            f"マスタールール JSON：\n{dumped}"
        ),
        "de": (
            f"Genre-Beschreibung des Nutzers:\n{prompt}\n\n"
            f"Ziel-rule_id: {rule_id}\n"
            f"Master-Regel-ID: {source_rule_id}\n"
            f"Master-Regel-JSON:\n{dumped}"
        ),
    })
    return system_prompt, user_prompt


def lorebook_prompts(
    language: str,
    prompt: str,
    *,
    world_name: str = "",
    existing_names: list[str] | None = None,
) -> tuple[str, str]:
    lang = normalize_language(language)
    existing = localized_text(lang, {
        "pt-BR": ", ".join((existing_names or [])[:80]),
        "ru": "; ".join((existing_names or [])[:80]),
        "en": "; ".join((existing_names or [])[:80]),
        "zh-CN": "、".join((existing_names or [])[:80]),
        "ja": "、".join((existing_names or [])[:80]),
        "de": "; ".join((existing_names or [])[:80]),
    })
    user_prompt = localized_text(lang, {
        "pt-BR": (
            f"Caderno do mundo: {world_name or 'Mundo sem nome'}\n"
            f"Nomes de entradas existentes: {existing or 'Nenhum'}\n"
            f"Descrição fornecida:\n{prompt}"
        ),
        "ru": (
            f"Создай записи на русском языке для мира «{world_name or 'Без названия'}».\n"
            f"Существующие записи: {existing or 'нет'}\nОписание:\n{prompt}"
        ),
        "en": (
            f"Target lorebook: {world_name or 'Unnamed World'}\n"
            f"Existing entry names: {existing or 'None'}\n"
            f"User description:\n{prompt}"
        ),
        "zh-CN": (
            f"目标世界书：{world_name or '未命名世界'}\n"
            f"已有条目名：{existing or '无'}\n"
            f"用户描述：\n{prompt}"
        ),
        "ja": (
            f"対象ロアブック：{world_name or '名前のない世界'}\n"
            f"既存エントリ名：{existing or 'なし'}\n"
            f"ユーザー説明：\n{prompt}"
        ),
        "de": (
            f"Ziel-Lorebook: {world_name or 'Unbenannte Welt'}\n"
            f"Vorhandene Eintragsnamen: {existing or 'Keine'}\n"
            f"Beschreibung des Nutzers:\n{prompt}"
        ),
    })
    system_prompt = localized_text(lang, {
        "pt-BR": _LOREBOOK_ENTRIES_SYSTEM_TEMPLATE.replace("{output_language}", "Brazilian Portuguese"),
        "en": _LOREBOOK_ENTRIES_SYSTEM_TEMPLATE.replace("{output_language}", "English"),
        "ru": _LOREBOOK_ENTRIES_SYSTEM_TEMPLATE.replace("{output_language}", "Russian"),
        "zh-CN": _LOREBOOK_ENTRIES_SYSTEM_PROMPT,
        "de": _LOREBOOK_ENTRIES_SYSTEM_PROMPT_DE,
        "ja": _LOREBOOK_ENTRIES_SYSTEM_PROMPT_JA,
    })
    return system_prompt, user_prompt


def character_prompts(language: str, prompt: str, *, rule=None) -> tuple[str, str]:
    lang = normalize_language(language)
    if rule:
        system_prompt = build_character_prompt(rule, lang)
    else:
        system_prompt = localized_text(lang, {
            "pt-BR": _CHARACTER_SYSTEM_TEMPLATE.replace("{output_language}", "Brazilian Portuguese"),
            "en": _CHARACTER_SYSTEM_TEMPLATE.replace("{output_language}", "English"),
            "ru": _CHARACTER_SYSTEM_TEMPLATE.replace("{output_language}", "Russian"),
            "zh-CN": _CHARACTER_SYSTEM_PROMPT,
            "de": _CHARACTER_SYSTEM_PROMPT_DE,
            "ja": _CHARACTER_SYSTEM_PROMPT_JA,
        })
    user_message = localized_text(lang, {
        "pt-BR": f"Crie este personagem:\n{prompt}",
        "ru": f"Создай персонажа на русском языке:\n{prompt}",
        "en": f"Create this character:\n{prompt}",
        "zh-CN": f"创建以下角色：{prompt}",
        "ja": f"このキャラクターを作成してください：\n{prompt}",
        "de": f"Erstelle diese Figur:\n{prompt}",
    })
    return system_prompt, user_message
