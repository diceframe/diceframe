# Player Direct Connect & Client Guest Mode

DiceFrame V3 unifies multiplayer around two complementary paths: zero-install web links (ideal for mobile devices and friends without the app) and **Hub-independent Direct Connect** plus **in-app Client Guest Mode** for desktop users.

Regardless of transport, the host machine remains the sole authority: saves, AI providers/keys, dice RNG, and ruleset enforcement stay on the host, and each guest receives only seat-authorized projections and operations.

## 1. Hosting & Inviting Friends (Unified In-Game Modal)

Open **Invite Friends** inside any game to switch seamlessly between:

- **Direct Connect (No Server / Hubless, `DFD1-...`)**: Requires no DiceFrame Hub. Lazily loads a replaceable discovery adapter (Nostr by default; zero third-party network traffic during solo or local play) to establish encrypted WebRTC data channels, issuing per-seat invite codes and QR codes for existing characters and open seats.
- **Zero-Third-Party Manual Pairing (`DFM1-O-...` / `DFM1-A-...`)**: Available under **Advanced network & manual pairing**. Works with zero discovery servers by exchanging compact offer and answer codes over chat.
- **Web Link (LAN / Public / Tunnel)**: Generates standard HTTP/HTTPS invite links and QR codes so friends without DiceFrame can join directly in any browser.

Closing the modal keeps active direct connections alive; use **End Direct Room** to disconnect all seats. Advanced settings expose optional STUN presets, self-hosted TURN credentials (kept strictly local), custom discovery relays, and an opt-in experimental multi-hop `scale` toggle (off by default).

## 2. Joining Friends & Client Guest Mode

The single **Join Friends** input on the homepage detects all invitation formats automatically (and offers one-click fill when a valid invite is detected in the clipboard):

1. **HTTP/HTTPS Web Invite Links**:
   - Inside the desktop client, **Join in App** (primary) opens an owner-scoped local Guest Relay that connects to your friend's server while **preserving your local character card vault, theme, and preferences** and **stripping all local owner credentials, cookies, and AI keys** before forwarding requests.
   - A lightweight top **Guest Room** banner lets you return to your local lobby in one click without stopping your local server.
   - **Recent Friend Rooms** are saved locally on the Overview page for one-click reconnection.
   - Regular browsers continue to work zero-install, with a subtle **Open in Desktop App** (`diceframe://`) link in the header for Windows desktop users.
2. **Hubless Direct Invite (`DFD1-...`)**: Connects directly over encrypted WebRTC without DiceFrame Hub.
3. **Manual Offer (`DFM1-O-...`)**: Generates a `DFM1-A-...` answer code to send back to the host and enters automatically once connected.
4. **Legacy Hub Code (`DFP2-...`)**: Preserved for backwards compatibility.

## 3. Capability Parity & Seat-Scoped Realtime Sync

- A single declarative registry (`frontend-v3/src/peer/game/operationRegistry.ts`) aligns HTTP and P2P player capabilities—covering actions, quick/free rolls, assigned roll requests, reveal/luck/push, table speech and KP Q&A, shared character cards (strictly isolated from host private cards), tactical scenes and token movement, combat/ruleset intents, rest/ritual/advancement, and size-capped game image assets.
- `PeerHostEventRelay` opens a backend-filtered per-seat SSE subscription for each bound peer so host actions, web players, AI teammates, and asynchronous resolutions arrive in real time and revoke immediately when player access closes, a seat is removed, or the room password changes.
- Intentionally degraded operations (such as server TTS synthesis and raw multipart avatar uploads) are explicitly classified and guarded by CI coverage tests.

## 4. Practical Limitations

- The host must remain online while a direct-connect room is active.
- Discovery relays only exchange pairing signals; they do not provide free media/data relay. Under symmetric NAT or restrictive firewalls where direct hole-punching fails, use a LAN/public/tunnel web link or configure your own TURN server.
- Browsers expose WebCrypto (required for P2P key generation) only in secure contexts: `https://`, `http://localhost`, or `http://127.0.0.1`. Opening the page via plain `http://<LAN-IP>:<port>` (for example a default HTTP-only Docker port publish) fails to generate keys; use HTTPS (built-in self-signed TLS or a reverse proxy) or localhost instead.
- System proxies, VPNs, or TUN/global proxy modes may intercept signaling WebSocket traffic or local UDP hole-punching, causing relay probing or direct connections to fail. If connection fails, disable the proxy/VPN or add the site and relay domains to the bypass list and retry; otherwise use manual pairing, a web link, or a self-hosted TURN server.
- Zero-install browser joining still requires a reachable HTTP/HTTPS host URL.

## 5. Developer Regression Checks

```powershell
python -m pytest -q tests/test_multiplayer_v3_backend.py tests/test_sse_revocation.py tests/test_gameplay_share_access.py
cd frontend-v3
npm run check
npm run build
```
