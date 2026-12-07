"""承诺式随机流：玩家的手参与产生骰值，服务端可复现、可审计。

一次 intent 携带一份客户端熵，服务端用 ``HMAC(seed, entropy ‖ stream)`` 派生一条流。
``stream`` 只由确定性输入构成，所以同一份提交重放会得到逐位相同的骰；换一份熵就换一条流。
这解决的是"服务端先算、前端回放"的因果倒置：手势发生在知道结果之前。

三条不可让渡的形状，写在最前面：

* **拒绝采样，不取模。** 取模有偏，d6 上能量出来。
* **counter 单调、每个随机数消费一块。** 所以熵决定的是"流"，不是"单个骰"；引擎在某分支
  多掷一次，后续骰值整体平移——仍然确定、仍然可复现，是预期行为。
* **``stream`` 禁止包含时间戳 / ``uuid4()`` / ``id()``。** 否则同一请求重放得到不同结果，
  审计价值归零。这是本模块唯一会被后人改坏的地方。

本模块不掷骰、不认识规则、不认识角色；它只知道"这条流从哪来"和"这个数字属于哪条流"。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import hashlib
import hmac
import logging
import re
import secrets

from src.engine.dice_identity import DICE_SOURCE_SERVER, provenance_fields
from src.engine.modules import ruleset_runtime


logger = logging.getLogger(__name__)

#: 客户端声明的熵来源。``server`` / ``deferred`` 是结果标签，不是客户端可声明的值。
CLIENT_DICE_SOURCES = frozenset({"gesture", "timing"})

#: 熵的长度边界：16..64 字节。32 字节是一次 sha256 的自然长度。
_MIN_ENTROPY_BYTES = 16
_MAX_ENTROPY_BYTES = 64

_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_STATE_VERSION = 1


@dataclass(frozen=True)
class Provenance:
    """一批事件的熵来源：谁的手、哪一次的摘要，以及这份熵属于谁。

    ``owner`` 是**判断能不能盖这枚章**的依据：一批事件里混着别人的骰（你放雷鸣波，
    哥布林掷豁免），那些骰不来自这双手，档案上就不能挂这双手的名字。
    """

    source: str
    digest: str | None = None
    owner: str = ""


SERVER_PROVENANCE = Provenance(DICE_SOURCE_SERVER, None)


class CommittedRng:
    """Deterministic stream derived from (server_seed, player_entropy, stream_id).

    只实现 ``randint``：全仓 ``rng`` 只用到这一个方法（PR-1 复查），多实现一个方法
    就多一处需要跟着引擎改的契约。

    ``stream`` 必须是**确定性**字符串，形如 ``f"{run_id}:{intent_id}:{actor_id}"``。
    它不是随机源，是"这一次提交"的身份：同一份身份 + 同一份熵 ⇒ 同一条流。
    """

    __slots__ = ("_counter", "_entropy_digest", "_key", "_other", "_other_key", "_owner")

    def __init__(
        self, *, seed: bytes, entropy: bytes, stream: str, owner: str = "",
    ) -> None:
        if not seed:
            raise ValueError("committed rng needs a non-empty server seed")
        if not entropy:
            raise ValueError("committed rng needs a non-empty entropy")
        if not stream:
            # 空 stream 会让"两个不同动作"共用一条流。宁可炸，也不要静默复用。
            raise ValueError("committed rng needs a non-empty stream")
        self._key = hmac.new(
            seed, entropy + b"|" + stream.encode("utf-8"), hashlib.sha256,
        ).digest()
        # 别人的骰**不能**从 ``_key`` 派生：``_key`` 含客户端熵，那样客户端挑一份熵
        # 就连哥布林的豁免一起挑了。但它仍必须确定——从种子派生一条独立流，
        # 于是同一份提交重放时别人的骰也逐位相同，"事后可查"才对全体骰成立。
        self._other_key = hmac.new(
            seed, b"\x00others|" + stream.encode("utf-8"), hashlib.sha256,
        ).digest()
        self._counter = 0
        self._entropy_digest = hashlib.sha256(entropy).hexdigest()
        # ``owner`` 是这份熵的主人（actor id 形态）。没有它，这条流就会替桌上的
        # 每个人掷骰。
        self._owner = owner
        self._other: Any = None

    @classmethod
    def _from_key(cls, key: bytes, owner: str) -> "CommittedRng":
        """A stream built from an already-derived key (no client entropy behind it)."""

        rng = cls.__new__(cls)
        rng._key = key
        rng._counter = 0
        rng._entropy_digest = ""
        rng._other_key = b""
        rng._owner = owner
        rng._other = None
        return rng

    def for_actor(self, actor_id: str) -> Any:
        """The stream that rolls the die of ``actor_id``'s rightful roller.

        参数是 :func:`src.engine.dice_identity.rightful_roller` 的结果，**不是**事件的
        ``actor_id``：人类 GM 操作哥布林攻击玩家时，事件上的 actor 是那只哥布林，
        而那颗攻击骰属于 GM；按 actor 直接比会把 GM 自己的骰判成别人的。

        别人的骰走一条从同一个种子派生的独立流：确定性、与客户端熵无关、
        且不推进主人的 counter。
        """

        if not self._owner or actor_id == self._owner:
            return self
        if self._other is None:
            self._other = self._from_key(self._other_key, "")
        return self._other

    @property
    def entropy_digest(self) -> str:
        """客户端那次提交的指纹。存它，不存原值——原值可被拿去重放对照。"""

        return self._entropy_digest

    @property
    def counter(self) -> int:
        return self._counter

    def _block(self) -> int:
        block = hmac.new(
            self._key, self._counter.to_bytes(8, "big"), hashlib.sha256,
        ).digest()
        self._counter += 1
        return int.from_bytes(block, "big")

    def randint(self, a: int, b: int) -> int:
        """Inclusive uniform integer in ``[a, b]``, same contract as ``random.Random``."""

        low, high = int(a), int(b)
        if high < low:
            raise ValueError(f"empty range for randint({low}, {high})")
        span = high - low + 1
        if span == 1:
            # 单值区间不消费 counter：它没有消耗任何随机性，消费会让"多问一次"
            # 改变后续整条流，而这个问题本身没有不确定性。
            return low
        bits = 256
        if span > (1 << bits):
            # 一块 256 位装不下这个区间时 limit 会算成 0，拒绝采样永不接受、
            # 在 while 里空转。骰子够不到这里（最大也就 d100），但 randint 是
            # 公开契约，静默挂死比抛错糟糕得多。
            raise ValueError(
                f"range of randint({low}, {high}) is wider than one 256-bit block",
            )
        limit = (1 << bits) - ((1 << bits) % span)
        while True:
            value = self._block()
            if value < limit:
                # limit 是 span 的整数倍，所以取模不再引入偏差。
                return low + value % span

    def getstate(self) -> dict[str, Any]:
        """JSON-serializable state for the remote ruleset adapter.

        ``RemoteRulesetRuntimeAdapter`` 用 ``getstate()`` 把 rng 送进子进程；
        ``SystemRandom`` 正是因为没有这个方法才在远程 runtime 上直接崩过（P0）。
        """

        return {
            "v": _STATE_VERSION, "key": self._key.hex(),
            "counter": self._counter, "owner": self._owner,
            "other_key": self._other_key.hex(),
        }

    def setstate(self, state: dict[str, Any]) -> None:
        """Resume from :meth:`getstate`.

        本仓没有消费方（远程子进程若要续跑，按 ``{"v","key","counter"}`` 重建）；
        提供它是因为一个只写不读的 state 契约迟早被写成两半。
        """

        if not isinstance(state, dict) or state.get("v") != _STATE_VERSION:
            raise ValueError("unsupported committed rng state")
        key = state.get("key")
        counter = state.get("counter")
        if not isinstance(key, str) or not _HEX_RE.fullmatch(key):
            raise ValueError("committed rng state has no usable key")
        if not isinstance(counter, int) or isinstance(counter, bool) or counter < 0:
            raise ValueError("committed rng state has no usable counter")
        owner = state.get("owner")
        self._key = bytes.fromhex(key)
        self._counter = counter
        # owner 决定这条流还替不替别人掷骰；丢失它只会让分流退回"整条都用玩家流"，
        # 所以缺省空串而不是报错。
        self._owner = owner if isinstance(owner, str) else ""
        # other_key 缺了就**没有**"别人的流"可用。有主人却缺这条钥匙，说明状态是
        # 半个契约，静默退回共用一条流等于把分流关掉——宁可在这里报错。
        if self._owner:
            other_key = state.get("other_key")
            if not isinstance(other_key, str) or not _HEX_RE.fullmatch(other_key):
                raise ValueError("committed rng state has no usable other-actor key")
            self._other_key = bytes.fromhex(other_key)
        else:
            self._other_key = b""
        self._other = None


def parse_intent_entropy(intent: Any) -> tuple[bytes | None, str]:
    """Read the client's entropy from one intent, or say it isn't usable.

    Returns ``(entropy, source)``.  Anything unusable yields ``(None, "server")``:
    掷骰不能因为客户端少给一个字段就拒绝整次行动——那会让"我网卡了一下"变成
    "这回合没了"。拒绝的熵记一条 warning，剩下的交给服务端默认源。
    """

    if not isinstance(intent, dict):
        return None, DICE_SOURCE_SERVER
    raw = intent.get("entropy")
    if raw is None:
        return None, DICE_SOURCE_SERVER
    if not isinstance(raw, str):
        logger.warning("intent entropy is not a string; falling back to server entropy")
        return None, DICE_SOURCE_SERVER
    value = raw.strip()
    if len(value) % 2 or not _HEX_RE.fullmatch(value):
        logger.warning("intent entropy is not hex; falling back to server entropy")
        return None, DICE_SOURCE_SERVER
    length = len(value) // 2
    if not _MIN_ENTROPY_BYTES <= length <= _MAX_ENTROPY_BYTES:
        logger.warning(
            "intent entropy has %d bytes (allowed %d..%d); falling back to server entropy",
            length, _MIN_ENTROPY_BYTES, _MAX_ENTROPY_BYTES,
        )
        return None, DICE_SOURCE_SERVER
    source = intent.get("entropy_source")
    if source is None:
        # 客户端只送熵、没送来源：手势是主力路径，按它记账是保守的（不会把
        # 手势说成时间，只会把时间说成手势）。
        return bytes.fromhex(value), "gesture"
    if not isinstance(source, str) or source not in CLIENT_DICE_SOURCES:
        logger.warning(
            "intent entropy_source %r is not a client source; falling back to server entropy",
            source,
        )
        return None, DICE_SOURCE_SERVER
    return bytes.fromhex(value), source


def intent_stream(instance: Any, intent: Any) -> str:
    """The deterministic identity of one submission, or ``""`` when it has none.

    **禁止**把时间、``uuid4()``、``id()`` 拼进来：那会让"同一份提交重放"得到不同骰，
    而重放一致正是本模块存在的理由。缺 ``intent_id`` 时返回空串，调用方据此降级到
    服务端熵——没有身份的提交本来也无法幂等，给它造流只会让重复动作复现同一批骰。
    """

    if not isinstance(intent, dict):
        return ""
    run_id = str(getattr(instance, "run_id", "") or "")
    intent_id = str(intent.get("intent_id") or "")
    if not run_id or not intent_id:
        return ""
    return f"{run_id}:{intent_id}:{str(intent.get('actor_id') or '')}"


def run_seed(instance: Any) -> bytes:
    """This run's dice seed, generated on first use and persisted with the save.

    写在 ``ruleset_state["dice"]["seed"]``。调用方传的是事务的 staged 副本，所以
    它随 ``publish`` 一起进活实例；``initialize_new_run`` 会重置 state，下一局重新生成。
    """

    state = ruleset_runtime.state(instance)
    dice = state.get("dice")
    if not isinstance(dice, dict):
        dice = {}
        state["dice"] = dice
    raw = dice.get("seed")
    if isinstance(raw, str) and len(raw) == 64 and _HEX_RE.fullmatch(raw):
        return bytes.fromhex(raw)
    seed = secrets.token_hex(32)
    dice["seed"] = seed
    return bytes.fromhex(seed)


def submitter_owner(instance: Any, intent: Any) -> str:
    """The actor id whose hand this submission actually carries.

    ``prepare_intent_submission`` 把非 GM 的 ``actor_id`` 改写成 ``player:<requester>``，
    所以 player 形态的 actor 就是提交者本人。GM 代操作敌人时 actor 是那只怪物，
    而真正在桌边按键的是 GM——把 owner 记成 ``enemy:...`` 会让 GM 自己的骰
    被算成"别人的"，那是当前实现里最容易错的一处。
    """

    actor = str(intent.get("actor_id") or "") if isinstance(intent, dict) else ""
    if actor.startswith("player:"):
        return actor
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    return f"player:{gm_uid}" if gm_uid else ""


def intent_rng(
    instance: Any, intent: Any, fallback: Callable[[], Any],
) -> tuple[Any, Provenance]:
    """Build the rng for one player intent, plus the provenance to stamp on its events.

    没有可用熵或没有身份时退回 ``fallback``（服务端源），并如实标 ``server``：
    标错来源比没有来源更糟，审计会据此得出错误结论。
    """

    entropy, source = parse_intent_entropy(intent)
    stream = intent_stream(instance, intent)
    owner = submitter_owner(instance, intent)
    if entropy is None or not stream:
        # 仍然带上 owner：提交者自己的骰是 ``server``（他的手这次没参与），
        # 别人的骰是 ``deferred``（欠那个人的手）。两者不是一回事。
        return fallback(), Provenance(DICE_SOURCE_SERVER, None, owner)
    rng = CommittedRng(
        seed=run_seed(instance), entropy=entropy, stream=stream, owner=owner,
    )
    return rng, Provenance(source, rng.entropy_digest, owner)


#: 事件上"这颗骰"的既有写法。``roll_id`` 是一次判定的身份，``rolls`` 是骰面组，
#: ``roll`` 是单颗标量，``initiative_rolls`` 是开局那一批先攻骰——四者都有真实发射点
#: （``dnd2024.combat.player_joined`` 只带 ``roll``，``resource.changed`` 只带 ``rolls``，
#: ``dnd2024.combat.started`` 只带 ``initiative_rolls``），漏掉任何一种都会让某类骰
#: 在审计里没有来源。
_DICE_EVENT_KEYS = ("roll_id", "rolls", "roll", "initiative_rolls")


def stamp_dice_provenance(
    batch: Any, provenance: Provenance = SERVER_PROVENANCE, *, instance: Any = None,
) -> None:
    """Write ``entropy_source`` / ``entropy_digest`` onto every dice-bearing event.

    在 ``apply_event_batch`` **之前**调用：apply 会把事件抄进 ledger，之后再改只改到
    响应副本，存档里那一份就没有来源了。

    "带骰"的判据见 :data:`_DICE_EVENT_KEYS`。``rolls: []``（零骰的治愈、被免疫的
    伤害）也算：那颗骰确实被掷过，只是没剩下点数。

    每颗骰都要回答"它本该由谁掷"，而不是"提交者是谁"：

    * 该掷的人就是这份熵的主人 ⇒ ``provenance.source``（``gesture`` / ``timing``）；
    * 该掷的是**另一个能指名的人** ⇒ ``deferred`` + ``entropy_owner``。多人类桌上
      你放雷鸣波、队友掷豁免，那颗骰欠的是队友的手，不是"没有来源"；
    * 没有可指名的人（AI 托管席位、无 GM 的纯 NPC） ⇒ ``server``。

    把 ``deferred`` 写成 ``server`` 不只是一句措辞：它会让"这个数字本来该由某人掷"
    这条记录消失，而那条记录正是 R2 停等要用的排队依据。

    没有 ``actor_id`` 的骰事件（``resource.changed`` 的伤害）算主人的——那是他为自己
    的动作掷的伤害。
    """

    if not isinstance(batch, dict):
        return
    events = batch.get("events")
    if not isinstance(events, list):
        return
    owner = provenance.owner
    for event in events:
        if not isinstance(event, dict):
            continue
        if not any(key in event for key in _DICE_EVENT_KEYS):
            continue
        event.update(provenance_fields(
            instance, event.get("actor_id"),
            owner=owner, source=provenance.source, digest=provenance.digest,
        ))


def is_batch_recorded(instance: Any, batch: Any) -> bool:
    """Whether this batch already sits in the instance's ledger.

    这是"该不该盖章"的**权威**判据，不是 ``resolve_intent`` 返回的 ``replayed`` 标记。
    远程 runtime 命中 probe 收据后只把子进程算出的原始批次回给宿主，那个批次没有
    ``replayed`` 键，也没有 ``entropy_source``——如果据此重新盖章，账本里已落账的那份
    与这次的内容摘要就对不上，``apply_event_batch`` 会判 ``batch_id conflicts with
    recorded events``。一次正常的网络重试于是变成一次失败的行动。

    账本查不到（新批次）才盖章：它的来源确实还没人写过。
    """

    if not isinstance(batch, dict):
        return True
    batch_id = str(batch.get("batch_id") or "")
    if not batch_id:
        # 没有 id 就没有身份可比。``validate_batch`` 要求它存在，走到这里说明
        # 调用方在 apply 之前问——按"还没落账"处理，让来源照常写上。
        return False
    ledger = ruleset_runtime.event_ledger(instance)
    finder = getattr(ledger, "find_batch", None)
    if callable(finder):
        return finder(batch_id) is not None
    return any(
        isinstance(item, dict) and str(item.get("batch_id") or "") == batch_id
        for item in ledger
    )
