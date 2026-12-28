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
#: Ceiling for a GM-declared corpse age in minutes (1000 years), mirrored
#: from the ruleset's death-time validator; a ruleset-side test holds the
#: two equal.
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
    )
