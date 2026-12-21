"""Unit tests for the independent DiceFrame Worlds (/town) engine and DF bridges."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from src.town.bridges import (
    instantiate_npc_from_df_card,
    list_df_character_cards,
    list_df_lorebooks,
    retrieve_lore_snippets,
)
from src.town.kernel import apply_command
from src.town.service import TownService
from src.town.themes import list_themes


def test_themes_include_fantasy_and_wuxia() -> None:
    themes = list_themes()
    ids = {t["id"] for t in themes}
    assert ids == {"qingyun", "mistbrook", "snow_village", "tropical_island"}
    assert themes[0]["id"] == "qingyun"


def test_sqlite_wal_persistence_and_theme_isolation(tmp_path: Path) -> None:
    svc = TownService(tmp_path, config_state={})
    saves = svc.list_saves()
    assert len(saves) == 2
    assert {s["themeId"] for s in saves} == {"qingyun", "mistbrook"}

    wuxia = svc.create_town(name="Qingyun Test", seed="QY-100", biome="forest", theme_id="qingyun")
    assert wuxia["themeId"] == "qingyun"
    assert wuxia["themeLabels"]["landmarks"]["tavern"] != ""
    assert (tmp_path / "towns" / wuxia["id"] / "town.db").is_file()

    reloaded = svc.get_town(wuxia["id"])
    assert reloaded is not None
    assert reloaded["seed"] == "QY-100"
    assert reloaded["name"] == "Qingyun Test"


@pytest.mark.asyncio
async def test_onboarding_quests_food_diversity_caravan_and_bridge_project(tmp_path: Path) -> None:
    svc = TownService(tmp_path, config_state={})
    town = svc.create_town(name="LoopCheck", seed="LOOP-42", biome="valley", theme_id="mistbrook")
    tid = town["id"]

    # 1. Harvest 2 mature starter wheat plots -> completes quest 1 and auto-awards +60G
    start_gold = town["gold"]
    r1 = await svc.execute_command(tid, {"type": "interact_tile", "tx": 4, "ty": 14, "tool": "harvest"})
    assert r1["ok"] and r1["code"] == "harvested"
    r2 = await svc.execute_command(tid, {"type": "interact_tile", "tx": 5, "ty": 14, "tool": "harvest"})
    assert r2["ok"]
    assert len(r2["questsCompleted"]) == 1
    assert r2["state"]["gold"] == start_gold + 60

    # 2. Food diversity diminishing returns (WhaleTown rule)
    t_now = svc.get_town(tid)
    assert t_now is not None
    t_now["stamina"] = 20
    svc.storage.save_town(t_now)
    eat1 = await svc.execute_command(tid, {"type": "eat", "itemId": "berry"})
    eat2 = await svc.execute_command(tid, {"type": "eat", "itemId": "berry"})
    assert eat1["ok"] and eat1["params"]["diminished"] is False
    assert eat2["ok"] and eat2["params"]["diminished"] is True
    assert eat2["params"]["amount"] < eat1["params"]["amount"]

    # 3. Bridge restoration & custom monument naming
    for _ in range(3):
        res = await svc.execute_command(
            tid,
            {"type": "project_contribute", "wood": 4, "gold": 40, "customName": "Starlight Bridge"},
        )
        assert res["ok"]
    after_proj = svc.get_town(tid)
    assert after_proj is not None
    assert after_proj["project"]["completed"] is True
    assert after_proj["project"]["customName"] == "Starlight Bridge"

    # 4. Craft ale, advance to Day 3 caravan arrival, and place competitive sealed reverse bid
    await svc.execute_command(tid, {"type": "craft"})
    await svc.execute_command(tid, {"type": "sleep"})
    day3 = await svc.execute_command(tid, {"type": "sleep"})
    assert day3["state"]["day"] == 3
    assert day3["state"]["caravan"]["active"] is True

    bid_res = await svc.execute_command(tid, {"type": "caravan_bid", "unitPrice": 60})
    assert bid_res["ok"]
    assert bid_res["code"] in {"caravan_won", "caravan_lost"}

    # 5. 30-day invariant simulation (no negative gold/stamina/inventory)
    await svc.execute_command(
        tid,
        {"type": "sign_contract", "npcId": "npc-aelin", "dailyPayoutGold": 45, "days": 5},
    )
    for _ in range(30):
        step = await svc.execute_command(tid, {"type": "sleep"})
        st = step["state"]
        assert st["gold"] >= 0
        assert 0 <= st["stamina"] <= st["maxStamina"]
        for item in st["inventory"]:
            assert item["quantity"] >= 0


@pytest.mark.asyncio
async def test_df_lorebook_and_character_card_readonly_bridges(tmp_path: Path) -> None:
    # Seed a mock DF lorebook.db (read-only bridge target)
    lb_db = tmp_path / "lorebook.db"
    conn = sqlite3.connect(str(lb_db))
    conn.executescript(
        """
        CREATE TABLE worlds (id TEXT PRIMARY KEY, name TEXT, description TEXT, updated_at TEXT);
        CREATE TABLE lorebook_entries (id TEXT PRIMARY KEY, world_id TEXT, name TEXT, keywords TEXT, content TEXT, tier TEXT);
        INSERT INTO worlds VALUES ('w-jianghu', 'Jianghu Codex', 'Wuxia lore', '2026-12-06');
        INSERT INTO lorebook_entries VALUES ('e1', 'w-jianghu', 'Qingyun Sect', '["sword","wine"]', 'Famous sword clan of the misty peaks.', 'core');
        """
    )
    conn.commit()
    conn.close()

    # Seed a mock DF character_cards.json
    cards_path = tmp_path / "character_cards.json"
    cards_path.write_text(
        json.dumps(
            [
                {
                    "id": "card-lin",
                    "character_name": "Lin Yue",
                    "personality": "Calm wandering swordsman who loves tea.",
                    "first_mes": "Greetings from the road.",
                }
            ]
        ),
        encoding="utf-8",
    )

    books = list_df_lorebooks(tmp_path)
    assert len(books) == 1 and books[0]["id"] == "w-jianghu"
    snippets = retrieve_lore_snippets(tmp_path, ["w-jianghu"], "tell me about the sword")
    assert len(snippets) == 1 and "sword clan" in snippets[0]["content"]

    cards = list_df_character_cards(tmp_path)
    assert len(cards) == 1 and cards[0]["name"] == "Lin Yue"

    svc = TownService(tmp_path, config_state={})
    town = svc.create_town(name="BridgeTown", seed="BR-1", biome="forest", theme_id="qingyun", lorebook_world_ids=["w-jianghu"])
    imported = await svc.import_df_character(town["id"], "card-lin")
    assert imported["ok"] is True
    assert imported["npc"]["name"] == "Lin Yue"
    assert any(n["name"] == "Lin Yue" for n in imported["state"]["npcs"])

    # Duplicate import is cleanly rejected
    dup = await svc.import_df_character(town["id"], "card-lin")
    assert dup["ok"] is False and dup["code"] == "character_already_in_town"

    # Graceful dialogue fallback when no AI provider configured
    dlg = await svc.talk_to_npc(town["id"], npc_id="shen_shuang", message="sword news?", language="en")
    assert dlg["ok"] is True
    assert dlg["providerMode"] == "fallback"
    assert dlg["loreHitCount"] == 1


@pytest.mark.asyncio
async def test_fishing_mining_tool_upgrade_mailbox_share_and_export(tmp_path: Path) -> None:
    svc = TownService(tmp_path, config_state={})
    town = svc.create_town(name="FullFeature", seed="FULL-7", biome="valley", theme_id="mistbrook")
    tid = town["id"]

    # Find a water tile to fish
    w = town["width"]
    water_idx = town["tiles"].index("water")
    wx, wy = water_idx % w, water_idx // w
    fish_res = await svc.execute_command(tid, {"type": "interact_tile", "tx": wx, "ty": wy, "tool": "hoe"})
    assert fish_res["ok"] and fish_res["code"] == "fished"
    assert fish_res["params"]["itemId"] in {"river_fish", "golden_carp"}

    # Upgrade tools from Lv.1 -> Lv.2 using starting gold + iron_ore
    up = await svc.execute_command(tid, {"type": "upgrade_tool"})
    assert up["ok"] and up["code"] == "tool_upgraded"
    assert up["state"]["toolLevel"] == 2

    # Sleep to Day 2 -> triggers rival AI market move & resident mailbox letter
    day2 = await svc.execute_command(tid, {"type": "sleep"})
    assert day2["state"]["day"] == 2
    mails = day2["state"]["mailbox"]
    assert len(mails) >= 1 and mails[0]["claimed"] is False

    claim = await svc.execute_command(tid, {"type": "claim_mail", "mailId": mails[0]["id"]})
    assert claim["ok"] and claim["code"] == "mail_claimed"
    assert claim["state"]["mailbox"][0]["claimed"] is True

    # Share code enable / verify / disable
    sh = await svc.enable_or_rotate_share_code(tid, disable=False)
    assert sh["ok"] and sh["shareCode"]
    assert svc.verify_share_code(tid, sh["shareCode"]) is True
    assert svc.verify_share_code(tid, "wrong-code") is False
    off = await svc.enable_or_rotate_share_code(tid, disable=True)
    assert off["shareCode"] == ""
    assert svc.verify_share_code(tid, sh["shareCode"]) is False

    # Reverse export town resident as a DiceFrame character card
    exported = svc.export_npc_as_df_card(tid, "aelin")
    assert exported is not None
    assert exported["character_name"] != ""
    assert exported["source_town"]["town_id"] == tid


@pytest.mark.asyncio
async def test_full_master_plan_gameplay_expansion(tmp_path: Path) -> None:
    # Seed a DF character card to verify Day-1 import during town creation
    (tmp_path / "character_cards.json").write_text(
        json.dumps([{"id": "card-day1", "character_name": "Xiao Yan", "personality": "Wandering alchemist"}]),
        encoding="utf-8",
    )

    svc = TownService(tmp_path, config_state={})
    town = svc.create_town(
        name="GrandMist",
        seed="GRAND-99",
        biome="lakeside",
        theme_id="mistbrook",
        player_profile={"name": "Ari", "origin": "merchant", "hairColor": "#222831", "outfitColor": "#3a6ea5"},
        play_style="rival",
        import_card_ids=["card-day1"],
    )
    tid = town["id"]

    # 7 original curated residents + 1 Day-1 imported DF card resident = 8 NPCs
    assert len(town["npcs"]) == 8
    assert any(n["name"] == "Xiao Yan" for n in town["npcs"])
    assert town["gold"] == 600  # merchant origin bonus
    assert town["reputation"] == 60
    assert town["playerProfile"]["name"] == "Ari"
    assert town["playStyle"] == "rival"

    # Qingyun original world ships 7 residents + scenario
    wuxia = svc.create_town(name="QingyunFull", seed="QY-12", biome="forest", theme_id="qingyun")
    assert len(wuxia["npcs"]) == 7
    assert wuxia["scenario"]["title"] != ""

    # Interactive fishing mini-game completion (perfect catch bonus)
    fish_ok = await svc.execute_command(tid, {"type": "fish_complete", "perfect": True})
    assert fish_ok["ok"] and fish_ok["code"] == "fished"
    assert fish_ok["params"]["perfect"] is True

    # 10-floor mine exploration & depth progression
    mine1 = await svc.execute_command(tid, {"type": "mine_explore", "floor": 1})
    assert mine1["ok"] and mine1["code"] == "mine_explored"
    assert mine1["state"]["mineDepth"] == 2
    assert mine1["params"]["loot"]["iron_ore"] >= 1

    # Multi-recipe crafting (rec_bread from wheat)
    craft_res = await svc.execute_command(tid, {"type": "craft", "recipeId": "rec_bread"})
    assert craft_res["ok"] and craft_res["code"] == "crafted"
    assert craft_res["params"]["itemId"] == "bread"

    # Self-operated shop shelf: list item & run autonomous shopper tick
    list_res = await svc.execute_command(tid, {"type": "shelf_list", "itemId": "bread", "qty": 1, "price": 50})
    assert list_res["ok"] and list_res["code"] == "shelf_listed"
    assert len(list_res["state"]["shopShelf"]) == 1
    tick_res = await svc.execute_command(tid, {"type": "shop_tick"})
    assert tick_res["ok"] and tick_res["code"] == "shop_settled"
    assert tick_res["params"]["soldCount"] >= 1
    assert tick_res["params"]["earned"] >= 50

    # Host God Events + Festival submission
    ev_fest = await svc.execute_command(tid, {"type": "god_event", "eventKind": "festival_now"})
    assert ev_fest["ok"] and ev_fest["state"]["festival"]["active"] is True
    fest_res = await svc.execute_command(tid, {"type": "festival_submit", "itemId": "ale"})
    assert fest_res["ok"] and fest_res["code"] == "festival_judged"
    assert fest_res["state"]["festival"]["active"] is False

    ev_rain = await svc.execute_command(tid, {"type": "god_event", "eventKind": "blessing_rain"})
    assert ev_rain["ok"] and ev_rain["state"]["weather"] == "rainy"

    # Bond deepening: best_friend (>=55) -> partner (>=80, +10 maxStamina)
    cur = svc.get_town(tid)
    assert cur is not None
    cur["npcs"][0]["trust"] = 60
    svc.storage.save_town(cur)
    b1 = await svc.execute_command(tid, {"type": "deepen_bond", "npcId": cur["npcs"][0]["id"]})
    assert b1["ok"] and b1["params"]["bond"] == "best_friend"

    cur2 = svc.get_town(tid)
    assert cur2 is not None
    cur2["npcs"][0]["trust"] = 85
    svc.storage.save_town(cur2)
    b2 = await svc.execute_command(tid, {"type": "deepen_bond", "npcId": cur2["npcs"][0]["id"]})
    assert b2["ok"] and b2["params"]["bond"] == "partner"
    assert b2["state"]["maxStamina"] == 110


@pytest.mark.asyncio
async def test_v2_living_director_whisper_persona_and_isolated_sandbox_chat(tmp_path: Path) -> None:
    svc = TownService(tmp_path, config_state={})
    town = svc.create_town(name="QingyunDrama", seed="DRAMA-1", biome="forest", theme_id="qingyun")
    tid = town["id"]

    # 1. Autonomous world tick produces spotlight dialogue, inner thought, hearsay, and updates liveEvents
    t1 = await svc.step_world_tick(tid, language="zh-CN")
    assert t1["ok"] is True
    ev = t1["event"]
    assert ev["tickSeq"] == 1
    assert len(ev["turns"]) >= 1
    assert ev["turns"][0]["speech"] != ""
    assert t1["state"]["activeSpotlight"]["id"] == ev["id"]
    assert len(t1["state"]["liveEvents"]) == 1

    # 2. Private God Whisper prioritizes target NPC on the very next tick and clears pendingWhisper once consumed
    w_res = await svc.execute_command(
        tid,
        {"type": "whisper", "npcId": "a_zhu", "text": "Check the back ledger tonight!"},
    )
    assert w_res["ok"] and w_res["code"] == "whisper_sent"
    t2 = await svc.step_world_tick(tid, language="zh-CN")
    assert t2["ok"] is True
    assert t2["event"]["speakerAId"] == "a_zhu"
    assert t2["event"]["turns"][0]["innerThought"] == "Check the back ledger tonight!"
    azhu_after = next(n for n in t2["state"]["npcs"] if n["id"] == "a_zhu")
    assert azhu_after["pendingWhisper"] == ""

    # 3. Hot-edit NPC persona & roleTitle
    edit_res = await svc.execute_command(
        tid,
        {
            "type": "update_npc_profile",
            "npcId": "hua_niang",
            "roleTitle": "Secret Broker",
            "personality": "Knows every secret in town.",
        },
    )
    assert edit_res["ok"] and edit_res["code"] == "npc_profile_updated"
    hua = next(n for n in edit_res["state"]["npcs"] if n["id"] == "hua_niang")
    assert hua["roleTitle"] == "Secret Broker"
    assert hua["personality"] == "Knows every secret in town."

    # 4. Social drama god events broadcast memory to all residents
    ev_letter = await svc.execute_command(
        tid,
        {"type": "god_event", "eventKind": "anonymous_letter", "customText": "A sealed letter appeared at the bridge."},
    )
    assert ev_letter["ok"]
    assert all("sealed letter" in (n["memories"][0] if n["memories"] else "") for n in ev_letter["state"]["npcs"])

    # 5. Isolated Sandbox Chat reads live state without mutating saved town
    before_snapshot = json.dumps(svc.get_town(tid), sort_keys=True)
    sb = await svc.sandbox_chat(
        tid,
        npc_id="hua_niang",
        disguise="Strange Traveler",
        message="Who left the letter?",
        history=[],
        language="en",
    )
    assert sb["ok"] is True
    assert sb["reply"] != ""
    after_snapshot = json.dumps(svc.get_town(tid), sort_keys=True)
    assert before_snapshot == after_snapshot


@pytest.mark.asyncio
async def test_v3_original_hd21_wardrobe_chromakey_replay_and_fork(tmp_path: Path) -> None:
    import io
    from PIL import Image

    svc = TownService(tmp_path, config_state={})
    wardrobe = svc.list_wardrobe()
    assert len(wardrobe) == 36
    assert {w["worldId"] for w in wardrobe} == {"qingyun", "mistbrook", "snow_village", "tropical_island", "universal"}
    assert all(w["spriteSheetUrl"].endswith("/spritesheet.webp") for w in wardrobe)

    qy = svc.create_town(name="QingyunRun", seed="QY-1", biome="valley", theme_id="qingyun")
    assert qy["engineMode"] == "hd21"
    assert qy["worldWidth"] == 2752 and qy["worldHeight"] == 1536
    assert len(qy["npcs"]) == 7
    assert all(n["spriteSheetUrl"].endswith("/spritesheet.webp") for n in qy["npcs"])

    # Step 2 ticks -> unlocks clue_ash_wax and records 2 timelineHistory frames
    t1 = await svc.step_world_tick(qy["id"], language="zh-CN")
    t2 = await svc.step_world_tick(qy["id"], language="zh-CN")
    assert t1["ok"] and t2["ok"]
    assert len(t2["state"]["timelineHistory"]) == 2
    clues = t2["state"]["scenario"]["clues"]
    assert any(c["id"] == "clue_ash_wax" and c["unlocked"] is True for c in clues)

    # Fork parallel timeline branch
    forked = svc.fork_timeline(qy["id"], new_name="Qingyun Branch B")
    assert forked["ok"] is True
    assert forked["town"]["id"] != qy["id"]
    assert forked["town"]["name"] == "Qingyun Branch B"
    assert len(forked["town"]["timelineHistory"]) == 2

    # Test 21-frame green-screen chromakey + foot-baseline alignment pipeline
    img = Image.new("RGBA", (600, 500), (0, 176, 0, 255))
    for y in range(320, 390):
        for x in range(25, 75):
            img.putpixel((x, y), (200, 40, 40, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    up = svc.upload_custom_sprite(buf.getvalue())
    assert up["ok"] is True
    sheet_path = svc.get_custom_sprite_path(up["spriteId"], "spritesheet.png")
    port_path = svc.get_custom_sprite_path(up["spriteId"], "portrait.png")
    assert sheet_path is not None and port_path is not None
    processed = Image.open(sheet_path)
    assert processed.size == (1024, 1024)
    assert processed.getpixel((2, 2))[3] == 0  # green background stripped to transparent


@pytest.mark.asyncio
async def test_v4_trpg_fate_seed_skill_checks_doom_clock_and_endings(tmp_path: Path) -> None:
    svc = TownService(tmp_path, config_state={})

    # Same Fate Seed produces identical culprit; different seeds vary deterministically
    a1 = svc.create_town(name="SeedA1", seed="FATE-ALPHA", biome="valley", theme_id="qingyun", play_mode="trpg", rule_system="d20", doom_ticks=8)
    a2 = svc.create_town(name="SeedA2", seed="FATE-ALPHA", biome="valley", theme_id="qingyun", play_mode="trpg", rule_system="d20", doom_ticks=8)
    assert a1["fateSeed"]["culpritNpcId"] == a2["fateSeed"]["culpritNpcId"]
    assert a1["doomClock"]["enabled"] is True and a1["doomClock"]["remaining"] == 8

    # Aquarium mode cleanly disables Doom Clock
    aqua = svc.create_town(name="Aqua", seed="AQUA-1", biome="valley", theme_id="mistbrook", play_mode="aquarium")
    assert aqua["doomClock"]["enabled"] is False
    assert aqua["doomClock"]["remaining"] == 0

    # Narrative skill check unlocks clue and ticks Doom Clock
    nar = svc.create_town(
        name="NarRun",
        seed="NAR-42",
        biome="valley",
        theme_id="qingyun",
        play_mode="trpg",
        rule_system="narrative",
        doom_ticks=10,
        avatar_stats={"perception": 5, "insight": 4, "persuasion": 4, "stealth": 3},
    )
    clue0 = nar["fateSeed"]["clues"][0]
    chk = await svc.execute_skill_check(
        nar["id"],
        target_type=clue0["targetType"],
        target_id=clue0["targetId"],
        skill=clue0["skill"],
        approach_text="Inspect closely",
    )
    assert chk["ok"] is True
    assert chk["check"]["outcome"] in {"crit_success", "success"}
    assert chk["check"]["unlockedClue"] is not None
    assert chk["state"]["doomClock"]["remaining"] == 9

    # Unlock second clue then accuse real culprit -> true_culprit_caught ending
    clue1 = chk["state"]["fateSeed"]["clues"][1]
    await svc.execute_skill_check(
        nar["id"],
        target_type=clue1["targetType"],
        target_id=clue1["targetId"],
        skill=clue1["skill"],
    )
    culprit_id = nar["fateSeed"]["culpritNpcId"]
    ended = await svc.resolve_case(nar["id"], accused_npc_id=culprit_id, motive_note="Evidence matches")
    assert ended["ok"] is True
    assert ended["ending"]["endingKey"] == "true_culprit_caught"
    assert ended["state"]["fateSeed"]["revealed"] is True

    # Peaceful pact ending
    pact = await svc.resolve_case(a1["id"], accused_npc_id="peace_pact", motive_note="Truce")
    assert pact["ok"] is True and pact["ending"]["endingKey"] == "peaceful_pact"


@pytest.mark.asyncio
async def test_v4_worldforge_4source_lore_partial_plot_map_zones_and_ai_status(tmp_path: Path) -> None:
    import io
    from PIL import Image
    from src.town.bridges import retrieve_lore_snippets

    # Canonical ai_providers config (NO legacy keys!)
    cfg = {
        "ai_providers": [
            {"id": "prov_main", "name": "Test LLM", "base_url": "http://127.0.0.1:11434/v1", "api_format": "openai", "models": ["qwen2.5"]},
        ],
        "ai_provider_key_prov_main": "secret-token",
        "llm_provider_ref": "prov_main",
        "model": "qwen2.5",
        "imagegen_enabled": False,
    }
    svc = TownService(tmp_path, config_state=cfg)

    status = svc.get_ai_status()
    assert status["ok"] is True
    assert status["llm"]["ready"] is True
    assert status["llm"]["model"] == "qwen2.5"
    assert status["imagegen"]["ready"] is False
    assert status["providers"][0]["hasKey"] is True
    assert "secret-token" not in json.dumps(status)  # secrets NEVER leak!

    # Parse SillyTavern World Info JSON + Markdown lore
    st_json = json.dumps({
        "entries": {
            "0": {"comment": "Lantern Curfew", "key": ["lantern", "curfew"], "content": "All lanterns dim at midnight."}
        }
    })
    parsed_st = svc.parse_lore_upload(st_json, filename="world.json")
    assert len(parsed_st) == 1 and parsed_st[0]["title"] == "Lantern Curfew"

    # Create town with custom 4-source lore + custom NPC + custom scenario
    town = svc.create_town(
        name="ForgeTown",
        seed="FORGE-88",
        biome="forest",
        theme_id="mistbrook",
        play_mode="sandbox",
        custom_scenario={"title": "Clocktower Bell", "hook": "The bell stopped ringing.", "phases": ["Dusk", "Midnight", "Dawn"]},
        custom_lore_entries=parsed_st,
        custom_npcs=[{"name": "Silas", "roleTitle": "Clockmaker", "personality": "Meticulous"}],
    )
    tid = town["id"]
    assert town["scenario"]["title"] == "Clocktower Bell"
    assert any(n["name"] == "Silas" for n in town["npcs"])

    # Verify 4-source custom lore retrieval works even without DF lorebook.db!
    hits = retrieve_lore_snippets(tmp_path, [], "lantern curfew", custom_entries=town["customLoreEntries"])
    assert len(hits) == 1 and "midnight" in hits[0]["content"]

    # Upgrade Layer-1 building plot & upload partial green-screen building override
    plot_id = town["buildingPlots"][0]["id"]
    up_plot = await svc.upgrade_plot(tid, plot_id)
    assert up_plot["ok"] is True and up_plot["plot"]["level"] == 2

    prop_im = Image.new("RGBA", (120, 120), (0, 200, 0, 255))
    for y in range(30, 90):
        for x in range(30, 90):
            prop_im.putpixel((x, y), (180, 90, 40, 255))
    pbuf = io.BytesIO()
    prop_im.save(pbuf, format="PNG")
    ov = await svc.override_plot_image(tid, plot_id, pbuf.getvalue(), style_tag="watercolor")
    assert ov["ok"] is True and ov["assetUrl"].startswith("/api/town/custom-assets/")
    fname = ov["assetUrl"].rsplit("/", 1)[-1]
    asset_path = svc.get_custom_asset_path(fname)
    assert asset_path is not None and asset_path.is_file()

    # World Forge custom map + painted map.tmj + Multi-Zone switch
    tmj_sample = {"width": 10, "height": 10, "tilewidth": 16, "tileheight": 16, "layers": [{"type": "tilelayer", "name": "walkable", "data": [1] * 100}]}
    saved_z = await svc.save_zone_map(
        tid,
        zone_id="secret_vault",
        zone_name="Secret Vault",
        kind="interior",
        image_bytes=pbuf.getvalue(),
        tmj_dict=tmj_sample,
        world_width=1600,
        world_height=900,
    )
    assert saved_z["ok"] is True
    assert saved_z["state"]["activeZoneId"] == "secret_vault"
    sw = await svc.switch_zone(tid, "main")
    assert sw["ok"] is True and sw["state"]["activeZoneId"] == "main"

    # Async visitor card
    vis = await svc.invite_visitor(tid, {"name": "Momo", "originTown": "Qingyun", "note": "Brought tea!"})
    assert vis["ok"] is True and len(vis["state"]["visitors"]) == 1

    # Custom portrait upload + full cast override + custom opening map + start weather/minutes
    port_res = svc.upload_custom_portrait(pbuf.getvalue())
    assert port_res["ok"] is True and port_res["portraitUrl"].startswith("/api/town/custom-portraits/")
    port_file = svc.get_custom_portrait_path(port_res["portraitUrl"].rsplit("/", 1)[-1])
    assert port_file is not None and Image.open(port_file).size == (256, 256)

    import base64

    map_b64 = base64.b64encode(pbuf.getvalue()).decode("ascii")
    custom_town = svc.create_town(
        name="MyCustomWorld",
        seed="MY-SEED-7",
        theme_id="qingyun",
        initial_npcs=[
            {"id": "oc-1", "name": "Kira", "roleTitle": "Alchemist", "personality": "Curious", "greeting": "Hi!", "avatarUrl": port_res["portraitUrl"], "spriteSheetUrl": ""},
            {"id": "oc-2", "name": "Dorian", "roleTitle": "Bard", "personality": "Witty", "greeting": "A song?", "avatarUrl": "", "spriteSheetUrl": ""},
        ],
        start_weather="rainy",
        start_minutes=1320,
        custom_map_image_base64=map_b64,
    )
    assert len(custom_town["npcs"]) == 2
    assert custom_town["npcs"][0]["name"] == "Kira"
    assert custom_town["npcs"][0]["avatarUrl"] == port_res["portraitUrl"]
    assert custom_town["weather"] == "rainy"
    assert custom_town["minutesOfDay"] == 1320
    assert custom_town["mapUrl"].startswith("/api/town/custom-maps/")

    # AI resident generator offline fallback (respects language)
    gen_npc_zh = await svc.generate_custom_npc(prompt="", theme_id="qingyun", language="zh-CN")
    assert gen_npc_zh["ok"] is True and gen_npc_zh["npc"]["name"] != ""
    assert any("\u4e00" <= ch <= "\u9fff" for ch in gen_npc_zh["npc"]["name"])
    gen_npc_en = await svc.generate_custom_npc(prompt="", theme_id="qingyun", language="en-US")
    assert gen_npc_en["ok"] is True and gen_npc_en["npc"]["name"] != ""
    assert all(ord(ch) < 128 for ch in gen_npc_en["npc"]["name"])


@pytest.mark.asyncio
async def test_v5_living_agent_storyteller_bulletin_rumors_and_cast_forge(tmp_path: Path) -> None:
    from src.town.living import add_weighted_memory, run_nightly_reflection

    svc = TownService(tmp_path, config_state={})

    # 1-Click Procedural Cast Gene-Forge
    cast = svc.generate_cast_ensemble(seed="ENSEMBLE-9", count=6, theme_id="qingyun")
    assert len(cast) == 6
    assert all(len(c["traits"]) == 2 for c in cast)

    # Create town with Randy Storyteller + forged cast
    town = svc.create_town(
        name="RandyTown",
        seed="RANDY-77",
        theme_id="qingyun",
        initial_npcs=cast,
        storyteller="randy",
    )
    tid = town["id"]
    assert town["storyteller"] == "randy"
    assert all(n.get("currentGoal") and n.get("traits") for n in town["npcs"])

    # Pin an anonymous rumor to the physical Town Bulletin Board
    posted = await svc.post_bulletin(
        tid,
        {"title": "Midnight Footsteps", "content": "A cloaked figure opened the forge gate.", "isAnonymous": True, "isRumor": True},
    )
    assert posted["ok"] is True and len(posted["state"]["bulletinBoard"]) == 1

    # Step 2 ticks -> passing NPCs physically read the bulletin & accumulate weighted memories
    t1 = await svc.step_world_tick(tid, language="zh-CN")
    assert t1["ok"] is True
    board_after = t1["state"]["bulletinBoard"]
    assert len(board_after[0]["readByNpcIds"]) >= 1

    # Switch Storyteller live mid-game
    sw_st = await svc.set_storyteller(tid, "peaceful")
    assert sw_st["ok"] is True and sw_st["state"]["storyteller"] == "peaceful"

    # Nightly reflection synthesizes high-importance memory into persistent coreBeliefs
    loaded = svc.get_town(tid)
    assert loaded is not None
    add_weighted_memory(loaded["npcs"][0], day=1, text="Witnessed a forged ledger swap.", importance=9, confidence="supported")
    run_nightly_reflection(loaded)
    assert len(loaded["npcs"][0]["coreBeliefs"]) >= 1


@pytest.mark.asyncio
async def test_v5_phase2_and_phase3_scenarios_social_auto_walkable_and_props(tmp_path: Path) -> None:
    import io
    from PIL import Image, ImageDraw

    svc = TownService(tmp_path, config_state={})
    town = svc.create_town(name="CouncilVal", seed="PHASE2-88", theme_id="qingyun", scenario_kind="mystery")
    tid = town["id"]
    assert town["scenarioKind"] == "mystery"

    # 1. Clue Confrontation (discover a clue pointing to culprit -> confront culprit)
    loaded = svc.get_town(tid)
    assert loaded is not None
    culprit_id = loaded["fateSeed"]["culpritNpcId"]
    target_clue = loaded["fateSeed"]["clues"][0]
    target_clue["discovered"] = True
    svc.storage.save_town(loaded)

    conf = await svc.confront_npc(tid, {"npcId": culprit_id, "clueId": target_clue["id"]})
    assert conf["ok"] is True
    assert conf["record"]["outcome"] in {"culprit_shaken", "culprit_deflected"}
    assert conf["state"]["confrontationBonus"] >= 1

    # 2. Switch to Council Vote state machine -> lobby -> speeches -> voting -> verdict
    sw = await svc.switch_scenario_kind(tid, "council_vote")
    assert sw["ok"] is True and sw["state"]["scenarioKind"] == "council_vote"
    cands = sw["state"]["councilVote"]["candidates"]
    assert len(cands) >= 2
    voter_id = sw["state"]["npcs"][-1]["id"]
    await svc.run_council_action(tid, {"action": "lobby", "candidateId": cands[0]["npcId"], "targetNpcId": voter_id})
    await svc.run_council_action(tid, {"action": "next_phase"})  # speeches
    voting = await svc.run_council_action(tid, {"action": "next_phase"})  # voting
    assert voting["ok"] is True
    assert voting["state"]["councilVote"]["phase"] == "voting"
    assert len(voting["state"]["councilVote"]["ballots"]) == len(voting["state"]["npcs"])
    verdict = await svc.run_council_action(tid, {"action": "next_phase"})  # verdict
    assert verdict["state"]["councilVote"]["phase"] == "verdict"
    assert verdict["state"]["councilVote"]["winnerNpcId"]

    # 3. Switch to Unique Relic Hunt -> interact (ally / trade / steal)
    sw_rel = await svc.switch_scenario_kind(tid, "relic_hunt")
    assert sw_rel["ok"] is True
    holder_id = sw_rel["state"]["relicHunt"]["holderId"]
    assert holder_id
    rel_res = await svc.run_relic_action(tid, {"action": "ally", "targetNpcId": holder_id})
    assert rel_res["ok"] is True and "roll" in rel_res

    # 4. Deep Social Links: Possess, Companion Follow & Scheduled Appointment
    npc0 = sw_rel["state"]["npcs"][0]["id"]
    npc1 = sw_rel["state"]["npcs"][1]["id"]
    p_res = await svc.update_social_link(tid, {"action": "possess", "npcId": npc0})
    assert p_res["ok"] is True and p_res["state"]["socialLinks"]["possessNpcId"] == npc0
    f_res = await svc.update_social_link(tid, {"action": "follow", "npcId": npc1})
    assert f_res["ok"] is True and f_res["state"]["socialLinks"]["companionNpcId"] == npc1
    loc_id = sw_rel["state"]["locations"][0]["id"]
    a_res = await svc.update_social_link(tid, {"action": "appoint", "npcId": npc1, "locationId": loc_id, "targetMinutes": 1140})
    assert a_res["ok"] is True and len(a_res["state"]["socialLinks"]["appointments"]) == 1
    assert a_res["state"]["npcs"][1]["currentGoal"]["targetLocationId"] == loc_id

    # 5. Phase 3: Smart Auto-Walkable Road Extractor (pure PIL on synthetic painted map)
    img = Image.new("RGB", (320, 180), (26, 78, 32))  # forest canopy background
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 65, 300, 115], fill=(196, 178, 146))  # warm stone road across map
    draw.rectangle([130, 20, 190, 160], fill=(188, 170, 140))  # vertical crossroad
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    extracted = svc.auto_extract_walkable_map(buf.getvalue(), grid_w=80, grid_h=45)
    assert extracted["ok"] is True
    assert len(extracted["walkGrid"]) == 80 * 45
    assert extracted["walkableRatio"] > 0.12

    # 6. Phase 3: Interactive World Props + anti-stacking stand-check validation
    pr1 = await svc.update_decor_prop(tid, {"action": "add", "kind": "campfire", "label": "Square Fire", "x": 920, "y": 640})
    assert pr1["ok"] is True and pr1["prop"]["isNightLight"] is True
    pr_dup = await svc.update_decor_prop(tid, {"action": "add", "kind": "bench", "label": "Overlap", "x": 925, "y": 642})
    assert pr_dup["ok"] is False and pr_dup["code"] == "prop_too_close"


@pytest.mark.asyncio
async def test_seedream_transparent_adapter_wizard_forge_and_plot_revert(tmp_path: Path) -> None:
    import io
    from PIL import Image
    from src.imagegen.providers import OpenAICompatibleImageProvider, _is_volcengine_seedream

    # 1. Seedream 5.5 detection & transparent/reference payload construction
    assert _is_volcengine_seedream("https://ark.cn-beijing.volces.com/api/v3", "doubao-seedream-5-5-261028") is True
    assert _is_volcengine_seedream("https://api.openai.com/v1", "gpt-image-1") is False

    captured: list[dict] = []
    tiny = Image.new("RGBA", (8, 8), (200, 120, 60, 255))
    buf = io.BytesIO()
    tiny.save(buf, format="PNG")
    import base64

    fake_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    provider = OpenAICompatibleImageProvider(
        base_url="https://ark.cn-beijing.volces.com/api/v3",
        api_key="test-key",
        model="doubao-seedream-5-5-261028",
        timeout_seconds=10.0,
    )

    async def fake_post_json(payload: dict, headers: dict) -> dict:
        captured.append(payload)
        return {"data": [{"b64_json": fake_b64}]}

    provider._post_json = fake_post_json  # type: ignore[method-assign]
    out = await provider.generate("Campfire prop", size="2K", transparent=True)
    assert out.content_type == "image/png"
    assert captured[0]["background"] == "transparent"
    assert captured[0]["output_format"] == "png"
    assert captured[0]["watermark"] is False

    # 2. Fail-closed artgen when imagegen_provider_ref is unconfigured
    svc = TownService(tmp_path, config_state={})
    no_cfg = await svc.generate_art({"kind": "prop", "propKind": "campfire"})
    assert no_cfg["ok"] is False and no_cfg["code"] == "imagegen_not_configured"

    # 3. Pre-launch optional Step 5 Forge (customTmj + initialProps) & plot revert
    custom_tmj = {
        "width": 80,
        "height": 45,
        "tilewidth": 24,
        "tileheight": 24,
        "layers": [
            {"id": 1, "name": "walkable", "type": "tilelayer", "width": 80, "height": 45, "data": [1] * (80 * 45)},
            {"id": 2, "name": "locations", "type": "objectgroup", "objects": [{"id": 1, "name": "TeaHall", "indoor": True, "x": 100, "y": 100, "width": 200, "height": 150}]},
        ],
    }
    town = svc.create_town(
        name="PreForged",
        seed="FORGE-99",
        theme_id="qingyun",
        custom_tmj=custom_tmj,
        initial_props=[{"kind": "campfire", "label": "Entry Fire", "x": 800, "y": 500}],
    )
    assert any(l["name"] == "TeaHall" and l.get("indoor") is True for l in town["locations"])
    assert len(town["decorProps"]) == 1 and town["decorProps"][0]["kind"] == "campfire"

    plot_id = town["buildingPlots"][0]["id"]
    ov = await svc.override_plot_image(town["id"], plot_id, buf.getvalue())
    assert ov["ok"] is True and ov["plot"]["customImageUrl"]
    clr = await svc.clear_plot_image(town["id"], plot_id)
    assert clr["ok"] is True and clr["plot"]["customImageUrl"] == ""


@pytest.mark.asyncio
async def test_v6_procedural_2k_seeded_map_asset_library_and_zip_packs(tmp_path: Path) -> None:
    import io
    import zipfile
    from PIL import Image

    svc = TownService(tmp_path, config_state={})

    # 1. Cross-save Personal Asset Library: add building & prop, verify persistence + delete
    img = Image.new("RGBA", (128, 128), (180, 96, 48, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    added = svc.add_library_asset(category="building", name="Cat Cafe", raw_bytes=png_bytes, indoor=True)
    assert added["ok"] is True and added["item"]["imageUrl"].startswith("/api/town/library/files/")
    listed = svc.list_asset_library()
    assert len(listed["items"]) == 1

    # 2. Export personal library -> .zip pack -> import .zip pack safely
    exported_zip = svc.export_asset_pack_zip(pack_name="Cozy Export", author="Tester")
    with zipfile.ZipFile(io.BytesIO(exported_zip), "r") as zf:
        names = zf.namelist()
        assert "pack.json" in names
        assert any(n.startswith("buildings/") and n.endswith(".png") for n in names)

    imported = svc.import_asset_pack_zip(exported_zip)
    assert imported["ok"] is True and imported["pack"]["name"] == "Cozy Export"
    assert imported["pack"]["counts"]["buildings"] >= 1

    # 3. Seed-driven 2K procedural map preview + full creation (two seeds produce distinct layouts!)
    p1 = svc.preview_procedural_map(seed="RIVER-ALPHA-1", theme_id="qingyun")
    p2 = svc.preview_procedural_map(seed="RIVER-BETA-999", theme_id="qingyun")
    assert p1["ok"] is True and p1["previewDataUrl"].startswith("data:image/jpeg;base64,")
    assert p1["previewDataUrl"] != p2["previewDataUrl"]

    proc_town = svc.create_town(
        name="SeededRiver",
        seed="RIVER-ALPHA-1",
        theme_id="qingyun",
        map_mode="procedural",
        asset_pack_id=imported["pack"]["id"],
    )
    assert proc_town["mapUrl"].startswith("/api/town/custom-maps/")
    assert proc_town["tmjUrl"].startswith("/api/town/custom-maps/")
    assert proc_town["proceduralWaterStyle"] in {"vertical_river", "horizontal_river", "curved_river", "lake_bay"}
    assert len(proc_town["locations"]) >= 3


@pytest.mark.asyncio
async def test_v7_hd2d_themes_topologies_werewolf_and_battle_royale(tmp_path: Path) -> None:
    svc = TownService(tmp_path, config_state={})

    # 1. Theme discovery includes all 4 featured themes with defaultTopology & defaultScenarioKind
    themes = svc.list_themes()
    by_id = {t["id"]: t for t in themes}
    assert "snow_village" in by_id
    assert by_id["snow_village"]["defaultTopology"] == "snow_hollow"
    assert by_id["snow_village"]["defaultScenarioKind"] == "werewolf"
    assert "tropical_island" in by_id
    assert by_id["tropical_island"]["defaultTopology"] == "island_ring"
    assert by_id["tropical_island"]["defaultScenarioKind"] == "battle_royale"

    # 2. Snow Village defaults to snow_hollow topology + werewolf scenario
    snow = svc.create_town(name="MoonSnow", seed="SNOW-77", theme_id="snow_village")
    assert snow["hd2dTopology"] == "snow_hollow"
    assert snow["scenarioKind"] == "werewolf"
    ww = snow["werewolfGame"]
    assert ww["phase"] == "day_social"
    assert len(ww["seats"]) == 7

    # Toggle hide roles -> dusk vote -> night action -> dawn report -> until winner
    t_hide = await svc.run_werewolf_action(snow["id"], {"action": "toggle_hide"})
    assert t_hide["ok"] is True and t_hide["werewolfGame"]["hideRoles"] is False

    w_step1 = await svc.run_werewolf_action(snow["id"], {"action": "next_phase"})
    assert w_step1["ok"] is True and w_step1["werewolfGame"]["phase"] == "dusk_vote"
    w_step2 = await svc.run_werewolf_action(snow["id"], {"action": "next_phase"})
    assert w_step2["ok"] is True
    assert len(w_step2["werewolfGame"]["ballots"]) >= 2

    winner = w_step2["werewolfGame"].get("winner", "")
    for _ in range(18):
        if winner:
            break
        nxt = await svc.run_werewolf_action(snow["id"], {"action": "next_phase"})
        assert nxt["ok"] is True
        winner = nxt["werewolfGame"].get("winner", "")
    assert winner in {"villagers_win", "wolves_win"}

    w_reset = await svc.run_werewolf_action(snow["id"], {"action": "reset"})
    assert w_reset["ok"] is True and w_reset["werewolfGame"]["winner"] == ""
    assert w_reset["werewolfGame"]["phase"] == "day_social"

    # 3. Tropical Island defaults to island_ring + battle_royale rising tide -> rescue boat winner
    isle = svc.create_town(
        name="AzureIsle",
        seed="ISLE-88",
        theme_id="tropical_island",
        hd2d_topology="peninsula",
    )
    assert isle["hd2dTopology"] == "peninsula"
    assert isle["scenarioKind"] == "battle_royale"
    br = isle["battleRoyale"]
    assert br["tideRing"] == 1 and br["rescueBoatArrived"] is False
    assert len(br["survivors"]) == 7

    for _ in range(5):
        step = await svc.run_battle_royale_action(isle["id"], {"action": "advance_ring"})
        assert step["ok"] is True
        br = step["battleRoyale"]
        if br["winnerNpcId"]:
            break
    assert br["rescueBoatArrived"] is True
    assert br["winnerNpcId"] != ""
    assert len(br["combatLog"]) >= 2

    br_reset = await svc.run_battle_royale_action(isle["id"], {"action": "reset"})
    assert br_reset["ok"] is True and br_reset["battleRoyale"]["tideRing"] == 1
    assert br_reset["battleRoyale"]["winnerNpcId"] == ""

    # 4. In-world HD-2D World Forge live topology/seed/climate mutation
    upd = await svc.execute_command(
        isle["id"],
        {"type": "update_hd2d_world", "hd2dTopology": "twin_rivers", "seed": "TWIN-99", "weather": "rainy", "minutesOfDay": 1140},
    )
    assert upd["ok"] is True and upd["code"] == "hd2d_world_updated"
    assert upd["state"]["hd2dTopology"] == "twin_rivers"
    assert upd["state"]["seed"] == "TWIN-99"
    assert upd["state"]["weather"] == "rainy"
    assert upd["state"]["minutesOfDay"] == 1140

    # 5. Cross-theme x cross-scenario decoupling (Snow Village + Mystery MUST NOT bleed Werewolf lore/beats!)
    snow_mystery = svc.create_town(
        name="SnowCase",
        seed="SNOW-MYST-1",
        theme_id="snow_village",
        scenario_kind="mystery",
        hd2d_topology="peninsula",
    )
    assert snow_mystery["scenarioKind"] == "mystery"
    assert "狼" not in snow_mystery["scenario"]["title"]
    assert "狼" not in snow_mystery["scenario"]["hook"]
    assert all("狼" not in ph for ph in snow_mystery["scenario"]["phases"])
    tick_sm = await svc.step_world_tick(snow_mystery["id"], language="zh-CN")
    assert tick_sm["ok"] is True
    assert "狼" not in tick_sm["event"]["turns"][0]["speech"]

    # Switching scenario kind mid-save to council_vote immediately updates scenario title/phases/beats
    sw = await svc.switch_scenario_kind(snow_mystery["id"], "council_vote")
    assert sw["ok"] is True
    assert sw["state"]["scenarioKind"] == "council_vote"
    assert "公投" in sw["state"]["scenario"]["title"]
    assert sw["state"]["doomClock"]["enabled"] is False
    tick_cv = await svc.step_world_tick(snow_mystery["id"], language="zh-CN")
    assert tick_cv["ok"] is True
    assert "狼" not in tick_cv["event"]["turns"][0]["speech"]
    assert tick_cv["state"]["endingState"] is None

    # Non-mystery modes ignore doom_ticks and never leak culprit_escaped
    wolf_town = svc.create_town(
        name="WolfNoDoom",
        seed="WOLF-ND-1",
        theme_id="snow_village",
        scenario_kind="werewolf",
        doom_ticks=1,
    )
    assert wolf_town["doomClock"]["enabled"] is False
    tick_wf = await svc.step_world_tick(wolf_town["id"], language="zh-CN")
    assert tick_wf["ok"] is True
    assert tick_wf["state"]["endingState"] is None

    # Non-mystery modes reject mystery accusation & mismatched werewolf/battle_royale actions
    bad_accuse = await svc.resolve_case(wolf_town["id"], accused_npc_id=wolf_town["npcs"][0]["id"])
    assert bad_accuse["ok"] is False and bad_accuse["code"] == "not_mystery_scenario"
    bad_br = await svc.run_battle_royale_action(wolf_town["id"], {"action": "advance_ring"})
    assert bad_br["ok"] is False and bad_br["code"] == "scenario_kind_mismatch"

    # Player custom profile sprite & portrait persist across save/load
    custom_sheet = "/v2-assets/town-assets/worlds/qingyun/characters/su_mochen/spritesheet.webp"
    upd_pl = await svc.execute_command(
        wolf_town["id"],
        {"type": "update_player_profile", "spriteSheetUrl": custom_sheet, "avatarUrl": "/api/town/custom-portraits/test.png"},
    )
    assert upd_pl["ok"] is True
    reloaded = svc.get_town(wolf_town["id"])
    assert reloaded is not None
    assert reloaded["playerProfile"]["spriteSheetUrl"] == custom_sheet
    assert reloaded["playerProfile"]["avatarUrl"] == "/api/town/custom-portraits/test.png"

    # ImageGen respects imagegen_enabled=False master switch
    from src.town.artgen import resolve_town_image_provider

    prov, reason = resolve_town_image_provider(
        {
            "imagegen_enabled": False,
            "imagegen_provider_ref": "p1",
            "imagegen_model": "seedream-5",
            "ai_providers": [{"id": "p1", "base_url": "https://example.com"}],
        }
    )
    assert prov is None and reason == "imagegen_disabled"

    # Cast Gene-Forge & offline Lorebook generator strictly follow requested language
    import re

    cjk_re = re.compile(r"[\u4e00-\u9fff]")
    zh_cast = svc.generate_cast_ensemble(seed="ZH-CAST-1", count=6, theme_id="qingyun", language="zh-CN")
    assert len(zh_cast) == 6
    assert all(
        cjk_re.search(item["name"])
        and cjk_re.search(item["roleTitle"])
        and cjk_re.search(item["personality"])
        and cjk_re.search(item["greeting"])
        for item in zh_cast
    )
    en_cast = svc.generate_cast_ensemble(seed="EN-CAST-1", count=4, theme_id="mistbrook", language="en")
    assert len(en_cast) == 4
    assert all(
        not cjk_re.search(item["name"]) and not cjk_re.search(item["roleTitle"])
        for item in en_cast
    )

    zh_lore = await svc.generate_lore_entries(topic="青云古镇", language="zh-CN")
    assert zh_lore["ok"] is True and len(zh_lore["entries"]) == 5
    assert all(cjk_re.search(e["content"]) and "Landmark" not in e["title"] for e in zh_lore["entries"])
    en_lore = await svc.generate_lore_entries(topic="Mistbrook", language="en")
    assert en_lore["ok"] is True and len(en_lore["entries"]) == 5
    assert all(not cjk_re.search(e["content"]) for e in en_lore["entries"])

    # ArtGen sprite21 uses verified Octopath HD-2D pixel spec + forwards extra appearance instructions
    from src.town.artgen import build_town_art_prompt
    from src.town.chromakey import snap_octopath_pixel_sheet

    sp_prompt = build_town_art_prompt(
        kind="sprite21",
        prompt="Lin Mo, Clockmaker",
        extra_instructions="silver ponytail, blue robe, pocket watch",
    )
    assert "Octopath Traveler" in sp_prompt
    assert "2.7 heads tall" in sp_prompt
    assert "silver ponytail, blue robe, pocket watch" in sp_prompt
    assert "chibi" not in sp_prompt.lower()

    port_prompt = build_town_art_prompt(
        kind="portrait",
        prompt="Lin Mo",
        extra_instructions="round brass spectacles",
    )
    assert "round brass spectacles" in port_prompt

    # Pixel-snapper produces crisp 1024x1024 binary-alpha sprite sheet
    import io
    from PIL import Image

    dummy = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    for y in range(40, 160):
        for x in range(50, 120):
            dummy.putpixel((x, y), (90, 130, 180, 220))
    buf = io.BytesIO()
    dummy.save(buf, format="PNG")
    snapped = Image.open(io.BytesIO(snap_octopath_pixel_sheet(buf.getvalue()))).convert("RGBA")
    assert snapped.size == (1024, 1024)
    alphas = {snapped.getpixel((x, y))[3] for y in range(0, 204, 4) for x in range(0, 170, 4)}
    assert alphas.issubset({0, 255}) and 255 in alphas


@pytest.mark.asyncio
async def test_expanded_assets_location_coupling_and_map_templates(tmp_path: Path) -> None:
    from src.town.living import update_schedules_and_goals
    from src.town.map_ai import BUILDING_PROP_KINDS, PROP_CATALOG

    assert len(BUILDING_PROP_KINDS) == 12
    assert len(PROP_CATALOG) == 32

    svc = TownService(tmp_path, config_state={})
    templates = svc.list_map_templates()
    assert len(templates) == 6
    assert any(t["id"] == "tpl_grand_market" and t["buildingCount"] >= 3 for t in templates)

    # Create a town directly from a built-in starter template
    town = svc.create_town(
        name="MarketRun",
        seed="MKT-1",
        biome="valley",
        theme_id="qingyun",
        map_template_id="tpl_grand_market",
    )
    tid = town["id"]
    assert town["hd2dTopology"] == "ring_town"
    assert len(town["decorProps"]) >= 10
    custom_locs = [loc for loc in town["locations"] if loc.get("customBuilding")]
    assert len(custom_locs) == 3

    # Place a new watchtower with rotation & custom label -> auto-registered in town["locations"]
    add_res = await svc.update_decor_prop(
        tid,
        {
            "action": "add",
            "kind": "build_watchtower",
            "label": "North Belltower",
            "x": 620,
            "y": 420,
            "rotY": 90,
        },
    )
    assert add_res["ok"] is True
    prop_id = add_res["prop"]["id"]
    assert add_res["prop"]["rotY"] == 90.0
    assert any(loc["id"] == prop_id and loc["name"] == "North Belltower" for loc in add_res["state"]["locations"])

    # Rename the custom building -> syncs directly to town["locations"]
    ren_res = await svc.update_decor_prop(
        tid,
        {"action": "rename", "id": prop_id, "label": "Starlight Spire"},
    )
    assert ren_res["ok"] is True
    assert any(loc["id"] == prop_id and loc["name"] == "Starlight Spire" for loc in ren_res["state"]["locations"])

    # AI living schedule actively incorporates custom indoor buildings
    loaded = svc.get_town(tid)
    assert loaded is not None
    loaded["weather"] = "rainy"
    update_schedules_and_goals(loaded)
    all_loc_ids = {loc["id"] for loc in loaded["locations"]}
    assert all(npc["currentGoal"]["targetLocationId"] in all_loc_ids for npc in loaded["npcs"])

    # Save edited layout as reusable custom map template, apply to another town, then delete
    saved_tpl = svc.save_map_template(
        {"name": "My Belltower Layout", "description": "Custom edited fort", "townId": tid}
    )
    assert saved_tpl["ok"] is True
    custom_tpl_id = saved_tpl["template"]["id"]
    assert saved_tpl["template"]["buildingCount"] == 4

    town2 = svc.create_town(name="TargetTown", seed="TGT-2", biome="valley", theme_id="snow_village")
    app_res = await svc.apply_map_template(town2["id"], template_id=custom_tpl_id, replace_existing=True)
    assert app_res["ok"] is True
    assert any(p["label"] == "Starlight Spire" for p in app_res["state"]["decorProps"])
    assert any(loc["name"] == "Starlight Spire" for loc in app_res["state"]["locations"])

    # Built-in template cannot be deleted; custom template deletes cleanly
    assert svc.delete_map_template("tpl_grand_market")["ok"] is False
    assert svc.delete_map_template(custom_tpl_id)["ok"] is True

    # Cozy slice_of_life mode: zero countdown pressure and peaceful scenario beats
    cozy = svc.create_town(
        name="CozyValley",
        seed="COZY-1",
        biome="valley",
        theme_id="qingyun",
        scenario_kind="slice_of_life",
        storyteller="peaceful",
    )
    assert cozy["scenarioKind"] == "slice_of_life"
    assert cozy["doomClock"]["enabled"] is False
    assert cozy["scenario"]["clues"] == []


@pytest.mark.asyncio
async def test_soul_brief_newest_digest_world_proposals_relic_pockets_and_auto_beats(tmp_path: Path) -> None:
    from src.town.director import _apply_world_proposal, _recent_dialogue_digest
    from src.town.living import add_weighted_memory, build_npc_soul_brief, post_bulletin_note
    from src.town.scenarios import auto_advance_scenario_beat, interact_relic_hunt

    svc = TownService(tmp_path, config_state={})
    town = svc.create_town(name="LivingCheck", seed="SOUL-88", biome="valley", theme_id="qingyun", scenario_kind="slice_of_life")
    npc_a, npc_b = town["npcs"][0], town["npcs"][1]

    # 1. Soul brief includes traits, weighted memories, beliefs, rumors & human relation text
    add_weighted_memory(npc_a, day=1, text="Found a warm jade teacup on the bridge", importance=9, confidence="supported")
    npc_a["coreBeliefs"] = [{"day": 1, "text": "Neighbors look out for each other", "confidence": "supported"}]
    npc_a["knownFacts"] = {"f1": {"content": "Fresh mountain tea arrived today", "confidence": "candidate", "heardFrom": "Bulletin"}}
    brief = build_npc_soul_brief(town, npc_a, partner=npc_b)
    assert "Found a warm jade teacup on the bridge" in brief
    assert "Neighbors look out for each other" in brief
    assert "Fresh mountain tea arrived today" in brief
    assert "Attitude toward" in brief

    # 2. _recent_dialogue_digest reads NEWEST events (index 0) rather than oldest tail
    town["liveEvents"] = [
        {"id": "ev-new", "day": 2, "timeText": "14:00", "locationId": town["locations"][0]["id"], "turns": [{"speakerName": "A", "speech": "NEWEST_LINE"}]},
        {"id": "ev-mid", "day": 1, "timeText": "12:00", "locationId": town["locations"][0]["id"], "turns": [{"speakerName": "B", "speech": "MID_LINE"}]},
        {"id": "ev-old", "day": 1, "timeText": "08:00", "locationId": town["locations"][0]["id"], "turns": [{"speakerName": "C", "speech": "OLDEST_LINE"}]},
    ]
    digest = _recent_dialogue_digest(town, limit=1)
    assert "NEWEST_LINE" in digest
    assert "OLDEST_LINE" not in digest

    # 3. World action proposals execute cleanly through kernel rules
    loc_id = town["locations"][0]["id"]
    eff_meet = _apply_world_proposal(
        town,
        {"type": "schedule_meetup", "locationId": loc_id, "minutesAhead": 45},
        npc_a=npc_a,
        npc_b=npc_b,
        tick_seq=5,
    )
    assert eff_meet is not None and eff_meet["type"] == "schedule_meetup"
    assert any(a["npcId"] == npc_a["id"] and a["locationId"] == loc_id for a in town["socialLinks"]["appointments"])

    eff_bul = _apply_world_proposal(
        town,
        {"type": "post_bulletin", "title": "Tea Tasting", "content": "Evening tea at the pavilion.", "anonymous": False},
        npc_a=npc_a,
        npc_b=npc_b,
        tick_seq=6,
    )
    assert eff_bul is not None and eff_bul["type"] == "post_bulletin"
    assert any(n["title"] == "Tea Tasting" for n in town["bulletinBoard"])
    # Throttled on consecutive tick
    assert _apply_world_proposal(
        town,
        {"type": "post_bulletin", "title": "Spam", "content": "Too soon", "anonymous": False},
        npc_a=npc_a,
        npc_b=npc_b,
        tick_seq=7,
    ) is None

    # 4. Relic hunt pocketItems dict removal & transfer leaves zero stale dict or bare string
    relic_town = svc.create_town(name="RelicCheck", seed="REL-7", biome="valley", theme_id="qingyun", scenario_kind="relic_hunt")
    rh = relic_town["relicHunt"]
    holder_id = rh["holderId"]
    relic_key = rh["relicKey"]
    holder = next(n for n in relic_town["npcs"] if n["id"] == holder_id)
    assert any(isinstance(p, dict) and p.get("itemKey") == relic_key for p in holder["pocketItems"])
    relic_town["gold"] = 500
    relic_town["avatarStats"]["persuasion"] = 5
    res_trade = interact_relic_hunt(relic_town, action="trade", target_npc_id=holder_id)
    assert res_trade["ok"] is True
    if res_trade["succeeded"]:
        assert not any(
            p == relic_key or (isinstance(p, dict) and p.get("itemKey") == relic_key)
            for p in holder["pocketItems"]
        )

    # 5. Autonomous scenario beats fire on schedule for werewolf, council_vote, battle_royale & slice_of_life
    cozy_beat = auto_advance_scenario_beat(town, tick_seq=1)
    assert cozy_beat is not None and cozy_beat["kind"] == "slice_of_life"

    ww_town = svc.create_town(name="AutoWW", seed="WW-9", biome="valley", theme_id="snow_village", scenario_kind="werewolf")
    ww_beat = auto_advance_scenario_beat(ww_town, tick_seq=3)
    assert ww_beat is not None and ww_beat["kind"] == "werewolf"
    assert ww_town["werewolfGame"]["phase"] == "dusk_vote"

    br_town = svc.create_town(name="AutoBR", seed="BR-9", biome="valley", theme_id="tropical_island", scenario_kind="battle_royale")
    br_beat = auto_advance_scenario_beat(br_town, tick_seq=3)
    assert br_beat is not None and br_beat["kind"] == "battle_royale"
    assert br_town["battleRoyale"]["tideRing"] == 2















