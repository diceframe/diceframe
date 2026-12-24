"""Party rest voting and per-character rest plans.

A party rest is a ballot: every eligible character answers ``agree``,
``agree_abstain`` or ``disagree``; a disagreement blocks confirmation.  An
agreeing character's own plan then runs on the shared world clock with its own
duration, and settles when the clock reaches ``ends_tick``.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.api import WebAPI
import src.webui.rest_plans as rest_plans
from src.webui.services import ruleset_rest
from tests.rulesets.test_dnd2024_character_lifecycle import professional_context  # noqa: F401
from tests.rulesets.test_dnd2024_rest_decision import (
    KEY,
    _both_submit,
    _clock,
    _party,
    _revision,
    _submit_body,
)

_ELF = "Rest Elf"


def _ballot(rest: str, operation: str, vote: str, revision: int = 0, **extra) -> dict:
    body: dict = {
        "rest": rest,
        "vote": vote,
        "confirm_elapsed_time": True,
        "expected_revision": revision,
        "operation_id": operation,
    }
    body.update(extra)
    return body


async def _vote(api, user_id: str, rest: str, vote: str, operation: str, **extra) -> dict:
    return await WebAPI.ruleset_rest_submit_live(
        api, KEY, user_id, _ballot(rest, operation, vote, **extra),
    )


async def _decide(api, operation: str, approve: bool = True) -> dict:
    return await WebAPI.ruleset_rest_decide(
        api, KEY, "gm", True, {"approve": approve, "operation_id": operation},
    )


def _plans(api, user_id: str = "gm") -> dict[str, dict]:
    response = WebAPI.ruleset_rest_options(api, KEY, user_id)
    assert response["ok"] is True
    return {row["user_id"]: row for row in response["rest_plans"]}


@pytest.mark.asyncio
async def test_disagreement_blocks_confirmation_until_withdrawn(
    professional_context,  # noqa: F811
) -> None:
    api, instance = _party(professional_context)
    before = _clock(instance)

    first = await _vote(api, "gm", "short", "agree", "vote-gm")
    assert first["ok"] is True and first["pending"] is True
    assert first["rest_session"]["status"] == "collecting"
    assert first["rest_session"]["ready_count"] == 1

    blocked = await _vote(api, "ally", "short", "disagree", "vote-ally-no")
    assert blocked["ok"] is True and blocked["pending"] is True
    # Everyone has voted, but a disagreement still blocks the confirmation.
    assert blocked["rest_session"]["status"] == "collecting"
    assert blocked["rest_session"]["ready_count"] == 2
    assert blocked["rest_session"]["active_count"] == 2
    assert blocked["rest_session"]["disagree_count"] == 1
    assert blocked["rest_session"]["blocked"] is True
    assert {row["user_id"]: row["vote"] for row in blocked["rest_session"]["participants"]} == {
        "gm": "agree", "ally": "disagree",
    }

    refused = await _decide(api, "decide-blocked")
    assert refused["ok"] is False
    assert refused["code"] == "REST_NOT_AWAITING_APPROVAL"
    assert _revision(instance, "gm") == 0 and _revision(instance, "ally") == 0
    assert _clock(instance) == before

    # Withdrawing the disagreement into "agree without joining" unlocks the vote.
    withdrawn = await _vote(api, "ally", "short", "agree_abstain", "vote-ally-abstain")
    assert withdrawn["ok"] is True
    assert withdrawn["awaiting_approval"] is True
    assert withdrawn["rest_session"]["status"] == "awaiting_approval"
    assert withdrawn["rest_session"]["agree_count"] == 1
    assert withdrawn["rest_session"]["abstain_count"] == 1
    assert withdrawn["rest_session"]["disagree_count"] == 0
    assert withdrawn["rest_session"]["duration_minutes"] == 60

    decided = await _decide(api, "decide-ok")
    assert decided["ok"] is True and decided["resolved"] is True
    assert decided["rest_session"]["status"] == "completed"
    # Only the agreeing voter rests; the abstainer keeps its sheet untouched.
    assert _revision(instance, "gm") == 1 and _revision(instance, "ally") == 0
    assert _clock(instance) == before + 60
    assert [row["user_id"] for row in decided["party_results"]] == ["gm"]
    plans = _plans(api, "ally")
    assert plans["gm"]["status"] == "completed"
    assert "ally" not in plans


@pytest.mark.asyncio
async def test_all_agree_without_joining_settles_nothing(
    professional_context,  # noqa: F811
) -> None:
    api, instance = _party(professional_context)
    before = _clock(instance)

    first = await _vote(api, "gm", "long", "agree_abstain", "abstain-gm")
    assert first["rest_session"]["status"] == "collecting"
    done = await _vote(api, "ally", "long", "agree_abstain", "abstain-ally")
    assert done["ok"] is True and done["resolved"] is True
    assert done["rest_session"]["status"] == "completed"
    assert done["rest_session"]["no_participants"] is True
    assert _revision(instance, "gm") == 0 and _revision(instance, "ally") == 0
    assert _clock(instance) == before
    assert rest_plans.saved_plans(instance) == {}

    refused = await _decide(api, "decide-nothing")
    assert refused["ok"] is False and refused["code"] == "REST_NOT_AWAITING_APPROVAL"

    # A completed no-participant ballot is not sticky: a new vote opens a new one.
    again = await _vote(api, "gm", "long", "agree", "new-gm")
    assert again["ok"] is True
    assert again["rest_session"]["status"] == "collecting"
    assert again["rest_session"]["ready_count"] == 1


@pytest.mark.asyncio
async def test_revoting_before_approval_reopens_and_reconfirms(
    professional_context,  # noqa: F811
) -> None:
    api, instance = _party(professional_context)
    before = _clock(instance)
    first = await _both_submit(api, instance, "short", tag="revote")
    assert first["rest_session"]["status"] == "awaiting_approval"

    blocked = await _vote(api, "ally", "short", "disagree", "revote-no")
    assert blocked["rest_session"]["status"] == "collecting"
    assert (await _decide(api, "revote-decide-blocked"))["code"] == "REST_NOT_AWAITING_APPROVAL"
    assert _clock(instance) == before

    reconfirmed = await _vote(api, "ally", "short", "agree", "revote-yes")
    assert reconfirmed["awaiting_approval"] is True
    assert reconfirmed["rest_session"]["status"] == "awaiting_approval"
    decided = await _decide(api, "revote-decide-ok")
    assert decided["ok"] is True and decided["resolved"] is True
    assert _revision(instance, "gm") == 1 and _revision(instance, "ally") == 1
    assert _clock(instance) == before + 60


@pytest.mark.asyncio
async def test_invalid_vote_and_character_already_resting_are_rejected(
    professional_context,  # noqa: F811
) -> None:
    api, instance = _party(professional_context)
    bad = await _vote(api, "gm", "short", "maybe", "bad-vote")
    assert bad["ok"] is False and bad["code"] == "INVALID_REST_VOTE"
    assert ruleset_runtime.read_state(instance).get("rest_session") in (None, {})

    # A paused plan still owns the character's rest progress.
    rest_plans.install_plans(instance, {"gm": {
        "user_id": "gm", "rest": "short", "status": "paused",
        "started_tick": _clock(instance), "ends_tick": None,
        "total_minutes": 60, "remaining_minutes": 30,
        "operation_id": "old-plan", "hit_dice": {}, "options": {},
    }})
    busy = await _vote(api, "gm", "short", "agree", "busy-gm")
    assert busy["ok"] is False and busy["code"] == "REST_ALREADY_RESTING"
    # Abstaining or disagreeing never claims the rest plan.
    abstain = await _vote(api, "gm", "short", "agree_abstain", "busy-gm-abstain")
    assert abstain["ok"] is True


def _elf_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    original = Dnd2024Runtime.rest_duration_minutes

    def duration(self: Dnd2024Runtime, rest: str, character: dict | None = None) -> int:
        if rest == "long" and isinstance(character, dict) and character.get("character_name") == _ELF:
            return 240
        return original(self, rest, character)

    monkeypatch.setattr(Dnd2024Runtime, "rest_duration_minutes", duration)


@pytest.mark.asyncio
async def test_mixed_durations_stop_at_the_first_due_rest_and_settle_the_rest_later(
    professional_context,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _elf_duration(monkeypatch)
    api, instance = _party(professional_context)
    instance.get_character_sheet("gm")["character_name"] = _ELF
    before = _clock(instance)

    await _both_submit(api, instance, "long", tag="mixed")
    first = await _decide(api, "mixed-decide")
    assert first["ok"] is True and first["resolved"] is True
    # The clock stops at the earliest due rest (the elf's 4 hours), not 8 hours.
    assert first["duration_minutes"] == 240
    assert _clock(instance) == before + 240
    assert _revision(instance, "gm") == 1 and _revision(instance, "ally") == 0
    plans = _plans(api, "ally")
    assert plans["gm"]["status"] == "completed"
    assert plans["ally"]["status"] == "active"
    assert plans["ally"]["remaining_minutes"] == 240

    saved = rest_plans.saved_plans(instance)
    assert saved["gm"]["ends_tick"] == before + 240
    assert saved["ally"]["ends_tick"] == before + 480

    # The next 4 hours belong to whoever advances the clock; the remaining
    # character's plan settles then, without any further approval.
    ruleset_rest._advance_rest_time(api._live_ruleset_rest_dependencies, instance, 240)
    assert _clock(instance) == before + 480
    assert _revision(instance, "gm") == 1 and _revision(instance, "ally") == 1
    assert _plans(api, "ally")["ally"]["status"] == "completed"


@pytest.mark.asyncio
async def test_party_ballot_rejects_fractional_hit_die_counts(
    professional_context,  # noqa: F811
) -> None:
    api, instance = _party(professional_context)
    sheet = instance.get_character_sheet("gm")
    die = next(iter(sheet["ruleset_character"]["resources"]["hit_dice"]))

    response = await _vote(
        api, "gm", "short", "agree", "fractional-dice", hit_dice={die: 0.5},
    )

    assert response["ok"] is False
    assert _revision(instance, "gm") == 0


@pytest.mark.asyncio
async def test_interrupted_plan_keeps_remaining_time_and_can_resume(
    professional_context,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _elf_duration(monkeypatch)
    api, instance = _party(professional_context)
    instance.get_character_sheet("gm")["character_name"] = _ELF
    before = _clock(instance)

    await _both_submit(api, instance, "long", tag="pause")
    assert (await _decide(api, "pause-decide"))["ok"] is True
    assert _clock(instance) == before + 240

    paused = rest_plans.pause_plan(instance, "ally")
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["remaining_minutes"] == 240
    assert paused["ends_tick"] is None

    ruleset_rest._advance_rest_time(api._live_ruleset_rest_dependencies, instance, 240)
    assert _clock(instance) == before + 480
    assert _revision(instance, "ally") == 0
    assert rest_plans.saved_plans(instance)["ally"]["status"] == "paused"

    resumed = rest_plans.resume_plan(instance, "ally")
    assert resumed is not None
    assert resumed["status"] == "active"
    assert resumed["ends_tick"] == before + 720
    ruleset_rest._advance_rest_time(api._live_ruleset_rest_dependencies, instance, 240)
    assert _clock(instance) == before + 720
    assert _revision(instance, "ally") == 1
    assert _plans(api, "ally")["ally"]["status"] == "completed"


@pytest.mark.asyncio
async def test_departed_and_zero_hp_characters_are_not_ballot_voters(
    professional_context,  # noqa: F811
) -> None:
    api, instance = _party(professional_context)
    instance.away_players.add("ally")
    before = _clock(instance)
    first = await _vote(api, "gm", "short", "agree", "solo-vote")
    # Only the present character is required, so one ballot is already complete.
    assert first["awaiting_approval"] is True
    assert [row["user_id"] for row in first["rest_session"]["participants"]] == ["gm"]
    decided = await _decide(api, "solo-decide")
    assert decided["ok"] is True and decided["resolved"] is True
    assert _clock(instance) == before + 60
    assert _revision(instance, "gm") == 1 and _revision(instance, "ally") == 0


@pytest.mark.asyncio
async def test_pause_and_resume_live_rest_services(
    professional_context,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _elf_duration(monkeypatch)
    api, instance = _party(professional_context)
    instance.get_character_sheet("gm")["character_name"] = _ELF
    before = _clock(instance)

    await _both_submit(api, instance, "long", tag="svc")
    assert (await _decide(api, "svc-decide"))["ok"] is True
    assert _clock(instance) == before + 240

    deps = api._live_ruleset_rest_dependencies
    paused = await ruleset_rest.pause_live_rest(deps, KEY, "ally")
    assert paused["ok"] is True
    assert paused["rest_plan"]["status"] == "paused"
    assert paused["rest_plan"]["remaining_minutes"] == 240
    ally_row = next(row for row in paused["rest_plans"] if row["user_id"] == "ally")
    assert ally_row == {
        "user_id": "ally",
        "character_name": "Second Hero",
        "rest": "long",
        "status": "paused",
        "started_clock": ally_row["started_clock"],
        "ends_clock": None,
        "remaining_minutes": 240,
        "error": "",
    }

    resumed = await ruleset_rest.resume_live_rest(deps, KEY, "ally")
    assert resumed["ok"] is True
    assert resumed["rest_plan"]["status"] == "active"
    assert resumed["rest_plan"]["ends_tick"] == before + 480

    # A completed plan is not pauseable.
    closed = await ruleset_rest.pause_live_rest(deps, KEY, "gm")
    assert closed["ok"] is False and closed["code"] == "REST_PLAN_NOT_ACTIVE"


@pytest.mark.asyncio
async def test_party_long_rest_plan_registers_transfer_for_each_participant(
    professional_context,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[tuple[str, str, bool, str]] = []
    original = Dnd2024Runtime.register_long_rest_heroic_inspiration_transfer

    def spy(
        self: Dnd2024Runtime, instance, user_id: str, character: dict,
        rest: str, operation_id: str,
    ):
        flag = ((character or {}).get("ruleset_character") or {}).get("heroic_inspiration")
        called.append((
            user_id, rest, bool(isinstance(flag, dict) and flag.get("granted") is True), operation_id,
        ))
        return original(self, instance, user_id, character, rest, operation_id)

    monkeypatch.setattr(
        Dnd2024Runtime, "register_long_rest_heroic_inspiration_transfer", spy,
    )
    api, instance = _party(professional_context)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["heroic_inspiration"] = {
        "granted": True, "source": "species:human:resourceful",
    }
    instance.set_character_sheet("gm", sheet)
    await _both_submit(api, instance, "long", tag="plan-transfer")
    decided = await _decide(api, "plan-transfer-decide")
    assert decided["ok"] is True and decided["resolved"] is True
    # The plan path still hands every settled long rest its pre-rest character
    # (with the held inspiration) and its own operation id to the transfer hook.
    assert called == [
        ("ally", "long", False, "plan-transfer-ally"),
        ("gm", "long", True, "plan-transfer-gm"),
    ]
