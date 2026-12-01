"""Configuration default rebasing, kept independent from the web bootstrap."""

from __future__ import annotations

from dataclasses import dataclass

from src.assistant_agent_limits import DEFAULT_ASSISTANT_AGENT_MAX_TOKENS
from src.generation_limits import DEFAULT_TEXT_GEN_MAX_TOKENS

DEFAULT_NARRATIVE_MAX_TOKENS = 4096
CONFIG_DEFAULTS_VERSION = 8


@dataclass(frozen=True)
class DefaultRebase:
    """A default value change that must reach installs still holding the old one.

    配置保存的是**展开后的完整状态**，所以「文件里写着某值」不能区分「用户选的」
    和「当时默认值就是这样」。版本号是唯一的区分手段：只有本次升级之前就在的
    配置，才允许把等于旧默认的值抬到新默认；之后用户再选回旧默认是明确选择，
    版本已记录，不会重放。
    """

    introduced_in: int
    field: str
    # 视为「遗留默认」的取值集合；None 表示该字段所有低于 new_default 的值。
    legacy: frozenset[int] | None
    new_default: int


# 累积表，不是步骤清单：每次默认值变更只追加一行数据，
# migrate() 的循环与分支数量不随版本增长。
DEFAULT_REBASES: tuple[DefaultRebase, ...] = (
    DefaultRebase(6, "narrative_max_tokens", frozenset({1024, 1536, 2048}), DEFAULT_NARRATIVE_MAX_TOKENS),
    DefaultRebase(6, "character_gen_max_tokens", frozenset({2048}), 4096),
    DefaultRebase(6, "analysis_max_tokens", frozenset({512, 1024}), 4096),
    DefaultRebase(6, "summary_max_tokens", frozenset({400, 1024}), 4096),
    DefaultRebase(6, "brief_max_tokens", frozenset({300, 1024}), 4096),
    DefaultRebase(6, "text_gen_max_tokens", frozenset({400, 1024}), 4096),
    DefaultRebase(7, "text_gen_max_tokens", None, DEFAULT_TEXT_GEN_MAX_TOKENS),
    # 4096 只够思考模式模型的 reasoning（实测每轮 reasoning 占满 4095 token），
    # 每个工具往返都会因此截断重发。只改等于旧默认的值。
    DefaultRebase(8, "assistant_agent_max_tokens", frozenset({4096}), DEFAULT_ASSISTANT_AGENT_MAX_TOKENS),
)


def _stored_version(config: dict) -> int:
    try:
        return int(config.get("generation_defaults_version", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _apply_rebase(config: dict, rule: DefaultRebase) -> None:
    # 键不存在时无需处理：读取路径本来就会给出当前默认值，写进配置只会制造
    # 一个无法与「用户选择」区分的字段。
    if rule.field not in config:
        return
    try:
        current = int(config[rule.field])
    except (TypeError, ValueError):
        return
    stale = (current < rule.new_default) if rule.legacy is None else (current in rule.legacy)
    if stale:
        config[rule.field] = rule.new_default


def migrate_generation_defaults(config: dict) -> bool:
    """把遗留默认值重定基准，返回是否发生了升级。

    持久化键名保持 `generation_defaults_version`：它是已存数据契约，
    改名需要 migration，而这里改的只是内部常量名。
    """
    version = _stored_version(config)
    if version >= CONFIG_DEFAULTS_VERSION:
        return False
    for rule in DEFAULT_REBASES:
        if version < rule.introduced_in:
            _apply_rebase(config, rule)
    config["generation_defaults_version"] = CONFIG_DEFAULTS_VERSION
    return True