"""Table speech: who may hear a spoken line, and what makes one valid.

This module is deliberately stateless and dependency-free (contracts only), so
the visibility rule can be asserted directly instead of through a route. Two
independent questions live here and must not be merged:

``mode`` decides whether a line is part of the fiction
    An in-character line is something a character said. The GM has to hear it,
    otherwise the next narration contradicts it ("nobody answered you" right
    after you spoke). An out-of-character line is table talk: it never enters
    narration and never reaches the narrator prompt.

``audience`` decides which *people* may read the text
    It filters readers, not reality. Hiding in-character speech from the GM
    would hide fiction from the only participant who has to keep it coherent,
    so the GM always sees in-character lines regardless of audience.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

MODE_IN_CHARACTER = "in_character"
MODE_OUT_OF_CHARACTER = "out_of_character"
VALID_MODES = frozenset({MODE_IN_CHARACTER, MODE_OUT_OF_CHARACTER})

AUDIENCE_TABLE = "table"
AUDIENCE_GM = "gm"
AUDIENCE_PLAYER_PREFIX = "player:"

MAX_SPEECH_CHARS = 1000

# Error codes are snake_case and mirror the catalog keys under
# ``webui.services.table_speech.*``.
ERR_EMPTY = "empty_speech"
ERR_TOO_LONG = "speech_too_long"
ERR_INVALID_MODE = "invalid_speech_mode"
ERR_INVALID_AUDIENCE = "invalid_speech_audience"
ERR_UNKNOWN_PLAYER = "unknown_audience_player"
ERR_INVALID_SINCE = "invalid_since"


def parse_audience(value: Any) -> tuple[str, str] | None:
    """Split an audience into ``(kind, target)``; ``None`` when unrecognised.

    Only the three shapes the server can actually verify are accepted. A
    ``character:<id>`` form is intentionally absent: there is no canonical
    actor lookup at this layer, and shipping an unverifiable target would let a
    client name a recipient the server cannot resolve.
    """

    text = str(value or "").strip()
    if text == AUDIENCE_TABLE:
        return ("table", "")
    if text == AUDIENCE_GM:
        return ("gm", "")
    if text.startswith(AUDIENCE_PLAYER_PREFIX):
        uid = text[len(AUDIENCE_PLAYER_PREFIX):].strip()
        return ("player", uid) if uid else None
    return None


def enters_fiction(utterance: Mapping[str, Any]) -> bool:
    """Whether this line is part of the story the narrator must keep coherent."""

    return str(utterance.get("mode") or "") == MODE_IN_CHARACTER


def visible_to(
    utterance: Mapping[str, Any], viewer_uid: str, *, is_gm: bool = False,
) -> bool:
    """Whether ``viewer_uid`` may read this line's text.

    Out-of-character whispers stay between the players involved; in-character
    whispers are also visible to the GM, because a private word between
    characters is still fiction.
    """

    author = str(utterance.get("actor_uid") or "")
    if viewer_uid and author == viewer_uid:
        return True
    parsed = parse_audience(utterance.get("audience"))
    if parsed is None:
        return False
    kind, target = parsed
    if kind == "table":
        return True
    if kind == "gm":
        return is_gm
    if is_gm and enters_fiction(utterance):
        return True
    return bool(viewer_uid) and viewer_uid == target


def normalize(
    text: Any,
    mode: Any,
    audience: Any,
    *,
    players: Mapping[str, Any],
    max_chars: int = MAX_SPEECH_CHARS,
) -> tuple[dict[str, str], str]:
    """Validate a speech request before it touches any game state.

    Returns ``(fields, error_code)``; ``error_code`` is ``""`` when valid.
    Checks run cheap and in this order so a bad request is rejected before any
    work happens on it.
    """

    body = str(text or "").strip()
    if not body:
        return ({}, ERR_EMPTY)
    if len(body) > max_chars:
        return ({}, ERR_TOO_LONG)
    clean_mode = str(mode or MODE_IN_CHARACTER).strip()
    if clean_mode not in VALID_MODES:
        return ({}, ERR_INVALID_MODE)
    parsed = parse_audience(audience)
    if parsed is None:
        return ({}, ERR_INVALID_AUDIENCE)
    kind, target = parsed
    if kind == "player" and target not in players:
        return ({}, ERR_UNKNOWN_PLAYER)
    return (
        {
            "text": body,
            "mode": clean_mode,
            "audience": (
                AUDIENCE_TABLE if kind == "table"
                else AUDIENCE_GM if kind == "gm"
                else f"{AUDIENCE_PLAYER_PREFIX}{target}"
            ),
        },
        "",
    )


def parse_cursor(value: Any) -> tuple[int, str]:
    """Read a ``since`` cursor: ``(number, "")`` or ``(0, error_code)``.

    Absent and empty both mean "from the start". Anything that is not a
    non-negative integer is refused rather than coerced: silently turning
    ``"later"`` into 0 would replay the whole table on a typo.
    """

    if value is None:
        return (0, "")
    text = str(value).strip()
    if not text:
        return (0, "")
    try:
        number = int(text, 10)
    except (TypeError, ValueError):
        return (0, ERR_INVALID_SINCE)
    if number < 0:
        return (0, ERR_INVALID_SINCE)
    return (number, "")


def _sequence_of(utterance: Mapping[str, Any]) -> int:
    value = utterance.get("seq")
    return int(value) if isinstance(value, int) and not isinstance(value, bool) else 0


def slice_window(
    entries: Sequence[Mapping[str, Any]],
    *,
    cursor: int,
    since: int,
    viewer_uid: str,
    is_gm: bool = False,
) -> tuple[list[dict[str, Any]], int, bool]:
    """Return ``(visible lines after ``since``, oldest_seq, truncated)``.

    ``truncated`` means the cursor cannot be used as a starting point, so the
    caller must replace its timeline instead of appending to it. There are two
    independent ways that happens:

    - the cursor fell behind the retained window, so the lines it already read
      are gone (answered with the whole window, because a partial answer would
      leave a hole);
    - the cursor is ahead of the server, because the counter did not survive a
      restart or a new run began at zero (answered with the window as well, so
      a stale client does not keep last run's lines forever).

    An empty window is only truncated when the client's cursor is ahead of the
    server (for example, after a table reset or restart).
    """

    if not entries:
        return ([], cursor, since > cursor)
    sequences = [
        sequence for sequence in (_sequence_of(item) for item in entries) if sequence
    ]
    oldest = min(sequences) if sequences else cursor
    truncated = since > cursor or (since > 0 and since < oldest - 1)
    floor = 0 if truncated else since
    visible = [
        dict(item) for item in entries
        if _sequence_of(item) > floor
        and visible_to(item, viewer_uid, is_gm=is_gm)
    ]
    return (visible, oldest, truncated)
