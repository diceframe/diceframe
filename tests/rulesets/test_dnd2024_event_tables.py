"""J7：地图说的话,要么兑现,要么拒绝——不能悄悄换成别处的森林。

五件事,每一件都能单独坏掉:

1. **模组事件表进得了目录链。** ``event_table`` 是第五种 catalog kind;
   d100 覆盖、行 id、minutes、``road.*`` 命名空间全部由 ``EncounterTable`` 自己检查,
   不在这里抄一遍。
2. **选表只有一个入口。** 地图声明了就用声明的,没声明就用内置表;
   **声明了却拿不到 = 拒绝**,不回退——否则作者会以为自己的表生效了一整场。
3. **环境是声明,不是提示。** 表不覆盖声明的环境就拒绝,运行期不得改猜另一个。
4. **预演走的是真路。** 同一 seed 同结果,计价与掷段复用真实函数,不写任何状态。
5. **真实旅程与预演同一选择器。** 至少一条用例证明模组表真的被掷到。
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import parse_network
from src.engine.world_legality import actor_location_fact_key
from src.engine.world_state import apply_world_ops, clock_to_minutes, world_clock
from src.rulesets.dnd2024.content.catalog import CatalogLoadError, load_catalog_dir
from src.rulesets.dnd2024.exploration.event_tables import (
    JourneyContent,
    choose_event_table,
    journey_content,
)
from src.rulesets.dnd2024.exploration.journey import TravelRefusal, travel_context
from src.rulesets.dnd2024.exploration.journey_preview import preview_journey
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_travel

RUNTIME = Dnd2024Runtime()
MODULE = "starter-adventure"
SOURCE = f"module:{MODULE}"


def _table(*, environment: str = "coastal_road", tiers=("1-4",), rows=None) -> dict:
    """A minimal d100 table.  Rows default to one full-cover row."""

    body = rows if rows is not None else [
        {"roll": [1, 50], "id": "quiet_road", "premise": "The road is empty."},
        {
            "roll": [51, 100], "id": "broken_axle", "premise": "An axle snaps.",
            "minutes": 120,
            "outcomes": [{"type": "world_op", "op": {
                "op": "set_fact", "key": "road.broken_axle", "value": True,
            }}],
        },
    ]
    record = {
        "kind": "event_table",
        "event_id": "harbor_road_events",
        "name": "Road out of the harbor",
        "source_ref": SOURCE,
        "environments": {environment: {tier: body for tier in tiers}},
    }
    if len(tiers) > 1:
        record["tiers"] = [
            {"id": tier, "levels": [int(tier.split("-")[0]), int(tier.split("-")[1])]}
            for tier in tiers
        ]
    else:
        record["tiers"] = [{"id": tiers[0], "levels": [1, 4]}]
    return record


def _write(tmp_path: Path, record: dict, name: str = "events.json") -> Path:
    directory = tmp_path / "packs" / "dnd2024"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(json.dumps(record), encoding="utf-8")
    return directory


def _catalog(tmp_path: Path, record: dict | None = None):
    from src.rulesets.dnd2024.content.catalog import DndContentCatalog

    directory = _write(tmp_path, record or _table())
    return DndContentCatalog([load_catalog_dir(directory, source_label=SOURCE)])


def _network():
    return parse_network(
        ["pier", "beacon"],
        [{"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"}],
    )


def _travel(*, environment: str = "", ref=None, start: int = 480) -> dict:
    parts: dict = {
        "network": _network(),
        "markers": {"beacon": "story"},
        "origin": "pier",
        "start_minutes": start,
    }
    if environment:
        parts["environment"] = environment
    if ref is not None:
        parts["event_table_ref"] = ref
    return parts


def _instance(*levels: int, module: str = "") -> GameInstance:
    instance = GameInstance(
        game_key=("test", "j7", "bot"),
        world_id="lantern_harbor",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    for index, level in enumerate(levels or (1,), start=1):
        uid = f"u{index}"
        instance.players[uid] = {
            "character_name": uid,
            "character_sheet": {"ruleset_character": {
                "build": {"level": level},
                "resources": {"hp": 10, "max_hp": 10},
            }},
        }
    ruleset_runtime.replace_binding(instance, {"id": "core:dnd2024"})
    if module:
        # 裸 event_table:<id> 的默认来源就是"拥有这个冒险的模组"。
        instance.adventure_binding = {"source_kind": "plugin", "source_id": module}
    apply_world_ops(instance, [
        {"op": "set_fact", "key": actor_location_fact_key(uid), "value": "pier"}
        for uid in instance.players
    ])
    return instance


class _Seeded:
    def __init__(self, seed: int = 0) -> None:
        self._rng = random.Random(seed)

    def random(self) -> float:
        return self._rng.random()

    def randint(self, minimum: int, maximum: int) -> int:
        return self._rng.randint(minimum, maximum)


# ---------------------------------------------------------------------------
# 1. catalog 契约：第五种 kind 走的是同一套 EncounterTable 权威
# ---------------------------------------------------------------------------


def test_a_module_event_table_is_a_catalog_kind(tmp_path: Path) -> None:
    directory = _write(tmp_path, _table())

    source = load_catalog_dir(directory, source_label=SOURCE)

    record = source.lookup("event_table", "harbor_road_events")
    assert record is not None
    assert record["source_ref"] == SOURCE
    assert record["environments"]["coastal_road"]["1-4"][1]["minutes"] == 120


def test_a_module_table_may_leave_rolls_to_the_common_layer(tmp_path: Path) -> None:
    """单层可以不满：1–50 留给内核 default 层填，不报错。"""

    partial = _table(rows=[{"roll": [1, 50], "id": "quiet_road", "premise": "Empty."}])

    catalogue = _catalog(tmp_path, partial)

    record = catalogue.sources()[0].lookup("event_table", "harbor_road_events")
    assert record is not None
    assert record["environments"]["coastal_road"]["1-4"] == [
        {"roll": [1, 50], "id": "quiet_road", "premise": "Empty."}
    ]


def test_a_row_may_not_name_something_outside_the_road(tmp_path: Path) -> None:
    record = _table(rows=[
        {"roll": [1, 50], "id": "quiet_road", "premise": "Empty."},
        {"roll": [51, 100], "id": "teleport", "premise": "You are elsewhere.",
         "outcomes": [{"type": "world_op", "op": {
             "op": "set_fact", "key": "actor:u1.location", "value": "beacon",
         }}]},
    ])

    with pytest.raises(CatalogLoadError) as caught:
        _catalog(tmp_path, record)

    assert "road namespace" in str(caught.value)


def test_an_environment_tier_no_band_can_select_is_refused(tmp_path: Path) -> None:
    # 行都在,但 5-10 这一档没有任何等级带能选中它:合法而永远掷不到。
    record = _table(tiers=("1-4", "5-10"))
    record["tiers"] = [{"id": "1-4", "levels": [1, 4]}]

    with pytest.raises(CatalogLoadError) as caught:
        _catalog(tmp_path, record)

    assert "no level band selects" in str(caught.value)


def test_a_declared_band_without_rows_is_refused(tmp_path: Path) -> None:
    record = _table(tiers=("1-4",))
    record["tiers"] = [
        {"id": "1-4", "levels": [1, 4]},
        {"id": "5-10", "levels": [5, 10]},
    ]

    with pytest.raises(CatalogLoadError) as caught:
        _catalog(tmp_path, record)

    assert "no rows for declared tier" in str(caught.value)


def test_the_same_table_twice_in_one_source_is_a_duplicate(tmp_path: Path) -> None:
    directory = _write(tmp_path, _table())
    (directory / "copy.json").write_text(json.dumps(_table()), encoding="utf-8")

    with pytest.raises(CatalogLoadError) as caught:
        load_catalog_dir(directory, source_label=SOURCE)

    assert "duplicate" in str(caught.value)


# ---------------------------------------------------------------------------
# 2. 选表：声明 > 内置，且声明失败不回退
# ---------------------------------------------------------------------------


def _content(tmp_path: Path, record: dict | None = None) -> JourneyContent:
    catalogue = _catalog(tmp_path, record)
    return JourneyContent(catalog=lambda: catalogue, default_source=lambda: SOURCE)


def test_no_claim_uses_the_builtin_table() -> None:
    choice = choose_event_table(RUNTIME.load_bundle("en"), travel_context(_travel()))

    assert choice.builtin is True
    assert choice.table is not None
    # 不写 journey 落在 common 层（default 环境）。
    assert "default" in choice.table.environments
    assert choice.environment == "default"
    assert choice.composition is not None
    assert choice.composition.layers == ("common",)


def test_a_declared_table_wins_over_the_builtin(tmp_path: Path) -> None:
    content = _content(tmp_path)

    choice = choose_event_table(
        RUNTIME.load_bundle("en"),
        travel_context(_travel(environment="coastal_road", ref="event_table:harbor_road_events")),
        content,
    )

    assert choice.builtin is False
    assert choice.ref == "event_table:harbor_road_events"
    assert choice.environment == "coastal_road"
    assert "coastal_road" in choice.table.environments


def test_a_missing_declared_table_is_not_the_builtin_table(tmp_path: Path) -> None:
    content = _content(tmp_path)

    with pytest.raises(TravelRefusal) as caught:
        choose_event_table(
            RUNTIME.load_bundle("en"),
            travel_context(_travel(environment="coastal_road", ref="event_table:nowhere")),
            content,
        )

    assert caught.value.code == "event_table_unresolved"


def test_a_table_of_the_wrong_kind_is_refused(tmp_path: Path) -> None:
    content = _content(tmp_path)

    with pytest.raises(TravelRefusal) as caught:
        choose_event_table(
            RUNTIME.load_bundle("en"),
            travel_context(_travel(environment="coastal_road", ref="monster:harbor_road_events")),
            content,
        )

    assert caught.value.code == "event_table_unresolved"


def test_a_landscape_the_table_does_not_have_is_refused(tmp_path: Path) -> None:
    content = _content(tmp_path)

    with pytest.raises(TravelRefusal) as caught:
        choose_event_table(
            RUNTIME.load_bundle("en"),
            travel_context(_travel(environment="deep_forest", ref="event_table:harbor_road_events")),
            content,
        )

    assert caught.value.code == "event_table_environment_missing"
    assert "deep_forest" in str(caught.value)


def test_a_multi_environment_table_needs_the_map_to_choose(tmp_path: Path) -> None:
    record = _table(environment="coastal_road")
    record["environments"]["salt_marsh"] = record["environments"]["coastal_road"]
    content = _content(tmp_path, record)

    with pytest.raises(TravelRefusal) as caught:
        choose_event_table(
            RUNTIME.load_bundle("en"),
            travel_context(_travel(ref="event_table:harbor_road_events")),
            content,
        )

    assert caught.value.code == "event_table_environment_missing"


def test_a_bare_ref_resolves_in_the_owning_module_only(tmp_path: Path) -> None:
    # 两个来源各有一张同名表：裸引用必须落在默认来源上，不许跨源撞名。
    from src.rulesets.dnd2024.content.catalog import DndContentCatalog

    mine = load_catalog_dir(_write(tmp_path, _table()), source_label=SOURCE)
    other = load_catalog_dir(_write(tmp_path / "other", _table()), source_label="module:other")

    catalogue = DndContentCatalog([mine, other])
    content = JourneyContent(catalog=lambda: catalogue, default_source=lambda: SOURCE)

    choice = choose_event_table(
        RUNTIME.load_bundle("en"),
        travel_context(_travel(environment="coastal_road", ref="event_table:harbor_road_events")),
        content,
    )

    assert choice.source == SOURCE


def test_a_partial_module_table_is_filled_by_the_common_layer(tmp_path: Path) -> None:
    """模组只写几行特色行，其余格由内核 default 层填。"""

    record = _table(rows=[
        {"roll": [1, 10], "id": "coastal_harbor_gull", "premise": "Gulls lift inland."},
    ])
    content = _content(tmp_path, record)

    choice = choose_event_table(
        RUNTIME.load_bundle("en"),
        travel_context(_travel(environment="coastal_road", ref="event_table:harbor_road_events")),
        content,
    )

    assert choice.table is not None
    assert choice.table.row_for("coastal_road", "1-4", 5).id == "coastal_harbor_gull"
    # 50 落内核 common 层（45–62 一格），不是"这一格没人写"。
    assert choice.table.row_for("coastal_road", "1-4", 50).id == "abandoned_camp"
    assert choice.composition is not None
    assert choice.composition.layers == ("common", "module")


def test_a_module_row_takes_over_the_common_slot_it_names(tmp_path: Path) -> None:
    record = _table(rows=[
        {"roll": [1, 10], "id": "coastal_harbor_gull", "premise": "Gulls lift inland."},
    ])
    content = _content(tmp_path, record)

    choice = choose_event_table(
        RUNTIME.load_bundle("en"),
        travel_context(_travel(environment="coastal_road", ref="event_table:harbor_road_events")),
        content,
    )

    composed = choice.composition
    assert composed is not None
    rows = [(row.low, row.high, row.id, row.layer) for row in composed.rows]
    assert (1, 10, "coastal_harbor_gull", "module") in rows
    # 被模组挤掉 1–10 之后，common 的 1–22 行只剩 11–22。
    assert (11, 22, "distant_smoke", "common") in rows
    assert not any(row_id == "distant_smoke" and low <= 10 for low, _high, row_id, _layer in rows)


def test_a_module_tier_the_stack_cannot_cover_is_refused(tmp_path: Path) -> None:
    """模组声明内核没有的一档却只写了几行：合成后不满，这一程走不了。"""

    record = _table(tiers=("1-4", "5-10"))
    record["environments"]["coastal_road"]["5-10"] = [
        {"roll": [1, 10], "id": "high_road_only", "premise": "A troll on the bridge."},
    ]
    content = _content(tmp_path, record)

    with pytest.raises(TravelRefusal) as caught:
        choose_event_table(
            RUNTIME.load_bundle("en"),
            travel_context(_travel(environment="coastal_road", ref="event_table:harbor_road_events")),
            content,
        )

    assert caught.value.code == "event_table_incomplete"
    assert "uncovered" in str(caught.value)


# ---------------------------------------------------------------------------
# 3. 预演：同一 seed 同结果，不写任何东西
# ---------------------------------------------------------------------------


def _preview(instance, travel, *, seed: int = 0, tmp_path: Path | None = None, record=None):
    content = _content(tmp_path, record) if tmp_path is not None else None
    return preview_journey(
        instance,
        travel=travel,
        intent={
            "actor_id": "player:u1", "destination": "beacon",
            "transport": "foot", "pace": "normal", "submitted_by": "u1",
        },
        bundle=RUNTIME.load_bundle("en"),
        content=content,
        rng=random.Random(seed),
        seed=seed,
    )


def test_the_same_seed_gives_the_same_report(tmp_path: Path) -> None:
    travel = _travel(environment="coastal_road", ref="event_table:harbor_road_events")

    first = _preview(_instance(3), travel, seed=5, tmp_path=tmp_path)
    second = _preview(_instance(3), travel, seed=5, tmp_path=tmp_path)

    assert first["ok"] is True
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_a_different_seed_changes_the_dice_not_the_road(tmp_path: Path) -> None:
    travel = _travel(environment="coastal_road", ref="event_table:harbor_road_events")

    first = _preview(_instance(3), travel, seed=1, tmp_path=tmp_path)
    second = _preview(_instance(3), travel, seed=9, tmp_path=tmp_path)

    # 换 seed 换的是骰子：会不会停、停在哪、因此这一天走到几点。路本身
    # （经过哪些节点、多少英里、多少分钟行军）不该随 seed 变。
    assert first["route"]["route"] == second["route"]["route"]
    assert first["route"]["minutes"] == second["route"]["minutes"]
    assert first["route"]["surfaces"] == second["route"]["surfaces"]
    assert first["table"] == second["table"]


def test_the_preview_prints_the_compiled_table_with_its_layers(tmp_path: Path) -> None:
    record = _table(rows=[
        {"roll": [1, 10], "id": "coastal_harbor_gull", "premise": "Gulls lift inland."},
    ])
    report = _preview(
        _instance(3),
        _travel(environment="coastal_road", ref="event_table:harbor_road_events"),
        seed=0, tmp_path=tmp_path, record=record,
    )

    assert report["ok"] is True
    composed = report["composed"]
    assert composed["environment"] == "coastal_road"
    assert composed["layers"] == ["common", "module"]
    assert {
        "tier": "1-4", "roll": [1, 10], "id": "coastal_harbor_gull", "layer": "module",
    } in composed["rows"]
    assert report["table"]["layers"] == ["common", "module"]


def test_the_preview_names_the_table_it_actually_used(tmp_path: Path) -> None:
    report = _preview(
        _instance(3),
        _travel(environment="coastal_road", ref="event_table:harbor_road_events"),
        seed=0, tmp_path=tmp_path,
    )

    assert report["table"]["builtin"] is False
    assert report["table"]["ref"] == "event_table:harbor_road_events"
    assert report["table"]["environment"] == "coastal_road"
    assert report["route"]["segments"] == 1


def test_the_declared_landscape_is_the_one_sampled(tmp_path: Path) -> None:
    # 两个环境的行不同：掷出来的 id 必须来自地图说的那一个。单环境表看不出差别，
    # 因为"没说"会退化成"只有一个可选"。
    record = _table(rows=[{"roll": [1, 100], "id": "coastal_only", "premise": "Coastal."}])
    record["environments"]["salt_marsh"] = {"1-4": [
        {"roll": [1, 100], "id": "marsh_only", "premise": "Marsh."},
    ]}
    travel = _travel(environment="coastal_road", ref="event_table:harbor_road_events")

    reports = [_preview(_instance(3), travel, seed=seed, tmp_path=tmp_path, record=record)
               for seed in range(12)]
    halted = [report for report in reports if report.get("halt")]

    assert halted, "no seed stopped the party on the declared landscape"
    assert all(report["halt"]["scene"]["id"] == "coastal_only" for report in halted)


def test_a_stop_opens_a_row_from_the_module_table(tmp_path: Path) -> None:
    travel = _travel(environment="coastal_road", ref="event_table:harbor_road_events")

    reports = [_preview(_instance(3), travel, seed=seed, tmp_path=tmp_path) for seed in range(12)]
    halted = [report for report in reports if report.get("halt")]

    assert halted, "no seed stopped the party on the module road"
    for report in halted:
        assert report["halt"]["scene"]["id"] in {"quiet_road", "broken_axle"}


def test_the_preview_writes_nothing(tmp_path: Path) -> None:
    instance = _instance(3)
    before_clock = clock_to_minutes(world_clock(instance.world_state))
    before_state = json.dumps(ruleset_runtime.read_state(instance), sort_keys=True, default=str)
    before_world = json.dumps(instance.world_state, sort_keys=True, default=str)

    _preview(
        instance,
        _travel(environment="coastal_road", ref="event_table:harbor_road_events"),
        seed=2, tmp_path=tmp_path,
    )

    assert clock_to_minutes(world_clock(instance.world_state)) == before_clock
    assert json.dumps(ruleset_runtime.read_state(instance), sort_keys=True, default=str) == before_state
    assert json.dumps(instance.world_state, sort_keys=True, default=str) == before_world


def test_a_tier_no_band_covers_is_reported_not_hidden(tmp_path: Path) -> None:
    report = _preview(
        _instance(20),
        _travel(environment="coastal_road", ref="event_table:harbor_road_events"),
        seed=0, tmp_path=tmp_path,
    )

    assert report["ok"] is True
    assert [gap["code"] for gap in report["gaps"]] == ["no_applicable_tier"]
    # 没有可用的档位就没有行可掷：路照走，不伪造一场遭遇。
    assert report["halt"] is None


def test_a_missing_table_is_a_refusal_not_a_quiet_road(tmp_path: Path) -> None:
    report = _preview(
        _instance(3),
        _travel(environment="coastal_road", ref="event_table:nowhere"),
        tmp_path=tmp_path,
    )

    assert report["ok"] is False
    assert report["code"] == "event_table_unresolved"


def test_the_preview_costs_the_road_the_way_the_resolver_does(tmp_path: Path) -> None:
    # 预演不是"另一套算法算出来的差不多":它必须是同一个 plan。
    from src.rulesets.dnd2024.exploration.journey import resolve_travel

    instance = _instance(3)
    travel = _travel(environment="coastal_road", ref="event_table:harbor_road_events")
    intent = {
        "actor_id": "player:u1", "destination": "beacon",
        "transport": "foot", "pace": "normal", "submitted_by": "u1",
    }

    report = _preview(instance, travel, seed=0, tmp_path=tmp_path)
    plan = resolve_travel(instance, intent, travel_context(travel))

    assert report["route"]["minutes"] == plan.minutes
    assert report["route"]["segments"] == plan.segments
    assert report["route"]["route"] == list(plan.route)
    assert report["route"]["surfaces"] == list(plan.surfaces)


def test_the_preview_rolls_the_way_the_gate_does(tmp_path: Path) -> None:
    # 同样一把 seed 下,预演的掷段结果必须与直接调用 roll_leg 逐字相同。
    from src.rulesets.dnd2024.encounters.rhythm import encounter_trace, party_pulse
    from src.rulesets.dnd2024.exploration.event_tables import choose_event_table
    from src.rulesets.dnd2024.exploration.journey import party_sheets, resolve_travel, roll_leg

    instance = _instance(3)
    travel = _travel(environment="coastal_road", ref="event_table:harbor_road_events")
    intent = {
        "actor_id": "player:u1", "destination": "beacon",
        "transport": "foot", "pace": "normal", "submitted_by": "u1",
    }
    context = travel_context(travel)
    plan = resolve_travel(instance, intent, context)
    choice = choose_event_table(
        RUNTIME.load_bundle("en"), context, _content(tmp_path),
    )

    expected = roll_leg(
        party_pulse(party_sheets(instance)), encounter_trace({}), random.Random(3),
        segments=plan.segments, destination=plan.marker,
        table=choice.table, environment=choice.environment,
        start_minutes=plan.start_minutes, total_minutes=plan.minutes,
        nodes=plan.route, node_minutes=plan.node_minutes,
    )
    report = _preview(instance, travel, seed=3, tmp_path=tmp_path)

    assert report["rolled"] == expected.rolled
    assert report["triggered"] == expected.triggered
    assert report["halt"] == expected.halt
    assert report["scene_minutes"] == expected.scene_minutes
    assert report["world_ops"] == [dict(op) for op in expected.world_ops]
    assert report["trigger"] == expected.trigger


# ---------------------------------------------------------------------------
# 4. 真实旅程与预演走同一个选择器
# ---------------------------------------------------------------------------


def test_a_real_walk_opens_a_row_from_the_module_table() -> None:
    """走真路：停下来的那一场必须来自模组表，而不是内置表。

    闸门是否命中由骰子决定，所以按 seed 找一个真的停下来的走法；一直没停
    就是这张表根本没被掷到，那是失败，不是"这次路上很安静"。
    """

    RUNTIME.set_module_content_sources(
        lambda _instance: [(SOURCE, {"event_table": {"harbor_road_events": _table()}})]
    )
    try:
        for seed in range(20):
            instance = _instance(3, module=MODULE)
            result = ruleset_travel.commit_travel(
                instance, RUNTIME, {
                    "type": "exploration.travel", "actor_id": "player:u1",
                    "submitted_by": "u1", "destination": "beacon",
                    "expected_version": 0, "intent_id": "walk-1",
                },
                _Seeded(seed),
                _travel(environment="coastal_road", ref="event_table:harbor_road_events"),
            )
            assert result["ok"] is True, result
            assert actor_location_fact_key("u1") in (instance.world_state.get("facts") or {})
            halt = result["travel"]["halt"]
            if halt is not None:
                assert halt["scene"]["id"] in {"quiet_road", "broken_axle"}
                return
    finally:
        RUNTIME.set_module_content_sources(None)
    pytest.fail("no seed stopped the party on the module road")


def test_a_real_walk_with_a_broken_claim_moves_nothing(tmp_path: Path) -> None:
    instance = _instance(3, module=MODULE)
    before = clock_to_minutes(world_clock(instance.world_state))

    result = ruleset_travel.commit_travel(
        instance, RUNTIME, {
            "type": "exploration.travel", "actor_id": "player:u1",
            "submitted_by": "u1", "destination": "beacon",
            "expected_version": 0,
        },
        _Seeded(0),
        _travel(environment="coastal_road", ref="event_table:nowhere"),
    )

    assert result["ok"] is False
    assert "event_table_unresolved" in result["error"]
    assert clock_to_minutes(world_clock(instance.world_state)) == before


def test_the_runtime_hands_the_engine_a_lazy_chain() -> None:
    # 一次施法不该为一张它永远不会读的表付出建目录的代价。
    instance = _instance(1)
    content = journey_content(RUNTIME, instance)

    assert callable(content.catalog)
    assert callable(content.default_source)
