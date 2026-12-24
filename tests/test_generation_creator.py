"""generation/creator 生成器单测（P2-M + P2-L）：属性压缩、禁用词/种族双语清洗、装备降级。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.generation.creator import generate_character


class _GenLLM:
    """固定返回构造的 JSON 角色卡，模拟 LLM 输出。"""

    def __init__(self, character: dict) -> None:
        self._char = character

    async def call(self, **kwargs):
        return SimpleNamespace(content=json.dumps(self._char, ensure_ascii=False), total_tokens=0)


def _char(skills=None, race="人类", attrs=None, equipment=None):
    return {
        "character_name": "测试角色", "race": race, "class": "战士", "level": 1,
        "attributes": attrs or {"str": 12, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
        "hp": 50, "max_hp": 50,
        "skills": skills or [],
        "equipment": equipment or [],
        "inventory": [], "background": "",
    }


@pytest.mark.asyncio
async def test_zh_banned_skill_and_race_filtered():
    """中文禁用技能词/种族被后验清洗。"""
    c = _char(
        skills=[{"name": "无敌斩", "value": 80}, {"name": "侦查", "value": 40}],
        race="半神",
    )
    result = await generate_character(_GenLLM(c), "生成角色", language="zh-CN")
    names = [s["name"] for s in result["skills"]]
    assert "无敌斩" not in names
    assert result["race"] == "人类"


@pytest.mark.asyncio
async def test_en_banned_skill_and_race_filtered():
    """P2-L：英文禁用词（Invincible/Demigod）不被绕过。"""
    c = _char(
        skills=[{"name": "Invincible Strike", "value": 80}, {"name": "Stealth", "value": 40}],
        race="Demigod",
    )
    result = await generate_character(_GenLLM(c), "make a character", language="en")
    names = [s["name"] for s in result["skills"]]
    assert "Invincible Strike" not in names
    assert "Stealth" in names
    assert result["race"] == "Human"


@pytest.mark.asyncio
async def test_attribute_over_budget_compressed():
    """属性点超限被等比压缩到上限内。"""
    c = _char(attrs={"str": 30, "dex": 30, "con": 10, "int": 10, "wis": 10, "cha": 10})
    result = await generate_character(_GenLLM(c), "生成角色", language="zh-CN")
    total = sum(result["attributes"][k] for k in ("str", "dex", "con", "int", "wis", "cha"))
    assert total <= 60
    assert result["attributes"]["str"] <= 18


@pytest.mark.asyncio
async def test_attribute_slight_overflow_after_rounding_is_capped():
    """轻微超限经 round() 进位后仍须严格压回 attribute_points 内。"""
    from src.rules.rule_system import RuleSystem

    rule = RuleSystem({
        "rule_id": "test_budget",
        "rule_name": "测试规则",
        "attribute_points": 64,
        "attributes": [
            {"key": k, "name": k, "min": 3, "max": 18}
            for k in ("str", "dex", "con", "int", "wis", "cha")
        ],
    })
    c = _char(attrs={"str": 11, "dex": 11, "con": 11, "int": 11, "wis": 11, "cha": 11, "extra": 99})
    result = await generate_character(_GenLLM(c), "生成角色", rule=rule, language="zh-CN")
    assert set(result["attributes"].keys()) == {"str", "dex", "con", "int", "wis", "cha"}
    assert sum(result["attributes"].values()) <= 64


@pytest.mark.asyncio
@pytest.mark.parametrize("raw_attributes", [None, []])
async def test_attributed_rule_tolerates_null_or_list_attributes(raw_attributes):
    """LLM 返回 "attributes": null / [] 时不能崩，应按默认值补齐到合法区间。"""
    from src.rules.rule_system import RuleSystem

    rule = RuleSystem({
        "rule_id": "test_attrs_shape",
        "rule_name": "测试规则",
        "attribute_points": 64,
        "attributes": [
            {"key": k, "name": k, "min": 3, "max": 18}
            for k in ("str", "dex", "con", "int", "wis", "cha")
        ],
    })
    c = _char()
    c["attributes"] = raw_attributes
    result = await generate_character(_GenLLM(c), "生成角色", rule=rule, language="zh-CN")

    attrs = result["attributes"]
    assert set(attrs) == {"str", "dex", "con", "int", "wis", "cha"}
    assert all(isinstance(v, int) and 3 <= v <= 18 for v in attrs.values())
    assert sum(attrs.values()) <= 64


@pytest.mark.asyncio
async def test_non_finite_attribute_values_fall_back_without_overflow():
    """float("inf"/"-inf"/"nan") 能通过 float()，但 round() 会抛 OverflowError；必须 fail-closed。"""
    c = _char()
    c["attributes"] = {"str": "inf", "dex": "-inf", "con": "nan", "int": 10, "wis": 10, "cha": 10}
    result = await generate_character(_GenLLM(c), "生成角色", language="zh-CN")

    attrs = result["attributes"]
    for key in ("str", "dex", "con"):
        assert isinstance(attrs[key], int)
        assert 3 <= attrs[key] <= 18
    assert attrs["int"] == 10


@pytest.mark.asyncio
async def test_attributeless_rule_clears_invented_attributes():
    """无属性规则（如酒馆自由模式）必须清空 LLM 擅自生成的属性，且提示词不注入假属性键。"""
    from src.generation.creator import _build_character_prompt
    from src.rules.rule_system import RuleSystem

    tavern = RuleSystem.load("templates/rules/tavern_free.json")
    prompt = _build_character_prompt(tavern, "zh-CN")
    assert '"str": 10' not in prompt
    assert '"attributes": {}' in prompt

    c = _char(attrs={"str": 15, "dex": 15, "con": 15, "int": 10, "wis": 10, "cha": 10})
    result = await generate_character(_GenLLM(c), "生成酒馆角色", rule=tavern, language="zh-CN")
    assert result["attributes"] == {}


@pytest.mark.asyncio
async def test_equipment_quality_downgraded_to_common():
    """非 common 装备被降级。"""
    c = _char(equipment=[{"name": "神剑", "type": "weapon", "damage": 8, "quality": "legendary"}])
    result = await generate_character(_GenLLM(c), "生成角色", language="zh-CN")
    assert result["equipment"][0]["quality"] == "common"


def test_unique_world_id_avoids_collision(tmp_path):
    """P3-F：同名世界已存在时加数字后缀，不覆盖旧存档。"""
    from src.generation.creator import _unique_world_id
    (tmp_path / "ai_world.json").write_text("{}", encoding="utf-8")
    assert _unique_world_id("ai_world", tmp_path) == "ai_world_2"
    (tmp_path / "ai_world_2.json").write_text("{}", encoding="utf-8")
    assert _unique_world_id("ai_world", tmp_path) == "ai_world_3"
    assert _unique_world_id("ai_fresh", tmp_path) == "ai_fresh"


def test_apply_generated_visibility_public_secret_and_fail_closed():
    """AI 的 visibility 建议只认 public 枚举；缺失/写错/自由发挥一律 GM 秘密。"""
    from src.generation.creator import apply_generated_visibility

    public = {"name": "金狮酒馆", "visibility": "public"}
    apply_generated_visibility(public)
    assert public["visible_to"] == ["*"]
    assert "visibility" not in public  # 原始建议字段被消费，不进存储

    for bad in ({"name": "x", "visibility": "secret"},
                {"name": "x", "visibility": "公开"},   # 中文别名不认：枚举语言无关
                {"name": "x", "visibility": ""},
                {"name": "x"},                          # 缺失
                {"name": "x", "visibility": ["*"]}):    # 自由发挥
        apply_generated_visibility(bad)
        assert bad["visible_to"] == [], bad
        assert "visibility" not in bad


def test_generated_german_rule_keeps_german_localized_fields():
    """#277 followup：德语 AI 生成规则的文本必须物化进 *_de 字段。

    否则 localized_field(..., "de") 在 name_de 缺失时回退 *_en，德语规则
    再次用于德语建卡/prompt 时会掉回英语。
    """
    from src.engine.language import localized_field
    from src.generation.creator import _materialize_generated_de_fields

    data = {
        "rule_name": "Mein Regelwerk",
        "rule_name_en": "My Rules",
        "description": "Deutsche Beschreibung",
        "attr_hint": "Deutsche Attributshilfe",
        "gm_prompt_appendix": "Deutsche GM-Regeln",
        "attributes": [
            {"key": "str", "name": "Stärke", "name_en": "Strength"},
        ],
        "classes": [
            {"name": "Kämpfer", "description": "Deutsche Klassenbeschreibung"},
        ],
        "special_stats": [
            {"key": "sanity", "name": "Vernunft", "description": "Deutsche Nutzung"},
        ],
    }

    _materialize_generated_de_fields(data, "de")

    assert data["rule_name_de"] == "Mein Regelwerk"
    assert data["description_de"] == "Deutsche Beschreibung"
    assert data["attr_hint_de"] == "Deutsche Attributshilfe"
    assert data["gm_prompt_appendix_de"] == "Deutsche GM-Regeln"
    assert data["attributes"][0]["name_de"] == "Stärke"
    assert data["classes"][0]["name_de"] == "Kämpfer"
    assert data["classes"][0]["description_de"] == "Deutsche Klassenbeschreibung"
    assert data["special_stats"][0]["description_de"] == "Deutsche Nutzung"

    # 物化后 localized_field("de") 返回德语，而不是回退 *_en
    assert localized_field(data, "rule_name", "de") == "Mein Regelwerk"
    assert localized_field(data["attributes"][0], "name", "de") == "Stärke"

    # 幂等：已有 *_de 字段不被覆盖
    data["description_de"] = "Unverändert"
    _materialize_generated_de_fields(data, "de")
    assert data["description_de"] == "Unverändert"


def test_generated_non_german_rules_do_not_get_de_fields():
    """只有 language="de" 的生成结果才物化 *_de，en/zh/ja 不受影响。"""
    from src.generation.creator import _materialize_generated_de_fields

    data = {"rule_name": "My Rules", "description": "English description"}
    _materialize_generated_de_fields(data, "en")
    assert "rule_name_de" not in data
    assert "description_de" not in data


@pytest.mark.asyncio
async def test_api_generate_character_falls_back_to_accept_language():
    from aiohttp.test_utils import make_mocked_request
    from src.webui.routes.generation import api_generate_character

    seen: list[tuple[str, str]] = []

    class FakeApi:
        async def generate_character(
            self, prompt: str, game_key: str = "", rule_id: str = "", language: str = "",
        ):
            seen.append((game_key, language))
            return {"ok": True, "character": {}}

    class _JsonReq:
        def __init__(self, body: dict, headers: dict | None = None):
            self._base = make_mocked_request(
                "POST", "/api/generate-character", headers=headers or {}, app={"api": FakeApi()},
            )
            self._body = body

        @property
        def headers(self):
            return self._base.headers

        def __getitem__(self, key):
            return self._base[key]

        @property
        def app(self):
            return self._base.app

        async def json(self):
            return self._body

    await api_generate_character(_JsonReq({"prompt": "elven ranger"}, {"Accept-Language": "en"}))
    await api_generate_character(
        _JsonReq({"prompt": "elven ranger", "language": "zh-CN"}, {"Accept-Language": "en"})
    )
    await api_generate_character(
        _JsonReq({"prompt": "elven ranger", "language": "  "}, {"Accept-Language": "en-US,en;q=0.9"})
    )
    await api_generate_character(
        _JsonReq({"prompt": "elven ranger", "game_key": "web|g|1"}, {"Accept-Language": "en"})
    )
    await api_generate_character(_JsonReq({"prompt": "elven ranger"}))

    assert seen == [
        ("", "en"),
        ("", "zh-CN"),
        ("", "en"),
        ("web|g|1", ""),
        ("", ""),
    ]
