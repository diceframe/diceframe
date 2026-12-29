"""Ruleset-owned agent tools.

A ruleset's tools live under one domain derived from its runtime id, and the
registry keeps that mapping explicitly: runtime ids contain a colon
(``core:dnd2024``) while action sources and domains only allow
``[a-z0-9_-]``.  Nothing here parses a domain back into a runtime id — the
composition root records ``source -> runtime_id`` when it registers the source.

This module holds no mechanics.  Each tool turns agent arguments into the same
structured intent the table-facing path submits, so validation, dice, events
and state mutation stay in one authoritative pipeline.

This module also does not decide *which* runtime gets which builder: naming a
concrete ruleset id is only legal in the composition root
(``scripts/architecture_fitness.py`` keeps it that way), so the mapping lives
next to the runtime opt-in list in ``webui/api.py`` and the builders here are
plain callables.
"""
from __future__ import annotations

import inspect
import hashlib
import re
import uuid
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable

from src.application_actions import ApplicationAction
from src.engine.modules import ruleset_runtime
from src.localization.messages import t
from src.webui.services._common import is_game_gm

#: Cover levels a GM may declare, in ascending order (SRD 5.2.1).
COVER_LEVELS = ('none', 'half', 'three_quarters', 'total')
#: Duration markers a GM-declared condition may carry.  They are *engine*
#: markers, not free text: a marker the engine cannot honour would neither
#: expire nor be cleared when combat ends, so it is refused rather than stored.
#: Importing the ruleset's constant here would cross the concrete-ruleset
#: boundary, so the list is mirrored and a ruleset-side test holds the two
#: equal (`tests/rulesets/test_dnd2024_gm_condition_tool.py`).
CONDITION_DURATIONS = ('combat', 'actor_turn_start', 'target_turn_start', 'target_turn_end')
#: Door states a GM may set, mirrored from the ruleset's ``DOOR_STATES`` for
#: the same boundary reason as ``CONDITION_DURATIONS``; a ruleset-side test
#: holds the two equal.
DOOR_STATES = ('closed', 'open', 'locked')
#: Surface contacts a GM may declare, mirrored from the ruleset's
#: ``SURFACE_CONTACTS`` for the same boundary reason; a ruleset-side test holds
#: the two equal.  ``none`` clears a previous declaration.
SURFACE_CONTACTS = ('stone', 'air', 'other', 'none')
#: Scene fact kinds a GM may set out of combat, mirrored from the ruleset's
#: ``facts_schema.FACT_KINDS`` for the same boundary reason; a ruleset-side
#: test holds the two equal.
SCENE_FACT_KINDS = (
    'ambient_light', 'light_sources', 'discovery_dc', 'special_senses',
    'object_effects', 'area_effects',
)

#: Maximum GM-declared corpse age, in minutes.
DEATH_TIME_MAX_MINUTES = 525_600_000

RULESET_DOMAIN_PREFIX = 'ruleset-'
#: `register_source()` and `ApplicationAction.domain` both cap at 40 chars and
#: only accept `[a-z0-9_-]`.
_MAX_IDENTIFIER = 40


def ruleset_slug(runtime_id: str) -> str:
    """A stable, contract-legal identifier for one runtime id."""

    return re.sub(r'[^a-z0-9]+', '-', str(runtime_id).lower()).strip('-')


def ruleset_domain(runtime_id: str) -> str:
    return _bounded_identifier(RULESET_DOMAIN_PREFIX, runtime_id, ruleset_slug(runtime_id))


def ruleset_source_name(runtime_id: str) -> str:
    slug = ruleset_slug(runtime_id).replace('-', '_')
    return _bounded_identifier('ruleset_', runtime_id, slug)


def _bounded_identifier(prefix: str, runtime_id: str, slug: str) -> str:
    """Keep registry identifiers legal without collapsing long runtime ids."""

    base = prefix + slug
    if len(base) <= _MAX_IDENTIFIER:
        return base
    digest = hashlib.sha256(str(runtime_id).encode('utf-8')).hexdigest()[:8]
    budget = _MAX_IDENTIFIER - len(prefix) - len(digest) - 1
    return f"{prefix}{slug[:max(1, budget)]}-{digest}"


@dataclass(frozen=True)
class RulesetToolDependencies:
    """Owner seams a ruleset tool needs; never the WebAPI facade."""

    get_game: Callable[[str], Any]
    viewer_for: Callable[[Any, str], Any]
    submit_ruleset_intent: Callable[[str, str, bool, dict], Any] | None = None
    #: The states this game's ruleset lets a GM hand out, read from the same
    #: projection the human GM panel uses.  ``None`` means the runtime offers
    #: no such list, which makes "apply" unavailable but leaves "remove" alone.
    condition_catalog: Callable[[Any], list[dict]] | None = None


def _digest(value: Any) -> str:
    from src.application_actions import _digest as action_digest

    return action_digest(value)


async def _call(callback: Callable, *args: Any, **kwargs: Any) -> Any:
    result = callback(*args, **kwargs)
    return await result if inspect.isawaitable(result) else result


def _game(deps: RulesetToolDependencies, args: dict, owner: str) -> tuple[Any, Any]:
    game = deps.get_game(args['game_key'])
    if game is None:
        raise ValueError('Game does not exist')
    return game, deps.viewer_for(game, owner)


def _ruleset_state(game: Any) -> dict:
    modules = getattr(game, 'modules', {}) or {}
    slot = modules.get('ruleset_runtime') if isinstance(modules, dict) else None
    state = slot.get('state') if isinstance(slot, dict) else None
    return state if isinstance(state, dict) else {}


def _targetable_actors(game: Any) -> list[dict]:
    """Combat actors a GM declaration can name, in stable order.

    Cover, condition, and surface validation accept only players and enemies,
    so companions are deliberately absent here: offering a value the validator
    will reject would turn one clean retry into two.
    """

    rows: list[dict] = []
    for uid in sorted(getattr(game, 'players', {}) or {}):
        player = (getattr(game, 'players', {}) or {}).get(uid) or {}
        rows.append({
            'actor_id': f'player:{uid}',
            'name': str(player.get('character_name') or uid),
            'kind': 'player',
        })
    combat = _ruleset_state(game).get('combat') or {}
    for enemy_id in sorted(combat.get('enemies') or {}):
        enemy = (combat.get('enemies') or {}).get(enemy_id) or {}
        rows.append({
            'actor_id': f'enemy:{enemy_id}',
            'name': str(enemy.get('name') or enemy_id),
            'kind': 'enemy',
        })
    return rows


def _set_cover_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'target_id': {'type': 'string', 'maxLength': 120},
            'level': {'type': 'string', 'enum': list(COVER_LEVELS)},
        },
        'required': ['game_key', 'run_id', 'target_id', 'level'],
        'additionalProperties': False,
    }


def _set_door_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'wall_id': {'type': 'string', 'maxLength': 120},
            'state': {'type': 'string', 'enum': list(DOOR_STATES)},
        },
        'required': ['game_key', 'run_id', 'wall_id', 'state'],
        'additionalProperties': False,
    }


def _set_surface_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'target_id': {'type': 'string', 'maxLength': 120},
            'surface': {'type': 'string', 'enum': list(SURFACE_CONTACTS)},
        },
        'required': ['game_key', 'run_id', 'target_id', 'surface'],
        'additionalProperties': False,
    }


def _scene_fact_props() -> dict:
    return {
        'game_key': {'type': 'string', 'maxLength': 200},
        'run_id': {'type': 'string', 'maxLength': 120},
        'scene_id': {'type': 'string', 'maxLength': 120},
    }


def _set_scene_fact_schema() -> dict:
    props = _scene_fact_props()
    props['label'] = {'type': 'string', 'maxLength': 200}
    props['fact'] = {
        'type': 'object',
        'properties': {'kind': {'type': 'string', 'enum': list(SCENE_FACT_KINDS)}},
        'required': ['kind'],
        'additionalProperties': True,
    }
    return {
        'type': 'object',
        'properties': props,
        'required': ['game_key', 'run_id', 'fact'],
        'additionalProperties': False,
    }


def _clear_scene_fact_schema() -> dict:
    props = _scene_fact_props()
    props['fact_kind'] = {'type': 'string', 'enum': list(SCENE_FACT_KINDS)}
    props['fact_id'] = {'type': 'string', 'maxLength': 160}
    props['reason'] = {'type': 'string', 'maxLength': 200}
    return {
        'type': 'object',
        'properties': props,
        'required': ['game_key', 'run_id', 'fact_kind'],
        'additionalProperties': False,
    }


def _resolve_spell_adjudication_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'adjudication_id': {'type': 'string', 'maxLength': 120, 'minLength': 1},
            'text': {'type': 'string', 'maxLength': 2000},
        },
        'required': ['game_key', 'run_id', 'adjudication_id'],
        'additionalProperties': False,
    }


def _override_spell_cast_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'actor_id': {'type': 'string', 'maxLength': 120},
            'spell_ref': {'type': 'string', 'maxLength': 120},
            'slot_level': {'type': 'integer', 'minimum': 0, 'maximum': 9},
            'ritual': {'type': 'boolean'},
            'reason': {'type': 'string', 'maxLength': 200, 'minLength': 1},
        },
        'required': ['game_key', 'run_id', 'actor_id', 'spell_ref', 'reason'],
        'additionalProperties': False,
    }


def _set_world_effect_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'world_effect': {
                'type': 'object',
                'properties': {
                    'effect': {'type': 'string', 'maxLength': 64},
                    'visibility': {'type': 'string', 'enum': ['public', 'gm']},
                    'actor_id': {'type': 'string', 'maxLength': 120},
                    'slot_level': {'type': 'integer', 'minimum': 1, 'maximum': 9},
                    'label': {'type': 'string', 'maxLength': 80},
                    'duration_minutes': {
                        'type': 'integer', 'minimum': 1, 'maximum': 527040,
                    },
                    'detail': {
                        'type': 'object',
                        'additionalProperties': True,
                        'maxProperties': 16,
                    },
                },
                'required': ['effect'],
                'additionalProperties': False,
            },
        },
        'required': ['game_key', 'run_id', 'world_effect'],
        'additionalProperties': False,
    }


def _clear_world_effect_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'effect_id': {'type': 'string', 'maxLength': 160, 'minLength': 1},
        },
        'required': ['game_key', 'run_id', 'effect_id'],
        'additionalProperties': False,
    }


def _active_world_effects(game: Any) -> list[dict]:
    records = _ruleset_state(game).get('world_effects') or {}
    if not isinstance(records, dict):
        return []
    rows: list[dict] = []
    for effect_id, record in records.items():
        if not isinstance(record, dict):
            continue
        if str(record.get('status') or '') != 'active':
            continue
        rows.append({
            'effect_id': str(record.get('effect_id') or effect_id),
            'effect': str(record.get('effect') or ''),
            'spell_ref': str(record.get('spell_ref') or ''),
            'visibility': str(record.get('visibility') or 'public'),
        })
    return rows


def _player_actors(game: Any) -> list[dict]:
    players = getattr(game, 'players', {}) or {}
    return [
        {
            'actor_id': f'player:{uid}',
            'name': str((players.get(uid) or {}).get('character_name') or uid),
        }
        for uid in sorted(players)
    ]


def _pending_adjudications(game: Any) -> list[dict]:
    """Pending spell adjudications a GM may answer, as a model-facing summary."""

    records = _ruleset_state(game).get('adjudications') or {}
    rows: list[dict] = []
    for record in records.values() if isinstance(records, dict) else ():
        if not isinstance(record, dict) or str(record.get('status') or '') != 'pending':
            continue
        rows.append({
            'adjudication_id': str(record.get('adjudication_id') or ''),
            'actor_id': str(record.get('actor_id') or ''),
            'spell_ref': str(record.get('spell_ref') or ''),
            'slot_level': int(record.get('slot_level') or 0),
            'declarations': deepcopy(record.get('declarations') or []),
            'auto_facts': deepcopy(record.get('auto_facts') or []),
            'material_check': str(record.get('material_check') or 'ok'),
            'branch': str(record.get('branch') or ''),
            'request_text': str(record.get('request_text') or ''),
            'created_at_minute': int(record.get('created_at_minute') or 0),
        })
    return rows


def _board_doors(combat: dict) -> list[dict]:
    """Every door on the board, with the state currently in force.

    A door is picked by the identity the scene gave it, never by its four
    coordinates (a GM who drags an endpoint would silently re-address it).
    The frozen board and the combat's overlay are two layers of one answer,
    so they are joined here rather than making the model add them up.
    """

    board = combat.get('board')
    walls = board.get('walls') if isinstance(board, dict) else None
    changed = combat.get('doors')
    changed = changed if isinstance(changed, dict) else {}
    rows: list[dict] = []
    for wall in walls or []:
        if not isinstance(wall, dict) or not wall.get('door'):
            continue
        wall_id = str(wall.get('id') or '')
        if not wall_id:
            continue
        rows.append({
            'wall_id': wall_id,
            'state': str(changed.get(wall_id) or wall.get('door_state') or 'closed'),
        })
    return rows


def _set_condition_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'target_id': {'type': 'string', 'maxLength': 120},
            'condition': {'type': 'string', 'maxLength': 80, 'minLength': 1},
            'action': {'type': 'string', 'enum': ['apply', 'remove']},
            'duration': {'type': 'string', 'enum': list(CONDITION_DURATIONS)},
        },
        'required': ['game_key', 'run_id', 'target_id', 'condition', 'action'],
        'additionalProperties': False,
    }

def _condition_catalog(deps: RulesetToolDependencies, game: Any) -> list[dict]:
    """The states a GM may hand out, cut down to what a model needs to choose.

    The ruleset keeps the mechanical flags and the source binding; a tool only
    needs identity and rules text.  Reading the same projection the GM panel
    reads is what keeps the two lists from drifting.
    """

    reader = deps.condition_catalog
    if reader is None:
        return []
    rows = reader(game) or []
    return [
        {
            'id': str(row.get('id') or ''),
            'name': str(row.get('name') or row.get('id') or ''),
            'summary': str(row.get('summary') or ''),
        }
        for row in rows
        if isinstance(row, dict) and row.get('id')
    ]


def _state_guard(deps: RulesetToolDependencies):
    """Digest of the rule state a declaration is about to change."""

    def guard(args: dict, owner: str) -> str:
        game, viewer = _game(deps, args, owner)
        return _digest({
            'run_id': game.run_id,
            'ruleset_state': deepcopy(_ruleset_state(game)),
            'viewer_uid': getattr(viewer, 'uid', ''),
        })

    return guard


def _set_death_time_schema() -> dict:
    return {
        'type': 'object',
        'properties': {
            'game_key': {'type': 'string', 'maxLength': 200},
            'run_id': {'type': 'string', 'maxLength': 120},
            'target_id': {'type': 'string', 'maxLength': 120},
            'dead_minutes': {
                'type': 'integer', 'minimum': 0, 'maximum': DEATH_TIME_MAX_MINUTES,
            },
            'note': {'type': 'string', 'maxLength': 200, 'minLength': 1},
        },
        'required': ['game_key', 'run_id', 'target_id', 'dead_minutes'],
        'additionalProperties': False,
    }


def _death_time_rows(game: Any) -> list[dict]:
    """Dead players with what the GM projection says about their death time."""

    rows: list[dict] = []
    players = getattr(game, 'players', {}) or {}
    getter = getattr(game, 'get_character_sheet', None)
    for uid in sorted(players):
        sheet = None
        if callable(getter):
            try:
                sheet = getter(uid)
            except Exception:  # noqa: BLE001 - a missing sheet is simply not listed
                sheet = None
        if not isinstance(sheet, dict):
            sheet = (players.get(uid) or {}).get('character_sheet')
        if not isinstance(sheet, dict):
            continue
        canonical = sheet.get('ruleset_character')
        canonical = canonical if isinstance(canonical, dict) else sheet
        conditions = canonical.get('conditions')
        dead = conditions.get('dead') if isinstance(conditions, dict) else None
        if not isinstance(dead, dict):
            continue
        died_at = dead.get('died_at')
        known = isinstance(died_at, int) and not isinstance(died_at, bool)
        rows.append({
            'target_id': f'player:{uid}',
            'name': str((players.get(uid) or {}).get('character_name') or uid),
            'known': known,
            'died_at': died_at if known else None,
        })
    return rows


def dnd2024_tools(
    deps: RulesetToolDependencies, runtime_id: str,
) -> tuple[ApplicationAction, ...]:
    """This ruleset's agent tools, or none when it cannot submit intents."""

    if deps.submit_ruleset_intent is None:
        return ()
    submitter = deps.submit_ruleset_intent

    domain = ruleset_domain(runtime_id)
    guard = _state_guard(deps)

    async def set_cover(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        # GM 身份从这一局推导，不从 viewer 借：会话 owner 的 viewer 是"能看到
        # 全部"的投影，玩家会话的 kind 也是 gm（GAP-59）。
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.cover_gm_only"),
            }
        # 兜底：目标或阶段不对时，把"现在能填什么"直接回给模型，而不是让它
        # 对着一条校验错误猜 id 的写法。两条都在提交意图之前判，所以失败的
        # 调用不会留下任何事件。
        combat = _ruleset_state(game).get('combat') or {}
        if str(combat.get('status') or '') != 'active':
            return {
                'ok': False,
                'error_code': 'COMBAT_NOT_ACTIVE',
                'error': t("webui.services.assistant_ruleset_tools.cover_combat_inactive"),
            }
        targets = _targetable_actors(game)
        target_id = str(args['target_id'])
        if target_id not in {row['actor_id'] for row in targets}:
            return {
                'ok': False,
                'error_code': 'UNKNOWN_TARGET',
                'error': t(
                    "webui.services.assistant_ruleset_tools.target_not_participant",
                    target=repr(target_id),
                ),
                'targets': targets,
            }
        # 版本由服务端现读：模型不必猜，guard 仍然锁住整个规则状态。
        intent = {
            'type': 'combat.set_cover',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'target_id': target_id,
            'level': str(args['level']),
        }
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), True, intent,
        )

    async def set_condition(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        # 谁能裁定状态由规则集最终判定；这里先分清 GM，是因为目录只该给 GM，
        # 而且非 GM 的提交注定被拒——早一步说明原因，比让它提交后读一句
        # INTENT_REJECTED 有用。
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.condition_gm_only"),
            }
        combat = _ruleset_state(game).get('combat') or {}
        if str(combat.get('status') or '') != 'active':
            return {
                'ok': False,
                'error_code': 'COMBAT_NOT_ACTIVE',
                'error': t("webui.services.assistant_ruleset_tools.condition_combat_inactive"),
            }
        targets = _targetable_actors(game)
        target_id = str(args['target_id'])
        if target_id not in {row['actor_id'] for row in targets}:
            return {
                'ok': False,
                'error_code': 'UNKNOWN_TARGET',
                'error': t(
                    "webui.services.assistant_ruleset_tools.target_not_participant",
                    target=repr(target_id),
                ),
                'targets': targets,
            }
        action = str(args['action'])
        condition = str(args['condition'])
        if action not in {'apply', 'remove'} or not condition:
            # schema 是给模型看的，不是执行时校验：直接调用 handler（旧版本
            # 前端、将来的入口）时仍要在这里把参数说清楚，而不是让它以
            # "action 不认识" 的样子走完一次事务再回滚。
            return {
                'ok': False,
                'error_code': 'invalid_arguments',
                'error': t("webui.services.assistant_ruleset_tools.condition_arguments_invalid"),
            }
        if action == 'apply':
            # 施加只认规则书状态；移除是清理动作，所以不查目录。
            catalog = _condition_catalog(deps, game)
            if not catalog:
                return {
                    'ok': False,
                    'error_code': 'condition_catalog_unavailable',
                    'error': t("webui.services.assistant_ruleset_tools.condition_catalog_unavailable"),
                }
            if condition not in {row['id'] for row in catalog}:
                return {
                    'ok': False,
                    'error_code': 'unknown_condition',
                    'error': t(
                        "webui.services.assistant_ruleset_tools.unknown_condition",
                        condition=repr(condition),
                    ),
                    'conditions': catalog,
                }
        intent = {
            'type': 'gm_condition',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'target_id': target_id,
            'condition': condition,
            'action': action,
        }
        if args.get('duration'):
            intent['duration'] = str(args['duration'])
        # 不写死 True：即便上面那道 FORBIDDEN 被删掉或挪走，规则集仍然按
        # submitted_by 再判一次——授权不该只有一个单点。
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def set_door(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.door_gm_only"),
            }
        combat = _ruleset_state(game).get('combat') or {}
        if str(combat.get('status') or '') != 'active':
            return {
                'ok': False,
                'error_code': 'COMBAT_NOT_ACTIVE',
                'error': t("webui.services.assistant_ruleset_tools.door_combat_inactive"),
            }
        doors = _board_doors(combat)
        wall_id = str(args['wall_id'])
        if wall_id not in {row['wall_id'] for row in doors}:
            return {
                'ok': False,
                'error_code': 'unknown_door',
                'error': t(
                    "webui.services.assistant_ruleset_tools.door_not_found",
                    wall=repr(wall_id),
                ),
                'doors': doors,
            }
        intent = {
            'type': 'combat.set_door',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'wall_id': wall_id,
            'state': str(args['state']),
        }
        # 与 set_condition 同一条规矩：不写死 True，规则集仍按 submitted_by
        # 再判一次，授权不该只有一个单点。
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def set_surface(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.surface_gm_only"),
            }
        combat = _ruleset_state(game).get('combat') or {}
        if str(combat.get('status') or '') != 'active':
            return {
                'ok': False,
                'error_code': 'COMBAT_NOT_ACTIVE',
                'error': t("webui.services.assistant_ruleset_tools.surface_combat_inactive"),
            }
        targets = _targetable_actors(game)
        target_id = str(args['target_id'])
        if target_id not in {row['actor_id'] for row in targets}:
            return {
                'ok': False,
                'error_code': 'UNKNOWN_TARGET',
                'error': t(
                    "webui.services.assistant_ruleset_tools.target_not_participant",
                    target=repr(target_id),
                ),
                'targets': targets,
            }
        surface = str(args.get('surface') or '')
        if surface not in SURFACE_CONTACTS:
            return {
                'ok': False,
                'error_code': 'invalid_arguments',
                'error': t(
                    "webui.services.assistant_ruleset_tools.surface_invalid",
                    allowed=', '.join(SURFACE_CONTACTS),
                ),
            }
        intent = {
            'type': 'combat.set_surface',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'target_id': target_id,
            'surface': surface,
        }
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def set_scene_fact(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.scene_fact_gm_only"),
            }
        combat = _ruleset_state(game).get('combat') or {}
        if str(combat.get('status') or '') == 'active':
            return {
                'ok': False,
                'error_code': 'combat_active',
                'error': t("webui.services.assistant_ruleset_tools.scene_facts_combat_active"),
            }
        fact = args.get('fact')
        kind = str(fact.get('kind') or '') if isinstance(fact, dict) else ''
        if kind not in SCENE_FACT_KINDS:
            return {
                'ok': False,
                'error_code': 'unknown_fact_kind',
                'error': t(
                    "webui.services.assistant_ruleset_tools.unknown_fact_kind",
                    kind=repr(kind),
                    allowed=', '.join(SCENE_FACT_KINDS),
                ),
                'fact_kinds': list(SCENE_FACT_KINDS),
            }
        intent = {
            'type': 'scene.fact.set',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'fact': deepcopy(fact),
        }
        if args.get('scene_id'):
            intent['scene_id'] = str(args['scene_id'])
        if args.get('label'):
            intent['label'] = str(args['label'])
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def clear_scene_fact(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.scene_fact_gm_only"),
            }
        combat = _ruleset_state(game).get('combat') or {}
        if str(combat.get('status') or '') == 'active':
            return {
                'ok': False,
                'error_code': 'combat_active',
                'error': t("webui.services.assistant_ruleset_tools.scene_facts_combat_active"),
            }
        fact_kind = str(args.get('fact_kind') or '')
        if fact_kind not in SCENE_FACT_KINDS:
            return {
                'ok': False,
                'error_code': 'unknown_fact_kind',
                'error': t(
                    "webui.services.assistant_ruleset_tools.unknown_fact_kind",
                    kind=repr(fact_kind),
                    allowed=', '.join(SCENE_FACT_KINDS),
                ),
                'fact_kinds': list(SCENE_FACT_KINDS),
            }
        intent = {
            'type': 'scene.fact.clear',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'fact_kind': fact_kind,
        }
        for key in ('scene_id', 'fact_id', 'reason'):
            if args.get(key):
                intent[key] = str(args[key])
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def resolve_spell_adjudication(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.adjudication_gm_only"),
            }
        records = _ruleset_state(game).get('adjudications') or {}
        adjudication_id = str(args.get('adjudication_id') or '')
        record = records.get(adjudication_id) if isinstance(records, dict) else None
        if not isinstance(record, dict):
            return {
                'ok': False,
                'error_code': 'adjudication_missing',
                'error': t("webui.services.assistant_ruleset_tools.adjudication_missing"),
                'pending': _pending_adjudications(game),
            }
        if str(record.get('status') or '') != 'pending':
            return {
                'ok': False,
                'error_code': 'adjudication_not_pending',
                'error': t("webui.services.assistant_ruleset_tools.adjudication_not_pending"),
                'pending': _pending_adjudications(game),
            }
        intent = {
            'type': 'spell.adjudication.resolve',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'adjudication_id': adjudication_id,
        }
        if args.get('text') is not None:
            intent['text'] = str(args['text'])
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def override_spell_cast(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.override_gm_only"),
            }
        combat = _ruleset_state(game).get('combat') or {}
        if str(combat.get('status') or '') == 'active':
            return {
                'ok': False,
                'error_code': 'combat_active',
                'error': t("webui.services.assistant_ruleset_tools.override_combat_active"),
            }
        actor_id = str(args.get('actor_id') or '')
        players = getattr(game, 'players', {}) or {}
        if (
            not actor_id.startswith('player:')
            or actor_id.removeprefix('player:') not in players
        ):
            return {
                'ok': False,
                'error_code': 'unknown_actor',
                'error': t(
                    "webui.services.assistant_ruleset_tools.unknown_actor",
                    actor=repr(actor_id),
                ),
                'actors': _player_actors(game),
            }
        intent = {
            'type': 'cast_spell',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'actor_id': actor_id,
            'spell_ref': str(args.get('spell_ref') or ''),
            'gm_override': True,
            'reason': str(args.get('reason') or ''),
        }
        if args.get('slot_level') is not None:
            intent['slot_level'] = int(args['slot_level'])
        if args.get('ritual') is True:
            intent['ritual'] = True
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def set_world_effect(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.world_effect_gm_only"),
            }
        world_effect = args.get('world_effect')
        if (
            not isinstance(world_effect, dict)
            or not str(world_effect.get('effect') or '').strip()
        ):
            return {
                'ok': False,
                'error_code': 'world_effect_invalid',
                'error': t("webui.services.assistant_ruleset_tools.world_effect_invalid"),
            }
        intent = {
            'type': 'world_effect.set',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'world_effect': deepcopy(world_effect),
        }
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def clear_world_effect(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.world_effect_gm_only"),
            }
        effect_id = str(args.get('effect_id') or '').strip()
        records = _ruleset_state(game).get('world_effects') or {}
        record = records.get(effect_id) if isinstance(records, dict) else None
        if not isinstance(record, dict):
            return {
                'ok': False,
                'error_code': 'world_effect_missing',
                'error': t("webui.services.assistant_ruleset_tools.world_effect_missing"),
                'active': _active_world_effects(game),
            }
        if str(record.get('status') or '') != 'active':
            return {
                'ok': False,
                'error_code': 'world_effect_not_active',
                'error': t("webui.services.assistant_ruleset_tools.world_effect_not_active"),
                'active': _active_world_effects(game),
            }
        intent = {
            'type': 'world_effect.clear',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'effect_id': effect_id,
        }
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    async def set_death_time(args: dict, owner: str) -> Any:
        game, viewer = _game(deps, args, owner)
        if args['run_id'] != game.run_id:
            raise ValueError('Run changed; refresh first')
        if not is_game_gm(game, owner):
            return {
                'ok': False,
                'error_code': 'FORBIDDEN',
                'error': t("webui.services.assistant_ruleset_tools.death_time_gm_only"),
            }
        dead_times = _death_time_rows(game)
        target_id = str(args.get('target_id') or '')
        dead_minutes = args.get('dead_minutes')
        if (
            isinstance(dead_minutes, bool)
            or not isinstance(dead_minutes, int)
            or not 0 <= dead_minutes <= DEATH_TIME_MAX_MINUTES
        ):
            return {
                'ok': False,
                'error_code': 'death_time_invalid',
                'error': t("webui.services.assistant_ruleset_tools.death_time_invalid"),
                'dead_times': dead_times,
            }
        row = next(
            (item for item in dead_times if item['target_id'] == target_id), None,
        )
        if row is None:
            return {
                'ok': False,
                'error_code': 'death_time_invalid',
                'error': t("webui.services.assistant_ruleset_tools.death_time_invalid"),
                'dead_times': dead_times,
            }
        if row['known']:
            return {
                'ok': False,
                'error_code': 'death_time_known',
                'error': t(
                    "webui.services.assistant_ruleset_tools.death_time_known",
                    target=repr(target_id),
                ),
                'dead_times': dead_times,
            }
        intent = {
            'type': 'character.death_time.set',
            'intent_id': uuid.uuid4().hex,
            'expected_version': int(_ruleset_state(game).get('version', 0) or 0),
            'submitted_by': str(getattr(viewer, 'uid', '') or ''),
            'target_id': target_id,
            'dead_minutes': dead_minutes,
        }
        if args.get('note'):
            intent['note'] = str(args['note'])
        return await _call(
            submitter, args['game_key'],
            getattr(viewer, 'uid', ''), is_game_gm(game, owner), intent,
        )

    return (
        ApplicationAction(
            'set_death_time',
            'Declare how long a dead character has been dead when their death time is unknown',
            _set_death_time_schema(),
            set_death_time,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Only the GM may call this. Use it when a revive spell was refused '
                'with death_time_unknown, or when a module corpse\'s death time is '
                'unknown: judge from the module and scene context how long the '
                'target has been dead and pass dead_minutes (1 hour = 60, '
                '1 day = 1440, 1 year = 525600 minutes). target_id must be a dead '
                'player from gameplay.dead_times with known=false, e.g. '
                'player:<uid>; an unknown target or a death time that is already '
                'known is refused with dead_times showing the current list. Do not '
                'guess when the context is silent - ask or narrate instead.'
            ),
        ),
        ApplicationAction(
            'set_cover',
            'Declare the cover level of one combatant',
            _set_cover_schema(),
            set_cover,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Declare how much cover one combatant currently has (the table\'s '
                'judgement, not a roll). Only the GM may call this, and only while '
                'combat is active. '
                'target_id must be one of the actor_id values from '
                'get_ruleset_available_actions (gameplay.combat.actors), e.g. '
                'player:<uid> or enemy:<id>; an unknown id comes back with the '
                'current list. '
                'Levels: none, half (+2 AC and Dex saves), three_quarters (+5), '
                'total (cannot be targeted directly).'
            ),
        ),
        ApplicationAction(
            'set_condition',
            'Apply or remove one rulebook condition on a combatant',
            _set_condition_schema(),
            set_condition,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Apply or remove one rulebook condition on a combatant (a GM '
                'adjudication, not a spell or feature effect). Only the GM may '
                'call this, and only while combat is active. '
                'target_id must be one of the actor_id values from '
                'get_ruleset_available_actions (gameplay.combat.actors), but only '
                'players and enemies can carry a GM-declared condition '
                '(companions are not covered yet), e.g. player:<uid> or '
                'enemy:<id>; an unknown id comes back with the current list. '
                'condition must be an id from '
                'get_ruleset_available_actions (gameplay.combat.condition_catalog), '
                'i.e. the same rulebook states the GM panel offers; for '
                'action "apply" a wrong id comes back with that list. '
                'duration is optional and defaults to until removed: "combat" '
                'clears it when combat ends, actor_turn_start / target_turn_start / '
                'target_turn_end clear it at the start or end of that turn. '
                'action "remove" accepts any condition id, including effects a '
                'spell or feature put there — that is a cleanup, not a grant.'
            ),
        ),
        ApplicationAction(
            'set_door',
            'Open, close, or lock one door on the tactical board',
            _set_door_schema(),
            set_door,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Change the state of one door on the battle map — the same act '
                'as a GM saying "he pushes the door shut". Only the GM may call '
                'this, and only while combat is active. '
                'It costs no action and does not wait for anyone\'s turn. '
                'wall_id must be one of the wall_id values in '
                'get_ruleset_available_actions (gameplay.combat.board.walls) where '
                'that wall is a door; an unknown id comes back with the current '
                'door list and each door\'s state. '
                'state is one of: closed (blocks movement and sight), '
                'open (blocks neither), locked (closed, and the players have no '
                'way to open it from their side).'
            ),
        ),
        ApplicationAction(
            'set_surface',
            'Declare what surface one combatant is on or touching',
            _set_surface_schema(),
            set_surface,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Declare what surface one combatant is on or touching right now '
                '(the table\'s judgement about the scene, not a roll). Only the '
                'GM may call this, and only while combat is active. Use it before '
                'a player activates Stonecunning (a dwarf must be on or touching '
                'a stone surface) or when a creature needs to be located through '
                'a stone surface. '
                'target_id must be one of the actor_id values from '
                'get_ruleset_available_actions (gameplay.combat.actors), e.g. '
                'player:<uid> or enemy:<id>; an unknown id comes back with the '
                'current list. '
                'surface is one of: stone (on or touching a stone surface such as '
                'a stone floor, wall, or ceiling, natural or worked), air (in the '
                'air and touching no surface), other (on or touching a non-stone '
                'surface), none (clear the previous declaration).'
            ),
        ),
        ApplicationAction(
            'set_scene_fact',
            'Record one out-of-combat scene fact (ambient light, light source, discovery DC, special sense, object effect or area effect)',
            _set_scene_fact_schema(),
            set_scene_fact,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Record one out-of-combat scene fact the table has agreed on '
                '(the GM\'s judgement, not a roll). Only the GM may call this, '
                'and only while combat is inactive; during a fight use the '
                'combat board tools instead. fact.kind is one of: '
                'ambient_light (level bright|dim|dark, optional visibility '
                'public|gm); light_sources (id, optional label, radius_ft 5-120, '
                'level bright|dim, optional ref spell:<id> and '
                'expires_at_minute, visibility); discovery_dc (dc 1-100, reason, '
                'visibility defaults to gm); special_senses (actor_id '
                'player:<uid>, code, range_ft 5-300, optional label, '
                'visibility); object_effects (id, label, effect code, optional '
                'ref spell:<id>, detail object, source_actor_id, '
                'adjudication_id and expires_at_minute, visibility) and '
                'area_effects (same plus radius_ft 5-300). The ruleset validates '
                'the shape; an unknown kind or bad field comes back as an error. '
                'Use clear_scene_fact to remove a fact later; do not write '
                'player-facing narration here.'
            ),
        ),
        ApplicationAction(
            'clear_scene_fact',
            'Remove one out-of-combat scene fact',
            _clear_scene_fact_schema(),
            clear_scene_fact,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Remove a scene fact in the active out-of-combat scene. Only the '
                'GM may call this, and only while combat is inactive. fact_kind '
                'is one of the scene fact kinds (ambient_light, light_sources, '
                'discovery_dc, special_senses, object_effects, area_effects); '
                'fact_kind must exist or the current list comes back. For stored '
                'per-id kinds (light_sources, special_senses, object_effects, '
                'area_effects) pass fact_id to remove one entry, or omit it to '
                'clear the whole kind. reason is optional.'
            ),
        ),
        ApplicationAction(
            'resolve_spell_adjudication',
            'Answer one pending spell adjudication in the GM\'s own words',
            _resolve_spell_adjudication_schema(),
            resolve_spell_adjudication,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Answer one pending spell adjudication (an open-cast spell that '
                'left the GM to decide what happens). Only the GM may call this; '
                'it works both in and out of combat. Call '
                'get_ruleset_available_actions first and read gameplay.'
                'adjudications: each pending entry carries the spell text, the '
                'player\'s declarations, the auto facts already settled and the '
                'material advisory; the ready action id is '
                'actions.resolve.adjudication_id, also in the pending list here. '
                'Pass that adjudication_id and the GM\'s free-text answer in '
                'text (optional, up to 2000 characters). Costs, concentration '
                'and automatic facts were already settled when the spell was '
                'cast: answering never changes them. A missing or already '
                'answered adjudication comes back with the current pending list.'
            ),
        ),
        ApplicationAction(
            'override_spell_cast',
            'Allow one out-of-combat cast of a spell with no declaration',
            _override_spell_cast_schema(),
            override_spell_cast,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Allow one out-of-combat cast of a catalog spell that has no '
                'deterministic effect and no spell adjudication declaration (a '
                'GM ruling for a spell the ruleset cannot settle itself). Only '
                'the GM may call this, and only while combat is inactive; '
                'spells that already have an effect or adjudication declaration '
                'are refused. actor_id is player:<uid> from the top-level '
                'available_actions entry with type gm_spell_override (its '
                'actors list) returned by get_ruleset_available_actions, '
                'spell_ref is e.g. spell:<id>, and '
                'reason is the table ruling (1-200 characters). slot_level is '
                'optional (defaults to the spell level; use 0 only for a cantrip, '
                'ritual or available free cast) and ritual is optional (the '
                'spell must carry a Ritual tag, spends no slot and adds ten '
                'minutes). The cast still pays its slot, time and concentration '
                'like any other cast, but writes no scene facts or effects; a '
                'dnd2024.spell.override audit event records the reason.'
            ),
        ),
        ApplicationAction(
            'set_world_effect',
            'Record one standing world-level spell effect (GM manual registration)',
            _set_world_effect_schema(),
            set_world_effect,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'Record a standing world effect (planar ally, planar binding, '
                'gate, awaken, imprisonment, sequester) that did not come from '
                'a player field cast, for example an NPC casting it or a table '
                'agreed consequence. Only the GM may call this; it works both '
                'in and out of combat. Call get_ruleset_available_actions '
                'first and read gameplay.world_effects: effects lists active '
                'and recently ended records, options lists the declarable '
                'spells (effect, default visibility, target_kind, '
                'slot_levels). world_effect.effect is required; optional '
                'visibility (public|gm, defaults to the spell part), actor_id '
                '(caster id or a free label; unknown actors are allowed), '
                'slot_level (base level to 9, must hit a duration_by_slot key '
                'such as planar_binding 5-9), label (target declaration, '
                '1-80 characters), duration_minutes (1-527040, overrides the '
                'spell duration as a timed effect) and detail (object). Player '
                'field casts are recorded automatically; do not duplicate '
                'them. Use clear_world_effect when the effect ends.'
            ),
        ),
        ApplicationAction(
            'clear_world_effect',
            'End one active world-level spell effect',
            _clear_world_effect_schema(),
            clear_world_effect,
            mutation=True,
            guard=guard,
            domain=domain,
            effect='write',
            instructions=(
                'End one active world effect (task finished, service expired, '
                'imprisonment or sequester condition met, dispel, and so on). '
                'Only the GM may call this; it works both in and out of '
                'combat. Call get_ruleset_available_actions first and read '
                'gameplay.world_effects.effects to pick an active effect_id. '
                'An unknown or already ended id comes back with the current '
                'active list.'
            ),
        ),
    )
