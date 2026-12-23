"""Neutral outbound download / GitHub mirror infrastructure.

All non-content public-network text/file downloads use :class:`MirrorManager`
(mirror list in ``data/_marketplace/mirrors.json``) and the timeout policy
helpers in :mod:`src.net.downloads`. Feature modules must not hardcode ad-hoc
download timeouts.

Boundaries that intentionally live elsewhere:

- DiceFrame Hub API/signaling/events: :mod:`src.hub_client` (independent
  channel with its own timeouts, breaker and cache; not part of mirror
  rotation).
- Public content (announcements/legal/etc.): :mod:`src.webui.services.content`
  keeps its own short total budget and cache/failure TTL policy.
"""
