"""Run from the DiceFrame repository root with python -m pytest -q -s <path>."""

import shutil
from pathlib import Path

import pytest

from webapi_harness import web_api, write_world  # noqa: F401
from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.engine import module_hooks
from src.engine.game_registry import GameRegistry
from src.llm.client import LLMResponse, LLMToolResponse


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    """
paper_plan paper_tag clue mixed mixed_reject equip_alias tag_heal plan_heal no_stock_plan
double_swipe old_swipe new_swipe legacy_xp
""".split(),
)
async def test_review(web_api, tmp_path, monkeypatch, case):
    api, _, registry, llm, _ = web_api
    rid = "freeform_fantasy"
    for name in ("intents_base", "base_d20", rid):
        f = name + ".json"
        shutil.copyfile(Path("templates/rules") / f, tmp_path / "rules" / f)
    write_world(tmp_path / "worlds", "template_world", default_rule=rid)
    game = await api.create_game(
        "template_world",
        "review",
        rule_id=rid,
        players=[dict(character_name="Hero", attributes={"str": 10}, gold=20)],
    )
    key = game["game_key"]
    inst = registry.get(api._parse_key(key))
    uid = next(iter(inst.players))
    inst.gm_uid = uid
    await inst.activate()
    sheet = inst.get_character_sheet(uid)
    sheet.update(
        hp=3, max_hp=10, xp=0, inventory=[dict(name="蓝药", qty=2, effect="恢复2HP")]
    )
    if "hp" in sheet.get("resources", {}):
        sheet["resources"]["hp"].update(current=3, max=10)
    if case == "clue":
        sheet["inventory"] = [dict(name="报纸", qty=1)]
    if case == "no_stock_plan":
        sheet["inventory"] = []
    await inst.start_round()
    action, narr = "我喝一瓶蓝药", "你喝了一瓶蓝药。"
    tags = ["CONFIRMED:喝了一瓶蓝药"]
    use = f"USE:{uid}:蓝药"
    mutations = []
    args = dict(checks=[], state_mutations=mutations)
    if case.startswith("paper"):
        action, narr = "我想买一份报纸", "老板把阿卡姆日报递给了你。"
        args["economy_actions"] = [
            dict(type="purchase", player=uid, target="一份报纸", price_source="none")
        ]
        tags = [f"LOOT:{uid}:阿卡姆日报", "CONFIRMED:已买下阿卡姆日报"]
        if case == "paper_plan":
            mutations.append(
                dict(kind="inventory_add", player=uid, item="阿卡姆日报", quantity=1)
            )
    if case == "clue":
        action, narr = "我读一下报纸", "你从报纸头版读到码头封锁的消息。"
        tags = ["CONFIRMED:报纸头版写着码头已经封锁"]
    if case == "equip_alias":
        action, narr = "我戴上之前的头盔", "你已经戴上头盔。"
        tags = [
            f"EQUIP_ITEM:{uid}:不存在的头盔:head",
            "CONFIRMED:已戴上头盔",
            "CONFIRMED:码头已经封锁",
        ]
    if case == "mixed":
        tags.append("SCENE:码头")
    if case == "mixed_reject":
        action, narr = "我试试喝红药，顺便看告示", "没找到红药。告示说码头已经封锁。"
        tags = [f"USE:{uid}:红药", "CONFIRMED:码头已经封锁"]
    if case in ("double_swipe", "old_swipe"):
        mutations.append(
            dict(kind="inventory_consume", player=uid, item="蓝药", quantity=1)
        )
        tags.append(use)
    if case in ("new_swipe", "legacy_xp"):
        tags, narr = ["SCENE:码头"], "你在码头。"
    if case == "tag_heal":
        tags.extend([use, f"HP:{uid}:+2"])
    if case in ("plan_heal", "no_stock_plan"):
        mutations.append(
            dict(kind="resource_delta", player=uid, resource="hp", delta=2)
        )
        tags.append(use)

    async def plan(*a, **kw):
        return LLMToolResponse(
            [dict(name=DICE_CHECKS_TOOL_NAME, arguments=args)], 10, "script"
        )

    async def answer(*a, **kw):
        return LLMResponse(
            content=narr + "\n---\n" + "\n".join(tags),
            narration=narr,
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=8,
            is_narration_only=False,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call_tools", plan, raising=False)
    monkeypatch.setattr(llm, "call", answer)

    async def turn(text):
        await inst.add_action(uid, text)
        assert await inst.try_advance()
        await api._handler.process_round(inst)

    def state(obj):
        cs = obj.get_character_sheet(uid)

        def count(name):
            return sum(
                i.get("qty", 1) for i in cs["inventory"] if i.get("name") == name
            )

        return (
            count("蓝药"),
            cs["hp"],
            count("阿卡姆日报"),
            cs["xp"],
            list(module_hooks.narrative_view(obj)["confirmed_items"]),
        )

    await turn(action)
    entry = inst.log[-1]
    before = state(inst)
    if case == "old_swipe":
        mutations.clear()
        tags, narr = ["SCENE:小镇"], "你到了小镇。"
        await turn("我去小镇")
    if case.endswith("_swipe"):
        # Exercise the actual serialized journal, not transient planner fields.
        await registry.save(inst)
        fresh = await GameRegistry(registry.save_dir).load(inst.game_key)
        inst.log = fresh.log
        tags, narr = [use, "CONFIRMED:喝了一瓶蓝药"], "你喝了一瓶蓝药。"
        assert await api._handler.generate_swipe(inst, entry["round"])
    if case == "legacy_xp":
        for k in ("round_start_snapshot", "pre_state_snapshot"):
            for snap in entry.get(k, {}).values():
                snap.pop("xp", None)
        result = await api.rollback_round(key)
        if not result.get("ok"):
            assert result["error_code"] == "rollback_missing_progression"
            assert inst.log[-1] == entry
            assert state(inst) == before
            return
        await turn(action)
    after = state(inst)
    changes = inst.log[-1].get("state_changes")
    await registry.save(inst)
    assert state(await GameRegistry(registry.save_dir).load(inst.game_key)) == after
    if case.startswith("paper"):
        assert after[2] == 0
        assert "已买下阿卡姆日报" not in after[4]
    if case == "clue":
        assert "报纸头版写着码头已经封锁" in after[4]
    if case == "equip_alias":
        assert after[4] == ["码头已经封锁"]
    if case == "mixed":
        assert after[:2] == (1, 5) or "喝了一瓶蓝药" not in after[4]
    if case == "mixed_reject":
        assert "码头已经封锁" in after[4]
    if case in ("tag_heal", "plan_heal", "double_swipe", "old_swipe", "new_swipe"):
        assert after[:2] == (1, 5)
    if case == "no_stock_plan":
        assert after[1] == 3
    if case.endswith("_swipe"):
        assert any("蓝药" in msg and "HP" in msg for msg in changes)
        assert "喝了一瓶蓝药" in after[4]
    if case == "legacy_xp":
        assert before[3] == after[3]
