"""D&D 2024 规则选项（变体规则 / 桌规）。

一个选项回答"这一桌开了什么"。它与另外三个相近的概念都不重叠，边界写在
这里是为了让后来的人不必从代码里反推：

* ``RulesetCapabilities`` 回答"这个 runtime 支持什么"——那是宿主的属性，
  不是某一桌的配置，两者混在一起之后同一个 runtime 的两个存档就分不开了。
* 内容实体（法术、专长、物品）回答"谁在说话"，作用域是持有者或目标。
* ``game_config`` 是内核的桌面策略，legacy runtime 也读它；D&D 概念放进
  去，等于让内核开始认识 D&D。
* 规则扩展（第三方写的规则代码）不在本模块范围内。

声明的形状见 :mod:`catalog`，读取与降级见 :mod:`values`。
"""

from __future__ import annotations

from .catalog import (
    CATALOG,
    FLANKING_DIE,
    FLANKING_MODE,
    FLANKING_PAYOFF,
    MOVEMENT_DIAGONAL,
    OPTIONS_BY_KEY,
    RulesOptionEntry,
)
from .values import (
    OPTIONS_SCHEMA_VERSION,
    default_option_values,
    degraded_options,
    empty_options_state,
    option_value,
    option_values,
    option_values_from_state,
    raw_option_values,
    rules_options_view,
)
from .validation import (
    GM_ONLY,
    INVALID_VALUE,
    LOCKED_IN_COMBAT,
    UNKNOWN_KEY,
    UNSUPPORTED_VALUE,
    RulesOptionError,
    apply_option_change,
    next_revision,
    option_change_event,
    require_gm,
    validate_option_change,
)

__all__ = [
    "CATALOG",
    "FLANKING_DIE",
    "FLANKING_MODE",
    "FLANKING_PAYOFF",
    "GM_ONLY",
    "INVALID_VALUE",
    "LOCKED_IN_COMBAT",
    "MOVEMENT_DIAGONAL",
    "OPTIONS_BY_KEY",
    "OPTIONS_SCHEMA_VERSION",
    "RulesOptionEntry",
    "RulesOptionError",
    "UNKNOWN_KEY",
    "UNSUPPORTED_VALUE",
    "apply_option_change",
    "default_option_values",
    "degraded_options",
    "empty_options_state",
    "next_revision",
    "option_change_event",
    "option_value",
    "option_values",
    "option_values_from_state",
    "raw_option_values",
    "require_gm",
    "rules_options_view",
    "validate_option_change",
]
