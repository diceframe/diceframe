"""Work Order 06 tests: authoring static diagnostics (R14, R15) and second original case (R16)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.adventures.investigation_validator import validate_investigation_package
from src.engine.game_instance import GameInstance, GameState
from src.engine.investigation_projection import prepare_translation_payload
from src.engine.modules import investigation, progression_state, round_safety
from src.engine.round_snapshots import snapshot_players
from src.rules.rule_system import RuleSystem
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.coc7 import COC7_RUNTIME_ID, Coc7AdvancedRuntime


def test_step06_r14_legacy_packages_pass_and_unknown_required_capability_fails_closed():
    # Plain legacy package without investigation block passes cleanly.
    plain = {"id": "old_module", "title": "Old Village", "nodes": []}
    res_plain = validate_investigation_package(plain)
    assert res_plain == {"ok": True, "errors": [], "warnings": []}

    # Package requiring an unknown future capability is rejected before play/publish.
    future = {
        "id": "future_module",
        "required_capabilities": ["core:investigation.v1", "future:psychic_network.v9"],
    }
    res_future = validate_investigation_package(future)
    assert res_future["ok"] is False
    assert res_future["errors"][0]["code"] == "UNSUPPORTED_REQUIRED_CAPABILITY"
    assert res_future["errors"][0]["capability"] == "future:psychic_network.v9"


def test_step06_r15_shared_bottleneck_detection_and_severity_grading():
    # Two witnesses both support "culprit_identity", but BOTH require passing through the SAME locked door!
    pkg = {
        "id": "locked_manor",
        "required_capabilities": ["core:investigation.v1"],
        "investigation": {
            "required_hypotheses": ["culprit_identity"],
            "catalog": {
                "iron_door": {
                    "item_id": "iron_door",
                    "visibility": "recipient_only",
                    "facets": {
                        "unlocked": {"facet_id": "unlocked", "label": "Unlocked Door", "text": "Door opened."},
                    },
                },
                "witness_guard": {
                    "item_id": "witness_guard",
                    "visibility": "recipient_only",
                    "facets": {
                        "statement": {
                            "facet_id": "statement",
                            "prerequisite_facets": ["iron_door:unlocked"],
                            "supports_hypotheses": ["culprit_identity"],
                        },
                    },
                },
                "witness_clerk": {
                    "item_id": "witness_clerk",
                    "visibility": "recipient_only",
                    "facets": {
                        "statement": {
                            "facet_id": "statement",
                            "prerequisite_facets": ["iron_door:unlocked"],
                            "supports_hypotheses": ["culprit_identity"],
                        },
                    },
                },
                "optional_diary": {
                    "item_id": "optional_diary",
                    "visibility": "recipient_only",
                    "facets": {
                        "margin_note": {
                            "facet_id": "margin_note",
                            "optional": True,
                            "prerequisite_facets": ["deleted_item:missing_page"],
                        },
                    },
                },
            },
        },
    }
    report = validate_investigation_package(pkg)
    # Optional dead-end & shared bottleneck are warnings, not blocking errors.
    assert report["ok"] is True
    warning_codes = {w["code"] for w in report["warnings"]}
    assert "SHARED_BOTTLENECK_DEPENDENCY" in warning_codes
    assert "OPTIONAL_DEAD_END" in warning_codes
    bottleneck = next(w for w in report["warnings"] if w["code"] == "SHARED_BOTTLENECK_DEPENDENCY")
    assert bottleneck["shared_prerequisites"] == ["iron_door:unlocked"]
    assert bottleneck["supporters"] == ["witness_clerk:statement", "witness_guard:statement"]

    # Non-developer fixes the bottleneck by letting witness_clerk be questioned outside without iron_door.
    pkg["investigation"]["catalog"]["witness_clerk"]["facets"]["statement"]["prerequisite_facets"] = []
    fixed = validate_investigation_package(pkg)
    assert not any(w["code"] == "SHARED_BOTTLENECK_DEPENDENCY" for w in fixed["warnings"])

    # Mandatory prerequisite cycle / unreachable required hypothesis MUST be blocking errors.
    broken = {
        "id": "broken_case",
        "investigation": {
            "required_hypotheses": ["core_truth"],
            "catalog": {
                "a": {"facets": {"f1": {"prerequisite_facets": ["b:f1"], "supports_hypotheses": ["core_truth"]}}},
                "b": {"facets": {"f1": {"prerequisite_facets": ["a:f1"]}}},
            },
        },
    }
    broken_report = validate_investigation_package(broken)
    assert broken_report["ok"] is False
    error_codes = {e["code"] for e in broken_report["errors"]}
    assert "PREREQUISITE_CYCLE" in error_codes
    assert "UNREACHABLE_REQUIRED_HYPOTHESIS" in error_codes


@pytest.mark.asyncio
async def test_step06_r16_second_original_case_polar_station_1983_runs_with_zero_engine_changes():
    """Completely different era (1983 Antarctica), cast, language (ja/en), and items — zero engine special cases."""
    polar_canary = "POLAR-1983-CORE-SAMPLE-X4"
    polar_package = {
        "id": "polar_station_1983",
        "required_capabilities": ["core:investigation.v1", "coc7:advanced.v1"],
        "investigation": {
            "required_hypotheses": ["altered_core_sample"],
            "catalog": {
                "radio_log": {
                    "item_id": "radio_log",
                    "title": "極地無線日誌 1983-07",
                    "source_location": "radio_shack",
                    "visibility": "public",
                    "facets": {
                        "blackout_notice": {
                            "facet_id": "blackout_notice",
                            "label": "通信途絶記録",
                            "text": "21:00 より吹雪のため外部通信が遮断。",
                            "requires_action": False,
                            "requires_check": False,
                        },
                    },
                },
                "sample_vial": {
                    "item_id": "sample_vial",
                    "title": "氷床コア標本 #4",
                    "source_location": "cold_lab",
                    "visibility": "recipient_only",
                    "facets": {
                        "outer_seal": {
                            "facet_id": "outer_seal",
                            "label": "外封ラベル",
                            "text": "7月14日採取と記されているが、封蝋が二度溶かされている。",
                            "requires_action": True,
                            "required_action_tag": "examine_freezer",
                            "requires_check": False,
                            "supports_hypotheses": ["altered_core_sample"],
                        },
                        "etched_base": {
                            "facet_id": "etched_base",
                            "label": "底面刻印",
                            "text": f"顕微鏡下の刻印: {polar_canary}",
                            "requires_action": True,
                            "required_action_tag": "microscope_scan",
                            "prerequisite_facets": ["sample_vial:outer_seal"],
                            "requires_check": True,
                            "required_skill": "science_geology",
                            "required_difficulty": "hard",
                            "required_verdict_rank": 2,
                            "supports_hypotheses": ["altered_core_sample"],
                        },
                    },
                },
                "barometer_chart": {
                    "item_id": "barometer_chart",
                    "title": "自記気圧計チャート",
                    "source_location": "weather_deck",
                    "visibility": "recipient_only",
                    "facets": {
                        "pressure_spike": {
                            "facet_id": "pressure_spike",
                            "label": "気圧異常",
                            "text": "冷凍庫の搬入時刻と一致するドア開放の気圧低下。",
                            "requires_action": True,
                            "required_action_tag": "read_barometer",
                            "requires_check": False,
                            "supports_hypotheses": ["altered_core_sample"],
                        },
                    },
                },
            },
        },
    }

    # 1) Authoring validator passes when host supplies registered runtime capabilities.
    validation = validate_investigation_package(
        polar_package,
        supported_capabilities={"core:adventure.v2", "core:investigation.v1", "coc7:advanced.v1"},
    )
    assert validation["ok"] is True
    assert validation["errors"] == []
    assert validation["warnings"] == []

    # 2) Run full discovery + Hard check + Luck spend + copy sharing + bilingual projection on real runtime.
    root = Path(__file__).resolve().parents[1]
    rule = RuleSystem(json.loads((root / "templates" / "rules" / "freeform_coc.json").read_text(encoding="utf-8")))
    runtime = build_default_ruleset_registry().get(COC7_RUNTIME_ID)
    assert isinstance(runtime, Coc7AdvancedRuntime)

    players = {
        "dr_takahashi": {
            "user_id": "dr_takahashi",
            "character_name": "高橋博士",
            "control_mode": "human",
            "character_sheet": {
                "character_id": "char_takahashi",
                "luck": 60,
                "max_luck": 99,
                "resources": {"luck": {"current": 60, "max": 99}},
                "skills": [{"name": "地質学", "key": "science_geology", "value": 50}],
            },
        },
        "eng_morales": {
            "user_id": "eng_morales",
            "character_name": "Engineer Morales",
            "control_mode": "human",
            "character_sheet": {
                "character_id": "char_morales",
                "luck": 45,
                "max_luck": 99,
                "resources": {"luck": {"current": 45, "max": 99}},
                "skills": [{"name": "Mechanical Repair", "key": "mech_repair", "value": 65}],
            },
        },
    }
    inst = GameInstance(
        game_key=("test", "polar_1983"),
        rule_id="coc7_advanced",
        world_name="Polar Station 1983",
        state=GameState.ACTIVE_ACTION,
        players=players,
        gm_uid="keeper",
        language="ja",
    )
    runtime.bind_game(inst, rule, locale="ja")
    investigation.register_catalog(inst, polar_package["investigation"]["catalog"])
    progression_state.set_round_value(inst, 1)
    inst.begin_round_processing()
    round_safety.capture_players(inst, snapshot_players(inst))
    inst.capture_round_entity_snapshot()
    inst.state = GameState.ACTIVE_JUDGMENT

    # Takahashi inspects freezer (outer_seal) -> Hard Geology (50 -> 25), rolls 40, spends 15 Luck -> etched_base!
    assert investigation.grant_evidence_facet(
        inst, item_id="sample_vial", facet_id="outer_seal",
        recipient_uid="dr_takahashi", action_tag="examine_freezer",
    )["ok"] is True
    runtime.stage_skill_check(
        inst, rule, actor_uid="dr_takahashi", skill_key="science_geology",
        difficulty="hard", roll_value=40, check_id="chk-polar-geo",
        action_id="act-scan", target_ref="sample_vial:etched_base",
    )
    decided = await runtime.decide_post_roll(
        inst, rule, check_id="chk-polar-geo", actor_uid="dr_takahashi", decision="spend_luck",
    )
    assert decided["ok"] is True
    assert inst.get_character_sheet("dr_takahashi")["luck"] == 45
    assert investigation.grant_evidence_facet(
        inst, item_id="sample_vial", facet_id="etched_base",
        recipient_uid="dr_takahashi", action_tag="microscope_scan", resolution_ref=decided["resolution"],
    )["ok"] is True

    # Share outer_seal only with Morales; Morales checks barometer_chart independently.
    assert investigation.share_evidence_copy(
        inst, sender_uid="dr_takahashi", recipient_uid="eng_morales",
        item_id="sample_vial", facet_ids=["outer_seal"],
    )["ok"] is True
    assert investigation.grant_evidence_facet(
        inst, item_id="barometer_chart", facet_id="pressure_spike",
        recipient_uid="eng_morales", action_tag="read_barometer",
    )["ok"] is True

    morales_en = prepare_translation_payload(inst, "eng_morales", target_locale="en")
    assert polar_canary not in json.dumps(morales_en)
    assert [(e["item_id"], e["facet_id"]) for e in morales_en["entries"]] == [
        ("sample_vial", "outer_seal"),
        ("barometer_chart", "pressure_spike"),
    ]

    # 3) Zero sample IDs hardcoded anywhere in production src/.
    src_root = root / "src"
    sample_ids = ("ticket_stub_17", "notice_suspension", "boatman_statement", "channel_log", "sample_vial")
    for py_file in src_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8", errors="ignore")
        for sample_id in sample_ids:
            assert sample_id not in text, f"sample ID {sample_id} leaked into production file {py_file}"
